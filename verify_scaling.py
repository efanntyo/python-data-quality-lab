"""Verify saved scaling results and arithmetic without remeasuring performance."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

import benchmark_scaling as bench
from dq_lab.core import validate

ROOT = Path(__file__).resolve().parent
DEFAULT_REPORT = ROOT / 'docs/benchmarks/2026-12-06-scaling.json'
MEASUREMENT = 'validate() wall time under tracemalloc; peak Python allocations during validation'
EXCLUDED = ['fixture construction', 'interpreter startup/imports', 'subprocess launch',
            'output serialization/hashing', 'CLI artifact writes']


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f'non-finite JSON constant: {value}')


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f'non-finite JSON number: {value}')
    return number


def match(actual, expected, label):
    # Canonical JSON also distinguishes bool/int and int/float in count fields.
    if bench.digest(actual) != bench.digest(expected):
        raise ValueError(f'{label} mismatch')


def verify_report(report):
    """Return verified (row sizes, raw-run count); reject inconsistent records.

    No clock, tracemalloc or benchmark subprocess is used. Timing provenance is
    outside this check: internally consistent invented measurements can pass.
    """
    if not isinstance(report, dict):
        raise ValueError('report must be an object')
    match(report['format_version'], 1, 'format_version')
    match(report['fixture'], 'ten-row-mixed-quality-v1', 'fixture')
    match(report['measurement'], MEASUREMENT, 'measurement protocol')
    match(report['excluded'], EXCLUDED, 'measurement exclusions')
    environment = report['environment']
    if not isinstance(environment, dict) or any(
            not isinstance(environment.get(key), str) or not environment[key].strip()
            for key in ('python', 'implementation', 'platform', 'machine')):
        raise ValueError('environment requires nonempty Python/implementation/platform/machine strings')
    match(report['core_sha256'], hashlib.sha256((ROOT / 'dq_lab/core.py').read_bytes()).hexdigest(),
          'validator source hash')
    groups = report['results']
    if not isinstance(groups, list) or not groups:
        raise ValueError('results must be a nonempty list')
    sizes, count = [], 0
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError('each result must be an object')
        rows = bench.row_count(group['rows'])
        if rows in sizes:
            raise ValueError('duplicate row size')
        sizes.append(rows)
        repeats, runs = group['repeats'], group['runs']
        if type(repeats) is not int or not 1 <= repeats <= 7:
            raise ValueError(f'{rows} rows: repeats must be in [1, 7]')
        if not isinstance(runs, list) or len(runs) != repeats:
            raise ValueError(f'{rows} rows: raw-run count differs from repeats')
        source = bench.fixture(rows)
        result = validate(source, bench.SCHEMA)
        match(result['report']['summary'], bench.expected(rows), f'{rows} rows: fixture oracle')
        stable = {'rows': rows, 'input_bytes': len(source),
                  'source_sha256': hashlib.sha256(source).hexdigest(),
                  'schema_sha256': result['report']['schema_sha256'],
                  'result_sha256': bench.digest(result), 'summary': bench.expected(rows)}
        times, peaks = [], []
        for label, record in [(f'{rows} rows summary', group)] + [
                (f'{rows} rows run {index}', run) for index, run in enumerate(runs, 1)]:
            if not isinstance(record, dict):
                raise ValueError(f'{label}: expected an object')
            for key, value in stable.items():
                match(record[key], value, f'{label}: {key}')
        for run in runs:
            seconds, peak = run['validation_seconds_with_tracemalloc'], run['peak_traced_bytes']
            if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
                raise ValueError(f'{rows} rows: invalid timing sample')
            if type(peak) is not int or peak < 0:
                raise ValueError(f'{rows} rows: peak allocation must be a nonnegative integer')
            times.append(seconds)
            peaks.append(peak)
        for key, value in {'seconds_min': min(times), 'seconds_median': statistics.median(times),
                           'seconds_max': max(times),
                           'peak_traced_bytes_median': statistics.median(peaks)}.items():
            match(group[key], value, f'{rows} rows: {key}')
        count += repeats
    return sizes, count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path, nargs='?', default=DEFAULT_REPORT)
    args = parser.parse_args(argv)
    try:
        report = json.loads(args.report.read_text(encoding='utf-8'),
                            object_pairs_hook=unique_object, parse_constant=reject_constant,
                            parse_float=finite_float)
        sizes, count = verify_report(report)
    except (ValueError, KeyError, TypeError, OSError, OverflowError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    print(f'PASS: {len(sizes)} sizes ({", ".join(map(str, sizes))} rows), {count} raw runs; '
          'source/input/schema/full-result hashes, counts and measurement arithmetic verified')
    print('Historical timings and environment are recorded claims, not independently attested.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
