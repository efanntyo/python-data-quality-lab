# Cross-field ordering rules

New independent implementation, 5 December 2026. No upstream code or operational data added.

```sh
python3 -m dq_lab examples/cross-field.csv --schema examples/cross-field.schema.json --output out-rules
```

Expected exit status: **1**, with this summary:

```json
{"accepted": 2, "errors_by_code": {"cross_field": 2, "invalid_value": 1}, "rejected": 2, "total": 4}
```

Run `python3 demo.py` for a self-checking version that verifies rule identifiers and deletes temporary outputs. Record B violates both ordering rules, D has an invalid numeric operand, and A/C pass (including an optional blank end date). Rejected record B retains its original cells and has `code: "cross_field"` with `rule_id: "stock-limit"` and `rule_id: "date-order"` in the two error objects.

Add an optional `rules` list to a version-1 schema:

```json
{"id": "stock-limit", "left": "reserved", "op": "le", "right": "available"}
```

Each entry must contain exactly these four keys. IDs must be unique, nonempty strings without outer whitespace. Operands must be distinct existing columns. `le` means left <= right; equality passes. Two integer/decimal columns may be compared, including mixed numeric types; two dates may be compared. String/enum comparisons, constants, expressions and conditional rules are unsupported and rejected at schema validation, even for empty exports. There is no eval or inferred rule.

Comparisons use normalized values and exact Decimal ordering or calendar dates. Invalid operands suppress that comparison to avoid cascading field errors; an optional blank operand also skips comparison. A skipped optional comparison is not proof of business completeness: make the field required when it must be present. Independent rules still run, and duplicate detection still rejects every matching normalized key, including a row that fails a cross-field rule. Error counts count issues, not rejected records.

Existing schemas without `rules` keep the original behavior and artifact format. Ordered rule definitions contribute to the schema hash. Reports preserve input and declared rule order, with no timestamps. No schema-version or release tag was introduced for this additive milestone.

Validation: Python 3.12.16/Linux, 36 test methods passed; all three real-process CLI demos passed. Eight new groups exercise numeric/date equality, leap-day ordering, independent failures/raw preservation, missing/invalid operands, decimal precision, duplicate interaction, invalid schemas and repeatable CLI output/fatal schema handling. Larger-export performance is still unmeasured; the in-memory and single-writer limitations remain.
