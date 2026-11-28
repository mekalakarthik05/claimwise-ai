"""Validate the strict ClaimWise-SLM synthetic JSONL dataset."""

from __future__ import annotations

import argparse
from pathlib import Path

try:
    from .dataset_utils import read_jsonl, validate_unique_records
except ImportError:
    from dataset_utils import read_jsonl, validate_unique_records


def validate(path: str | Path) -> int:
    records = read_jsonl(Path(path))
    validate_unique_records(records)
    print(f"Validated {len(records)} synthetic JSONL records")
    return len(records)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "path",
        nargs="?",
        default=str(Path(__file__).resolve().parents[1] / "datasets" / "samples.jsonl"),
    )
    args = parser.parse_args()
    validate(args.path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
