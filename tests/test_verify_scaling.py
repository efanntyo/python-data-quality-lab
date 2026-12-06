import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import benchmark_scaling as bench
from dq_lab.core import validate
import verify_scaling as verifier

ROOT = Path(__file__).resolve().parents[1]


def small_report():
    source = bench.fixture(10)
    result = validate(source, bench.SCHEMA)
    stable = {'rows': 10, 'input_bytes': len(source),
              'source_sha256': hashlib.sha256(source).hexdigest(),
              'schema_sha256': result['report']['schema_sha256'],
              'result_sha256': bench.digest(result), 'summary': bench.expected(10)}
    return {'format_version': 1, 'fixture': 'ten-row-mixed-quality-v1',
            'measurement': verifier.MEASUREMENT, 'excluded': list(verifier.EXCLUDED),
            'environment': dict.fromkeys(('python', 'implementation', 'platform', 'machine'), 'test'),
            'core_sha256': hashlib.sha256((ROOT / 'dq_lab/core.py').read_bytes()).hexdigest(),
            'results': [{**stable, 'repeats': 2, 'seconds_min': 2.0, 'seconds_median': 3.0,
                         'seconds_max': 4.0, 'peak_traced_bytes_median': 150.0,
                         'runs': [{**stable, 'validation_seconds_with_tracemalloc': seconds,
                                   'peak_traced_bytes': peak} for seconds, peak in [(2.0, 100), (4.0, 200)]]}]}


class SavedScalingTests(unittest.TestCase):
    def test_committed_report_from_other_directory_without_remeasurement(self):
        completed = subprocess.run([sys.executable, str(ROOT / 'verify_scaling.py')],
                                   cwd=ROOT.parent, capture_output=True, text=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn('3 sizes (1000, 10000, 25000 rows), 9 raw runs', completed.stdout)
        self.assertIn('not independently attested', completed.stdout)
        # The API path must not launch the benchmark or use its measurement worker.
        with patch.object(bench, 'worker', side_effect=AssertionError('remeasurement')), \
                patch.object(bench.subprocess, 'run', side_effect=AssertionError('subprocess')):
            self.assertEqual(verifier.verify_report(small_report()), ([10], 2))

    def test_consistently_forged_result_hash_fails_despite_unchanged_counts(self):
        report = small_report()
        group = report['results'][0]
        for record in [group] + group['runs']:
            record['result_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'result_sha256'):
            verifier.verify_report(report)

    def test_single_raw_run_drift_and_noncanonical_count_types_fail(self):
        for key, value in [('source_sha256', '0' * 64), ('input_bytes', 999),
                           ('summary', {'total': 10, 'accepted': 5, 'rejected': 5,
                                        'errors_by_code': {'cross_field': 2, 'duplicate_key': 2,
                                                           'invalid_value': True}})]:
            report = small_report()
            report['results'][0]['runs'][1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verifier.verify_report(report)

    def test_source_protocol_and_environment_drift_fail(self):
        for key, value in [('core_sha256', '0' * 64), ('format_version', True),
                           ('fixture', 'different'), ('measurement', 'uninstrumented'),
                           ('excluded', []), ('environment', {})]:
            report = small_report()
            report[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verifier.verify_report(report)

    def test_measurement_arithmetic_is_recalculated(self):
        for key in ('seconds_min', 'seconds_median', 'seconds_max', 'peak_traced_bytes_median'):
            report = small_report()
            report['results'][0][key] = 999.0
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                verifier.verify_report(report)

    def test_invalid_samples_and_repetition_shapes_fail(self):
        for key, value in [('validation_seconds_with_tracemalloc', float('inf')),
                           ('validation_seconds_with_tracemalloc', -1),
                           ('validation_seconds_with_tracemalloc', True),
                           ('peak_traced_bytes', 1.5), ('peak_traced_bytes', -1)]:
            report = small_report()
            report['results'][0]['runs'][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                verifier.verify_report(report)
        for key, value in [('repeats', 3), ('repeats', True), ('runs', []), ('rows', 11)]:
            report = small_report()
            report['results'][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                verifier.verify_report(report)
        report = small_report()
        report['results'].append(copy.deepcopy(report['results'][0]))
        with self.assertRaisesRegex(ValueError, 'duplicate row size'):
            verifier.verify_report(report)
        with self.assertRaises(ValueError):
            verifier.verify_report(dict(report, results=[]))

    def test_cli_rejects_ambiguous_nonfinite_or_incomplete_json_without_pass(self):
        for content in ('{"format_version":1,"format_version":1}', '{"x":NaN}',
                        '{"x":Infinity}', '{"x":1e999}', '{', '{}', '[]'):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'bad.json'
                path.write_text(content, encoding='utf-8')
                completed = subprocess.run([sys.executable, str(ROOT / 'verify_scaling.py'), str(path)],
                                           capture_output=True, text=True, timeout=10)
                self.assertEqual(completed.returncode, 2)
                self.assertEqual(completed.stdout, '')
                self.assertIn('error:', completed.stderr)

    def test_self_consistent_invented_timing_is_not_attested(self):
        # This deliberate limitation prevents interpreting PASS as proof of speed.
        report = small_report()
        group = report['results'][0]
        for run in group['runs']:
            run['validation_seconds_with_tracemalloc'] = 123.0
        group.update(seconds_min=123.0, seconds_median=123.0, seconds_max=123.0)
        self.assertEqual(verifier.verify_report(report), ([10], 2))
