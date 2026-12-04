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
