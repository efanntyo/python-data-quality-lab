"""Schema validation, conservative normalization and complete duplicate detection."""

from collections import Counter
import csv
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
import re


class QualityError(ValueError):
    """A file or schema cannot be interpreted safely."""


TYPES = {"string", "integer", "decimal", "date", "enum"}
NUMBER = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?\Z")
INTEGER = re.compile(r"[+-]?[0-9]+\Z")


def _decimal(value):
    if len(value) > 128 or not NUMBER.fullmatch(value):
        raise ValueError("expected a plain finite decimal (no exponent or separator)")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("expected a decimal") from exc
    if number == 0:
        return "0"
    return format(number, "f").rstrip("0").rstrip(".") if "." in value else str(int(number))


def check_schema(schema):
    """Reject unknown options and ambiguous rules instead of ignoring them."""
    if not isinstance(schema, dict) or set(schema) - {"version", "columns", "unique_by", "rules"}:
        raise QualityError("schema must contain only version, columns, unique_by and rules")
    if type(schema.get("version")) is not int or schema["version"] != 1:
        raise QualityError("schema version must be 1")
    columns = schema.get("columns")
    if not isinstance(columns, dict) or not columns:
        raise QualityError("columns must be a nonempty object")
    for name, rule in columns.items():
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise QualityError("column names must be nonempty and have no outer whitespace")
        if not isinstance(rule, dict) or set(rule) - {"type", "required", "min", "max", "values"}:
            raise QualityError(f"invalid rule/options for {name}")
        kind = rule.get("type")
        if not isinstance(kind, str) or kind not in TYPES:
            raise QualityError(f"unknown type for {name}")
        if "required" in rule and type(rule["required"]) is not bool:
            raise QualityError(f"required must be boolean for {name}")
        if kind == "enum":
            values = rule.get("values")
            if (not isinstance(values, list) or not values
                    or any(not isinstance(v, str) or not v or v != v.strip() for v in values)
                    or len(set(values)) != len(values)):
                raise QualityError(f"values must be unique nonempty strings for {name}")
        elif "values" in rule:
            raise QualityError(f"values only applies to enum: {name}")
        for bound in ("min", "max"):
            if bound not in rule:
                continue
            if kind not in {"integer", "decimal"}:
                raise QualityError(f"numeric bounds only apply to numeric columns: {name}")
            # Strings avoid rounding a JSON float before Decimal sees it.
            if not isinstance(rule[bound], str):
                raise QualityError(f"{bound} must be a decimal string for {name}")
            try:
                _decimal(rule[bound])
            except ValueError as exc:
                raise QualityError(f"invalid {bound} for {name}: {exc}") from exc
        if "min" in rule and "max" in rule and Decimal(rule["min"]) > Decimal(rule["max"]):
            raise QualityError(f"min exceeds max for {name}")
    unique = schema.get("unique_by", [])
    if (not isinstance(unique, list)
            or any(not isinstance(k, str) or k not in columns for k in unique)
            or len(set(unique)) != len(unique)):
        raise QualityError("unique_by must be a list of distinct known column names")
    if any(not columns[k].get("required", True) for k in unique):
        raise QualityError("unique_by columns must be required")
    rules = schema.get("rules", [])
    if not isinstance(rules, list):
        raise QualityError("rules must be a list")
    identifiers = set()
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"id", "left", "op", "right"}:
            raise QualityError("cross-field rules require exactly id, left, op and right")
        identifier = rule["id"]
        if (not isinstance(identifier, str) or not identifier.strip()
                or identifier != identifier.strip() or identifier in identifiers):
            raise QualityError("rule IDs must be unique nonempty strings without outer whitespace")
        identifiers.add(identifier)
        left, right = rule["left"], rule["right"]
        if any(not isinstance(k, str) or k not in columns for k in (left, right)) or left == right:
            raise QualityError("rule operands must be distinct known columns")
        if rule["op"] != "le":
            raise QualityError("only the le (less than or equal) cross-field operator is supported")
        kinds = {columns[left]["type"], columns[right]["type"]}
        if not (kinds <= {"integer", "decimal"} or kinds == {"date"}):
            raise QualityError("le requires two numeric columns or two date columns")
    return schema


def normalize(value, rule):
    value = value.strip()
    if not value:
        if rule.get("required", True):
            raise ValueError("required value is blank")
        return ""
    kind = rule["type"]
    if kind == "integer":
        if len(value) > 128 or not INTEGER.fullmatch(value):
            raise ValueError("expected a whole integer")
        value = str(int(value))
    elif kind == "decimal":
        value = _decimal(value)
    elif kind == "date":
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("expected an ISO date YYYY-MM-DD") from exc
        if parsed.isoformat() != value:
            raise ValueError("expected an ISO date YYYY-MM-DD")
    elif kind == "enum" and value not in rule["values"]:
        raise ValueError("value is not in the allowed enum")
    if kind in {"integer", "decimal"}:
        number = Decimal(value)
        if "min" in rule and number < Decimal(rule["min"]):
            raise ValueError(f"value is below minimum {rule['min']}")
        if "max" in rule and number > Decimal(rule["max"]):
            raise ValueError(f"value is above maximum {rule['max']}")
    return value


def validate(source, schema):
    """Validate UTF-8 CSV bytes. No filesystem writes and no inferred corrections."""
    check_schema(schema)
    if not isinstance(source, bytes):
        raise QualityError("source must be bytes")
    try:
        text = source.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise QualityError("input must be UTF-8 CSV (a UTF-8 BOM is accepted)") from exc
    if "\x00" in text:
        raise QualityError("NUL characters are not supported")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = next(reader, None)
        if header is None:
            raise QualityError("CSV header is missing")
        if len(header) != len(set(header)):
            raise QualityError("duplicate CSV header names")
        columns = schema["columns"]
        if set(header) != set(columns):
            raise QualityError("CSV header must match schema columns exactly")
        rows = []
        unique = schema.get("unique_by", [])
        for record, cells in enumerate(reader, 1):
            row = {"record": record, "line_end": reader.line_num,
                   "raw": cells, "normalized": {}, "errors": []}
            if len(cells) != len(header):
                row["errors"].append({"column": None, "code": "row_width",
                                      "message": f"expected {len(header)} cells, got {len(cells)}"})
            else:
                for name, raw in zip(header, cells):
                    try:
                        row["normalized"][name] = normalize(raw, columns[name])
                    except ValueError as exc:
                        row["errors"].append({"column": name, "code": "invalid_value",
                                              "message": str(exc)})
            for rule in schema.get("rules", []):
                left, right = rule["left"], rule["right"]
                values = row["normalized"]
                # Invalid/blank operands already have field semantics; never infer missing values.
                if not values.get(left) or not values.get(right):
                    continue
                convert = date.fromisoformat if columns[left]["type"] == "date" else Decimal
                if convert(values[left]) > convert(values[right]):
                    row["errors"].append({"column": left, "code": "cross_field",
                                          "rule_id": rule["id"],
                                          "message": f"{left} must be less than or equal to {right}"})
            rows.append(row)
    except csv.Error as exc:
        raise QualityError(f"malformed CSV near physical line {reader.line_num}: {exc}") from exc

    # Count all successfully parsed keys, including rows invalid in non-key fields.
    # Every member of a duplicate group is rejected, so no arbitrary winner is chosen.
    def key(row):
        values = row["normalized"]
        return tuple(values[k] for k in unique) if unique and all(k in values for k in unique) else None

    counts = Counter(key(row) for row in rows if key(row) is not None)
    for row in rows:
        row_key = key(row)
        if row_key is not None and counts[row_key] > 1:
            row["errors"].append({"column": ",".join(unique), "code": "duplicate_key",
                                  "message": "all rows sharing this normalized key are rejected"})
    rejected = [row for row in rows if row["errors"]]
    clean = [row["normalized"] for row in rows if not row["errors"]]
    schema_bytes = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode("utf-8")
    report = {"format_version": 1, "source_sha256": hashlib.sha256(source).hexdigest(),
              "schema_sha256": hashlib.sha256(schema_bytes).hexdigest(),
              "summary": {"total": len(rows), "accepted": len(clean), "rejected": len(rejected),
                          "errors_by_code": dict(sorted(Counter(
                              e["code"] for row in rejected for e in row["errors"]).items()))},
              "normalization": ["trim outer whitespace", "canonical integer/decimal text",
                                "strict ISO dates", "case-sensitive strings and enums"],
              "issues": [{k: row[k] for k in ("record", "line_end", "errors")} for row in rejected]}
    return {"columns": list(columns), "clean": clean, "rejected": rejected, "report": report}
