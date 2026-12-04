import copy
import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from dq_lab.core import QualityError, check_schema, normalize, validate


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "examples/inventory.schema.json").read_text())
HEADER = "sku,warehouse,quantity,unit_cost,snapshot_date\n"
VALID = "A,WH-A,2,10.50,2026-12-05\n"


def source(*rows):
    return (HEADER + "".join(rows)).encode()


class ValidationTests(unittest.TestCase):
    def test_inventory_has_exact_expected_partition(self):
        result = validate((ROOT / "examples/inventory.csv").read_bytes(), SCHEMA)
        self.assertEqual(result["report"]["summary"], {
            "total": 8, "accepted": 2, "rejected": 6,
            "errors_by_code": {"duplicate_key": 2, "invalid_value": 4}})
        self.assertEqual(result["clean"][0]["sku"], "PIPE-001")
        self.assertEqual(result["clean"][0]["quantity"], "12")
        self.assertEqual(result["clean"][0]["unit_cost"], "12500")

    def test_decimal_precision_and_negative_zero(self):
        for value, expected in [("00120.5000", "120.5"), ("-0.000", "0"),
                                ("+12000", "12000"),
                                ("999999999999999.123456789", "999999999999999.123456789")]:
            with self.subTest(value=value):
                self.assertEqual(normalize(value, {"type": "decimal"}), expected)

    def test_nonfinite_exponent_and_locale_numbers_rejected(self):
        for value in ("NaN", "Infinity", "-inf", "1e3", "1,000", "1_000", ".5", "1.", "9" * 129):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    normalize(value, {"type": "decimal"})

    def test_numeric_range_checks(self):
        rule = {"type": "decimal", "min": "0", "max": "72"}
        self.assertEqual(normalize("72.00", rule), "72")
        for value in ("-0.01", "72.01"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize(value, rule)

    def test_integer_has_no_silent_truncation(self):
        for value in ("1.5", "1e2", "NaN", "１", "9" * 129):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize(value, {"type": "integer"})
        self.assertEqual(normalize("+0002", {"type": "integer"}), "2")

    def test_dates_require_exact_iso_and_real_calendar_date(self):
        self.assertEqual(normalize("2024-02-29", {"type": "date"}), "2024-02-29")
        for value in ("2026-02-29", "20261205", "2026-W49-6", "05/12/2026", "2026-12-05T00:00:00"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize(value, {"type": "date"})

    def test_enums_remain_case_sensitive(self):
        with self.assertRaises(ValueError):
            normalize("wh-a", SCHEMA["columns"]["warehouse"])

    def test_optional_blank_does_not_create_a_default(self):
        self.assertEqual(normalize("  ", {"type": "date", "required": False}), "")
        with self.assertRaises(ValueError):
            normalize(" ", {"type": "string"})

    def test_every_normalized_duplicate_is_rejected(self):
        data = source(VALID, " A ,WH-A,3,20,2026-12-05\n")
        result = validate(data, SCHEMA)
        self.assertEqual(len(result["clean"]), 0)
        self.assertEqual([r["record"] for r in result["rejected"]], [1, 2])
        self.assertTrue(all(r["errors"][0]["code"] == "duplicate_key" for r in result["rejected"]))

    def test_composite_key_distinguishes_warehouses(self):
        result = validate(source(VALID, "A,WH-B,2,20,2026-12-05\n"), SCHEMA)
        self.assertEqual(len(result["clean"]), 2)

    def test_invalid_nonkey_value_does_not_hide_duplicate(self):
        result = validate(source(VALID, "A,WH-A,-2,20,2026-12-05\n"), SCHEMA)
        self.assertEqual(len(result["rejected"]), 2)
        self.assertEqual(len(result["rejected"][1]["errors"]), 2)

    def test_schema_can_disable_uniqueness(self):
        schema = copy.deepcopy(SCHEMA)
        schema["unique_by"] = []
        self.assertEqual(len(validate(source(VALID, VALID), schema)["clean"]), 2)

    def test_bad_widths_are_rejected_with_original_cells(self):
        result = validate(source("A,WH-A\n", "B,WH-B,1,2,2026-12-05,extra\n", "\n"), SCHEMA)
        self.assertEqual(len(result["rejected"]), 3)
        self.assertEqual(result["rejected"][0]["raw"], ["A", "WH-A"])
        self.assertEqual(result["report"]["summary"]["errors_by_code"], {"row_width": 3})

    def test_duplicate_missing_extra_or_space_headers_are_fatal(self):
        for data in (b"sku,sku\n", b"sku,warehouse\n", (HEADER.rstrip() + ",extra\n").encode(),
                     HEADER.replace("sku", " sku").encode(), b""):
            with self.subTest(data=data), self.assertRaises(QualityError):
                validate(data, SCHEMA)

    def test_reordered_header_is_supported(self):
        data = b"warehouse,sku,quantity,unit_cost,snapshot_date\nWH-A,A,1,2,2026-12-05\n"
        result = validate(data, SCHEMA)
        self.assertEqual(result["clean"][0]["sku"], "A")
        self.assertEqual(result["columns"], list(SCHEMA["columns"]))

    def test_header_only_is_valid_empty_export(self):
        self.assertEqual(validate(HEADER.encode(), SCHEMA)["report"]["summary"]["total"], 0)

    def test_bom_crlf_and_multiline_fields(self):
        data = ('\ufeff' + HEADER.replace('\n', '\r\n') + '"A\nB",WH-A,1,2,2026-12-05\r\n').encode()
        result = validate(data, SCHEMA)
        self.assertEqual(result["clean"][0]["sku"], "A\nB")
        self.assertEqual(result["report"]["summary"]["accepted"], 1)

    def test_bad_utf8_nul_and_unclosed_quote_are_fatal(self):
        for data in (b"\xff", source(VALID).replace(b"A,", b"A\x00,"), source('"unclosed,WH-A,1,2,2026-12-05\n')):
            with self.subTest(data=data), self.assertRaises(QualityError):
                validate(data, SCHEMA)

    def test_multiline_rejection_reports_logical_record_and_physical_line(self):
        result = validate(source('"A\nB",WH-A,-1,2,2026-12-05\n'), SCHEMA)
        row = result["rejected"][0]
        self.assertEqual((row["record"], row["line_end"]), (1, 3))

    def test_hashes_and_results_are_repeatable(self):
        data = source(VALID)
        result = validate(data, SCHEMA)
        self.assertEqual(result, validate(data, SCHEMA))
        self.assertEqual(result["report"]["source_sha256"], hashlib.sha256(data).hexdigest())
        reordered = dict(reversed(list(SCHEMA.items())))
        self.assertEqual(result["report"]["schema_sha256"], validate(data, reordered)["report"]["schema_sha256"])

    def test_schema_rejects_typos_and_ambiguous_options(self):
        cases = []
        for key, value in [("type", "float"), ("min", 0), ("required", "false"), ("typo", True)]:
            schema = copy.deepcopy(SCHEMA)
            schema["columns"]["quantity"][key] = value
            cases.append(schema)
        for unique in (["missing"], ["sku", "sku"], "sku"):
            schema = copy.deepcopy(SCHEMA)
            schema["unique_by"] = unique
            cases.append(schema)
        schema = copy.deepcopy(SCHEMA)
        schema["columns"]["sku"]["required"] = False
        cases.append(schema)
        schema = copy.deepcopy(SCHEMA)
        schema["columns"]["quantity"].update(min="5", max="1")
        cases.append(schema)
        schema = copy.deepcopy(SCHEMA)
        schema["columns"]["warehouse"]["values"] = ["WH-A", "WH-A"]
        cases.append(schema)
        for schema in cases:
            with self.subTest(schema=schema), self.assertRaises(QualityError):
                check_schema(schema)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def cli(self, data, schema=SCHEMA, output=None):
        path = self.base / "input.csv"
        path.write_bytes(data)
        schema_path = self.base / "schema.json"
        schema_path.write_text(json.dumps(schema))
        output = output or self.base / "out"
        completed = subprocess.run([sys.executable, "-m", "dq_lab", str(path), "--schema", str(schema_path),
                                    "--output", str(output)], cwd=ROOT, capture_output=True, text=True)
        return completed, output, path

    def test_cli_clean_exit_and_artifact_round_trip(self):
        completed, output, path = self.cli(source(VALID))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        with (output / "clean.csv").open(newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream))[0]["unit_cost"], "10.5")
        self.assertEqual((output / "rejected.jsonl").read_text(), "")
        self.assertEqual(path.read_bytes(), source(VALID))

    def test_cli_exit_one_still_writes_all_artifacts_and_raw_rejection(self):
        data = source(VALID, " B ,WH-B,-2,10,2026-12-05\n")
        completed, output, _ = self.cli(data)
        self.assertEqual(completed.returncode, 1, completed.stderr)
        rejected = json.loads((output / "rejected.jsonl").read_text())
        self.assertEqual(rejected["raw"][0], " B ")
        self.assertEqual(json.loads((output / "report.json").read_text())["summary"]["rejected"], 1)

    def test_fatal_csv_publishes_no_partial_output(self):
        completed, output, _ = self.cli(source('"unclosed'))
        self.assertEqual(completed.returncode, 2)
        self.assertFalse(output.exists())
        self.assertEqual(list(self.base.glob(".dq-stage-*")), [])

    def test_refuses_to_overwrite_existing_output(self):
        output = self.base / "out"
        output.mkdir()
        sentinel = output / "keep.txt"
        sentinel.write_text("original")
        completed, _, _ = self.cli(source(VALID), output=output)
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(sentinel.read_text(), "original")
        self.assertFalse((output / "report.json").exists())

    def test_missing_parent_directory_is_reported(self):
        completed, output, _ = self.cli(source(VALID), output=self.base / "missing" / "out")
        self.assertEqual(completed.returncode, 2)
        self.assertFalse(output.exists())

    def test_duplicate_json_schema_keys_are_not_silently_overwritten(self):
        schema = self.base / "bad.json"
        schema.write_text('{"version":1,"version":2}')
        data = self.base / "input.csv"
        data.write_bytes(source(VALID))
        result = subprocess.run([sys.executable, "-m", "dq_lab", str(data), "--schema", str(schema),
                                 "--output", str(self.base / "out")], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("duplicate JSON schema key", result.stderr)

    def test_artifact_bytes_are_identical_across_runs(self):
        _, first, _ = self.cli(source(VALID), output=self.base / "first")
        _, second, _ = self.cli(source(VALID), output=self.base / "second")
        for name in ("clean.csv", "report.json", "rejected.jsonl"):
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())


if __name__ == "__main__":
    unittest.main()
