# Check the saved scaling evidence

The [measurement report](benchmarks/2026-12-06-scaling.json) contains nine raw samples from 6 December 2026. A new timing run should produce different numbers. Use this separate check to review the saved data and arithmetic against the current validator without timing it again.

From a Python 3.11+ source checkout, without installing packages:

```sh
python3 verify_scaling.py
```

Expected output, exit code 0:

```text
PASS: 3 sizes (1000, 10000, 25000 rows), 9 raw runs; source/input/schema/full-result hashes, counts and measurement arithmetic verified
Historical timings and environment are recorded claims, not independently attested.
```

On Windows use `python`. Calling the script by absolute path also works from another directory: its default evidence path is relative to the script. An explicit report path is resolved from your current directory:

```sh
python3 verify_scaling.py docs/benchmarks/2026-12-06-scaling.json
```

## What is checked

| Check | Why it matters |
| --- | --- |
| Format/fixture/protocol identifiers and declared exclusions | Prevents silently treating a different workload or measurement scope as this protocol |
| SHA-256 of the current `dq_lab/core.py` bytes | Detects a validator source mismatch before interpreting its results |
| Regenerated source bytes, schema hash and **complete** validation-result hash for each size | Equal accepted/rejected totals alone cannot hide changed records or reasons |
| Independent ten-row group counts | Each size must match the known duplicate, invalid-value and cross-field partition |
| Group and every raw-run record | Detects both single-run drift and consistently replaced hashes across all saved repeats |
| Raw-run count, finite nonnegative times, integer nonnegative allocation samples | Rejects malformed samples and missing repeats |
| Min/median/max time and median allocation recalculated from raw samples | Detects summary arithmetic drift, including even-repeat medians |

Duplicate JSON keys, `NaN`, `Infinity` and overflowing float literals are rejected. Input sizes remain bounded by the benchmark's 10–100,000 rows in multiples of ten, with 1–7 raw runs per size and no repeated sizes. Errors print to stderr, exit 2 and never print `PASS`. The verifier reads files and builds temporary in-memory validation results; it writes no artifacts or timing samples.

## Try a failing control

This command copies the report into a temporary directory and changes the full-result hash in **both** the group and all its runs, leaving their totals unchanged. The subprocess must refuse it. Tracked evidence is preserved.

```sh
python3 - <<'PY'
import json
from pathlib import Path
import subprocess
import sys
import tempfile

report = json.loads(Path('docs/benchmarks/2026-12-06-scaling.json').read_text())
group = report['results'][0]
for record in [group] + group['runs']:
    record['result_sha256'] = '0' * 64
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / 'altered.json'
    path.write_text(json.dumps(report), encoding='utf-8')
    checked = subprocess.run([sys.executable, 'verify_scaling.py', str(path)],
                             capture_output=True, text=True, check=False)
    print(checked.stderr.strip())
    assert checked.returncode == 2 and checked.stdout == '', checked
    print('PASS: consistently altered result hash refused; original report untouched')
PY
```

Expected diagnostic: `error: 1000 rows summary: result_sha256 mismatch`. The heredoc is for shells that support it; the same Python block can be saved to a temporary `.py` file on Windows.

## Scope and reproducibility

Efanntyo implemented this verifier and its negative controls as original portfolio work. It uses the lab's deterministic fixture/schema and validator, with a separate arithmetic check rather than the benchmark's `summarize()` function. No upstream source, operational data or company credentials are bundled.

Eight new tests exercise actual CLI failure and portability, consistently forged result hashes, single-run drift, numeric count types, source/protocol drift, malformed samples, summary arithmetic and the timing-attestation limit. The complete suite has 52 test methods; [dated evidence](VALIDATION.md) records actual local results. The workflow checks the saved report and runs the existing demos and small fresh-worker benchmark smoke on Python 3.11–3.13.

`PASS` is **not** a signature, a speed claim, an independent reimplementation of the validator or proof that measurements occurred on the declared machine. Self-consistent invented timing samples can pass; a test deliberately demonstrates that boundary. The environment strings are checked for presence, not authenticated. There is no timing threshold and no comparison with the reviewer's computer. Consult [the protocol](SCALING.md) for tracing overhead, exclusions and in-memory workload limitations.

The source hash is byte-specific: a different validator revision or line-ending conversion can fail even with equivalent behavior. Review the exact measured Git revision before changing a hash; do not replace recorded measurements just to make a newer checkout pass. Future semantic changes need separately dated evidence. The historical JSON and validator source are unchanged by this verifier increment.
