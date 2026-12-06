# Initial validation evidence

Date: 5 December 2026 (Asia/Jakarta). Version: 0.1.0.

Environment actually checked: Python 3.12.16, Linux. Commands executed from the repository root:

```sh
python3 -m unittest discover -s tests -v
python3 demo.py
```

Result: **28 test methods passed**. The demo ran the actual CLI for both bundled schemas and checked record counts, source hashes, unchanged input files, parseable clean/reject artifacts and refusal to overwrite existing output.

| Synthetic fixture | Total | Accepted | Rejected |
| --- | ---: | ---: | ---: |
| Inventory | 8 | 2 | 6 |
| Maintenance | 4 | 2 | 2 |

The inventory rejects include two rows sharing a normalized composite key, plus four field-validation failures. Invalid non-key values do not hide an otherwise parseable duplicate key. Unit/subprocess checks cover malformed UTF-8, NULs, malformed quoting, wrong row widths, exact headers, ISO dates, decimal precision, numeric limits, schema errors and reproducible artifacts.

This is correctness evidence on small synthetic examples, not a load benchmark, security audit or evaluation on operational company data. Only Python 3.12 was exercised locally; the CI matrix is configured separately for 3.11, 3.12 and 3.13. Confirm remote run results in the repository Actions tab before calling those environments validated.


## Published CI and packaging

The [first GitHub Actions run](https://github.com/efanntyo/python-data-quality-lab/actions/runs/47396254307) succeeded on all three Python jobs (3.11, 3.12 and 3.13) for commit `7a598c4d94716c4c6fff880a86c8bdcbff1a9bdb`. This confirms the configured tests and real-process demo passed on those runners.

A local wheel was also built and installed into a temporary Python 3.12 environment using `pip install --no-deps --no-build-isolation --no-index .`; the installed `dq-lab --help` command succeeded. This packaging check does not require a registry upload.

The first CI run reported Node 20 deprecation warnings from the action wrappers. The workflow now pins the verified official v7 commit refs for checkout and setup-python, removing dependency on the older wrapper runtime. The runtime Python application code is unchanged; inspect the latest Actions run to verify this workflow update.

## Cross-field milestone — 5 December 2026

36 local tests and all three CLI demos pass on Python 3.12.16/Linux. [Contract, examples and scope](CROSS_FIELD.md). Earlier CI links above concern the initial release; check the milestone commit workflow separately.

## Scaling measurement milestone — 6 December 2026

44 tests and all three CLI demos passed on CPython 3.12.16/Linux. Eight new harness tests cover correctness oracles, result drift, measurement summaries and process/CLI failures. [Protocol, measured results and boundaries](SCALING.md). Validator source and existing demo behavior remain unchanged; timing values are not CI thresholds.

## Saved-evidence verification — 6 December 2026, evening

52 tests, all three existing CLI demos and `python3 verify_scaling.py` passed locally on CPython 3.12.16/Linux. The eight additional tests include tampering with complete result hashes across every repeat while keeping totals unchanged, raw-run drift, strict count types, invalid JSON/samples, protocol/source drift, recomputed arithmetic and actual CLI failures. A real subprocess verifies the full committed report from another working directory. The documented temporary-copy failing control also passes.

[Reviewer commands, expected output and limits](VERIFYING_SCALING.md). Verification regenerates results and checks saved sample arithmetic without rerunning timings. An explicit test shows that self-consistent invented times can pass: `PASS` does not authenticate historical performance or machine metadata. The validator and nine historical measurement records are unchanged. Check the increment's remote Actions run separately before calling its new workflow step validated on the full Python matrix.
