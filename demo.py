"""Run the actual CLI and check its artifacts without leaving generated files behind."""

import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    with tempfile.TemporaryDirectory() as directory:
        for name, expected in (("inventory", (8, 2, 6)), ("maintenance", (4, 2, 2)), ("cross-field", (4, 2, 2))):
            source = ROOT / "examples" / f"{name}.csv"
            before = hashlib.sha256(source.read_bytes()).hexdigest()
            output = Path(directory) / name
            command = [sys.executable, "-m", "dq_lab", str(source), "--schema",
                       str(source.with_suffix(".schema.json")), "--output", str(output)]
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
            require(result.returncode == 1, f"{name}: expected validation exit 1: {result.stderr}")
            report = json.loads((output / "report.json").read_text())
            summary = report["summary"]
            require(tuple(summary[k] for k in ("total", "accepted", "rejected")) == expected,
                    f"{name}: unexpected counts {summary}")
            require(hashlib.sha256(source.read_bytes()).hexdigest() == before, "source changed")
            require(report["source_sha256"] == before, "wrong source hash")
            with (output / "clean.csv").open(newline="") as stream:
                require(len(list(csv.DictReader(stream))) == expected[1], "wrong clean CSV count")
            rejects = [json.loads(line) for line in (output / "rejected.jsonl").read_text().splitlines()]
            require(len(rejects) == expected[2], "wrong reject count")
            if name == "cross-field":
                require(summary["errors_by_code"] == {"cross_field": 2, "invalid_value": 1},
                        "wrong cross-field errors")
                require([e.get("rule_id") for e in rejects[0]["errors"]] ==
                        ["stock-limit", "date-order"], "wrong rule IDs")
            rerun = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
            require(rerun.returncode == 2, "existing output should not be overwritten")
            print(f"{name}: {expected[0]} total / {expected[1]} accepted / {expected[2]} rejected; "
                  "source unchanged; overwrite refused")
    print("PASS: all three CLI workflows verified; temporary outputs removed")


if __name__ == "__main__":
    main()
