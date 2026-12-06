# Correctness-checked scaling measurements

Measured 6 December 2026 on CPython 3.12.16/Linux x86_64. This is an original synthetic-fixture evaluation of the current in-memory validator, not a performance improvement or production capacity claim. The validation algorithm is unchanged.

## Reproduce the protocol

From the source checkout, with no install or external dataset:

```sh
python3 benchmark_scaling.py > scaling-local.json
```

Defaults: 1,000/10,000/25,000 rows, three repetitions each. Every repetition runs in a new Python process. For a quick correctness smoke:

```sh
python3 benchmark_scaling.py --sizes 100 --repeats 2
```

Sizes must be distinct multiples of 10 in [10,100000]; repeats 1–7. Each child has a 60-second timeout; a failed worker or inconsistent result aborts without printing a successful report. The controller also works when called by absolute path from another directory.

[Full actual measurements](benchmarks/2026-12-06-scaling.json) include all nine raw runs, Python/OS/architecture, validator source SHA256, input/schema/full-result hashes, exact counts and timing/memory ranges. Timing values intentionally vary across environments; rerunning is not expected to reproduce their bytes.

## Observed measurements

| Rows | Accepted / rejected | Validation time median (s) | Observed min–max (s) | Median peak traced allocation (MiB) |
| ---: | ---: | ---: | ---: | ---: |
| 1,000 | 500 / 500 | 0.0764 | 0.0709–0.0798 | 1.43 |
| 10,000 | 5,000 / 5,000 | 0.7201 | 0.7196–0.7587 | 13.41 |
| 25,000 | 12,500 / 12,500 | 1.9371 | 1.9222–1.9389 | 33.96 |

These are `validate()` wall-clock times **with tracemalloc enabled**. They include schema/CSV parsing, field and cross-field validation, complete duplicate detection and construction of returned reports. Tracing adds overhead; these numbers are not uninstrumented throughput measurements. Peak traced bytes concern Python allocations during validation, including the retained result. They are **not total process RSS**, total input+output memory or a memory limit.

Fixture construction, interpreter startup/imports, process launching, result serialization/hashing and CLI clean/reject artifact writes occur outside the timed/traced region. Pre-existing source/schema memory is therefore not included in the peak. Values use 1 MiB = 1,048,576 bytes. Min/max describe these three repetitions; they are not confidence intervals or multiple independent workloads.

Time and traced allocation increase across these three sizes. That is consistent with this implementation retaining parsed rows, normalized values and reject/report structures in memory. Three points on one fixed-width fixture do not establish asymptotic complexity or a maximum safe file size. No before/after optimization, load-service result or speedup is claimed.

## Workload and independent oracle

Each ten-row group has unique IDs across groups and this exact partition:

| Row in group | Behavior |
| ---: | --- |
| 1–2 | Same normalized ID; both rejected as duplicates |
| 3 | Invalid stock integer; dependent numeric comparison skipped |
| 4 | Reserved amount exceeds stock; stock-limit rule rejects |
| 5 | End date before start; date-order rule rejects |
| 6 | Optional end date blank; accepted |
| 7–10 | Valid rows; accepted |

Half the records reject. Expected counts are derived from group arithmetic, not from a previous validator output: accepted/rejected=rows/2, duplicate errors=rows/5, cross-field errors=rows/5, invalid-value errors=rows/10. A hand-checked ten-row test verifies exact rejected record numbers, accepted IDs and rule identifiers. Three repeats share one deterministic workload; they do not constitute a multi-seed data evaluation.

Every measured run must match those counts, keep the input hash, and agree on input/schema **and the full validation-result hash** across repetitions. Thus equal totals alone cannot hide changed record content. No operational inventory or company/client data is bundled. Large CSV fixtures and full per-record results are generated transiently, not committed.

## Verification and limits

Check the committed evidence without remeasuring performance:

```sh
python3 verify_scaling.py
```

The [reviewer walkthrough](VERIFYING_SCALING.md) gives expected output, a failing control and precise limits. It recomputes complete validation-result hashes and checks sample arithmetic; it does not attest historical timing or hardware. CI runs this command alongside the small fresh-worker smoke.

```sh
python3 -m unittest discover -s tests -v
python3 demo.py
```

At the midday measurement milestone, 44 tests passed locally on Python 3.12.16/Linux: the prior 36 plus 8 new harness tests for exact fixture membership, scaling partitions, rejected configs, independently calculated medians, result drift, wrong validator output, subprocess portability, CLI failure and worker failure. The evening evidence verifier adds 8 tests, bringing the suite to 52. The existing three CLI demos pass. CI adds a 100-row/two-process correctness smoke for Python 3.11–3.13, with no timing threshold and no comparison to host-specific measured numbers.

The lab still targets modest local exports with in-memory processing. Row width, string length, rejection density, rule count, hardware, interpreter, runtime load and disk output all affect actual cost. Future work should compare rejection-density and wider-record workloads before selecting a streaming/persistent design; keep correctness oracles and input preservation in those comparisons.
