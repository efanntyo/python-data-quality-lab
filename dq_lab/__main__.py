"""CLI: validate first, stage complete artifacts, then publish a new output directory."""

import argparse
import csv
import json
from pathlib import Path
import shutil
import sys
import tempfile

from .core import QualityError, validate


def _object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise QualityError(f"duplicate JSON schema key: {key}")
        obj[key] = value
    return obj


def run(input_path, schema_path, output_path):
    output = Path(output_path)
    if output.exists() or output.is_symlink():
        raise QualityError("output path already exists; choose a new directory")
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"), object_pairs_hook=_object)
    result = validate(Path(input_path).read_bytes(), schema)
    if not output.parent.is_dir():
        raise QualityError("output parent directory does not exist")
    staging = Path(tempfile.mkdtemp(prefix=".dq-stage-", dir=output.parent))
    try:
        with (staging / "clean.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=result["columns"], lineterminator="\n")
            writer.writeheader()
            writer.writerows(result["clean"])
        with (staging / "rejected.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
            for row in result["rejected"]:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        (staging / "report.json").write_text(
            json.dumps(result["report"], ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        # A new-directory contract prevents accidental reruns over earlier artifacts.
        # This is a local single-writer CLI, not a concurrent filesystem service.
        if output.exists() or output.is_symlink():
            raise QualityError("output appeared during validation; choose a new directory")
        staging.rename(output)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return result["report"]["summary"]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate UTF-8 CSV using an explicit JSON schema.")
    parser.add_argument("input", help="input CSV (never modified)")
    parser.add_argument("--schema", required=True, help="version 1 JSON schema")
    parser.add_argument("--output", required=True, help="new output directory; parent must exist")
    args = parser.parse_args(argv)
    try:
        summary = run(args.input, args.schema, args.output)
    except (OSError, ValueError, csv.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, sort_keys=True))
    return 1 if summary["rejected"] else 0


if __name__ == "__main__":
    sys.exit(main())
