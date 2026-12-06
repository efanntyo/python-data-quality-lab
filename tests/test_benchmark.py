import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import benchmark_scaling as bench
from dq_lab.core import validate

ROOT = Path(__file__).resolve().parents[1]


class BenchmarkTests(unittest.TestCase):
    def test_hand_check_one_group_and_complete_error_partition(self):
        data = bench.fixture(10)
        rows = list(csv.DictReader(io.StringIO(data.decode())))
        self.assertEqual([rows[0]['id'], rows[1]['id']], ['ITEM-000000'] * 2)
        result = validate(data, bench.SCHEMA)
        self.assertEqual([r['record'] for r in result['rejected']], [1, 2, 3, 4, 5])
        self.assertEqual([r['id'] for r in result['clean']], [f'ITEM-{i:06d}' for i in range(5, 10)])
        self.assertEqual(result['report']['summary'], bench.expected(10))
        self.assertEqual(result['rejected'][3]['errors'][0]['rule_id'], 'stock-limit')
        self.assertEqual(result['rejected'][4]['errors'][0]['rule_id'], 'date-order')
        self.assertEqual(data, bench.fixture(10))

    def test_more_groups_do_not_duplicate_keys_across_groups(self):
        result = validate(bench.fixture(100), bench.SCHEMA)
        self.assertEqual(result['report']['summary'], bench.expected(100))
        self.assertEqual(len({row['id'] for row in result['clean']}), 50)

    def test_invalid_sizes_and_repeats_do_not_launch_workers(self):
        with patch.object(bench.subprocess, 'run') as run:
            for sizes, repeats in [([], 1), ([10, 10], 1), ([0], 1), ([11], 1), ([100010], 1),
                                   ([True], 1), ([10], 0), ([10], 8), ([10], True)]:
                with self.subTest(sizes=sizes, repeats=repeats), self.assertRaises(ValueError):
                    bench.run_suite(sizes, repeats)
            run.assert_not_called()

    def test_repetition_medians_and_full_result_drift_rejection(self):
        base = {'rows': 10, 'input_bytes': 100, 'source_sha256': 'input', 'schema_sha256': 'schema',
                'result_sha256': 'result', 'summary': bench.expected(10),
                'validation_seconds_with_tracemalloc': 2.0, 'peak_traced_bytes': 200}
        other = dict(base, validation_seconds_with_tracemalloc=4.0, peak_traced_bytes=400)
        summary = bench.summarize([base, other])
        self.assertEqual((summary['seconds_median'], summary['peak_traced_bytes_median']), (3, 300))
        for key in ('source_sha256', 'schema_sha256', 'result_sha256'):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                bench.summarize([base, dict(other, **{key: 'drift'})])
        with self.assertRaises(RuntimeError):
            bench.summarize([dict(base, peak_traced_bytes=float('nan'))])

    def test_wrong_core_summary_is_fatal_and_tracing_is_stopped(self):
        with patch.object(bench, 'validate', return_value={'report': {'summary': {}}}):
            with self.assertRaises(RuntimeError):
                bench.worker(10)
        self.assertFalse(bench.tracemalloc.is_tracing())

    def test_real_controller_and_worker_from_other_directory(self):
        completed = subprocess.run([sys.executable, str(ROOT / 'benchmark_scaling.py'),
                                    '--sizes', '10', '20', '--repeats', '2'], cwd=ROOT.parent,
                                   capture_output=True, text=True, timeout=20)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        report = json.loads(completed.stdout)
        self.assertEqual([r['rows'] for r in report['results']], [10, 20])
        for result in report['results']:
            self.assertEqual(result['summary'], bench.expected(result['rows']))
            self.assertEqual(len(result['runs']), 2)
            self.assertGreater(result['peak_traced_bytes_median'], 0)
            self.assertEqual(len(result['result_sha256']), 64)

    def test_real_invalid_cli_fails_without_report(self):
        completed = subprocess.run([sys.executable, str(ROOT / 'benchmark_scaling.py'), '--sizes', '11'],
                                   cwd=ROOT.parent, capture_output=True, text=True, timeout=20)
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stdout, '')
        self.assertIn('multiples of 10', completed.stderr)

    def test_failed_worker_cannot_be_reported_as_measurement(self):
        failed = subprocess.CompletedProcess([], 7, '', 'synthetic failure')
        with patch.object(bench.subprocess, 'run', return_value=failed):
            with self.assertRaisesRegex(RuntimeError, 'synthetic failure'):
                bench.run_suite([10], 1)
