"""Isolated, correctness-checked scaling measurements on deterministic synthetic CSV."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
import tracemalloc

from dq_lab.core import validate

ROOT = Path(__file__).resolve().parent
SCHEMA = {
    'version': 1,
    'columns': {'id': {'type': 'string'}, 'stock': {'type': 'integer', 'min': '0'},
                'reserved': {'type': 'decimal', 'min': '0'}, 'start': {'type': 'date'},
                'end': {'type': 'date', 'required': False}},
    'unique_by': ['id'],
    'rules': [{'id': 'stock-limit', 'left': 'reserved', 'op': 'le', 'right': 'stock'},
              {'id': 'date-order', 'left': 'start', 'op': 'le', 'right': 'end'}]}


def row_count(value):
    if type(value) is not int or value < 10 or value > 100000 or value % 10:
        raise ValueError('row counts must be multiples of 10 in [10, 100000]')
    return value


def fixture(rows):
    row_count(rows)
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerow(SCHEMA['columns'])
    for i in range(rows):
        case = i % 10
        identifier = f'ITEM-{i - 1 if case == 1 else i:06d}'
        writer.writerow([identifier, 'invalid' if case == 2 else '10',
                         '11' if case == 3 else '2.00', '2026-12-05',
                         '2026-12-04' if case == 4 else '' if case == 5 else '2026-12-06'])
    return stream.getvalue().encode('utf-8')


def expected(rows):
    row_count(rows)
    groups = rows // 10
    return {'total': rows, 'accepted': 5 * groups, 'rejected': 5 * groups,
            'errors_by_code': {'cross_field': 2 * groups, 'duplicate_key': 2 * groups,
                               'invalid_value': groups}}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode('utf-8')).hexdigest()


def worker(rows):
    source = fixture(rows)  # generation is excluded from the timed/traced region
    before = hashlib.sha256(source).hexdigest()
    tracemalloc.start()
    try:
        started = time.perf_counter()
        result = validate(source, SCHEMA)
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    if result['report']['summary'] != expected(rows):
        raise RuntimeError('validation result does not match the independent fixture counts')
    if hashlib.sha256(source).hexdigest() != before:
        raise RuntimeError('source bytes changed')
    return {'rows': rows, 'input_bytes': len(source), 'source_sha256': before,
            'schema_sha256': result['report']['schema_sha256'], 'result_sha256': digest(result),
            'summary': result['report']['summary'], 'validation_seconds_with_tracemalloc': seconds,
            'peak_traced_bytes': peak}


def summarize(runs):
    """Reject inconsistent results, not merely inconsistent totals."""
    first = runs[0]
    stable = ['rows', 'input_bytes', 'source_sha256', 'schema_sha256', 'result_sha256', 'summary']
    if any(any(run[key] != first[key] for key in stable) for run in runs):
        raise RuntimeError('input/schema/full-result drift across repeats')
    times = [r['validation_seconds_with_tracemalloc'] for r in runs]
    peaks = [r['peak_traced_bytes'] for r in runs]
    if any(type(n) not in (int, float) or not 0 <= n < float('inf') for n in times + peaks):
        raise RuntimeError('invalid measurements')
    return {**{key: first[key] for key in stable}, 'repeats': len(runs),
            'seconds_min': min(times), 'seconds_median': statistics.median(times),
            'seconds_max': max(times), 'peak_traced_bytes_median': statistics.median(peaks),
            'runs': runs}


def run_suite(sizes, repeats):
    if not sizes or len(set(sizes)) != len(sizes):
        raise ValueError('sizes must be nonempty and distinct')
    for size in sizes:
        row_count(size)
    if type(repeats) is not int or not 1 <= repeats <= 7:
        raise ValueError('repeats must be in [1, 7]')
    results = []
    for size in sizes:
        runs = []
        for _ in range(repeats):
            completed = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--worker', str(size)],
                                       cwd=ROOT, capture_output=True, text=True, timeout=60)
            if completed.returncode:
                raise RuntimeError(f'worker failed: {completed.stderr}')
            run = json.loads(completed.stdout)
            if run['rows'] != size or run['summary'] != expected(size):
                raise RuntimeError('worker output has wrong size or summary')
            runs.append(run)
        results.append(summarize(runs))
    return {'format_version': 1, 'fixture': 'ten-row-mixed-quality-v1',
            'measurement': 'validate() wall time under tracemalloc; peak Python allocations during validation',
            'excluded': ['fixture construction', 'interpreter startup/imports', 'subprocess launch',
                         'output serialization/hashing', 'CLI artifact writes'],
            'environment': {'python': sys.version, 'implementation': platform.python_implementation(),
                            'platform': platform.platform(), 'machine': platform.machine()},
            'core_sha256': hashlib.sha256((ROOT / 'dq_lab/core.py').read_bytes()).hexdigest(),
            'results': results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sizes', nargs='+', type=int, default=[1000, 10000, 25000])
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--worker', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        report = worker(args.worker) if args.worker is not None else run_suite(args.sizes, args.repeats)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
