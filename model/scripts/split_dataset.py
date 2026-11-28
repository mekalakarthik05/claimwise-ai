"""Deterministically split records by group, preventing document/group leakage."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

try:
    from .dataset_utils import read_jsonl, validate_unique_records, write_jsonl
except ImportError:
    from dataset_utils import read_jsonl, validate_unique_records, write_jsonl


def split_records(records: list[dict], seed: int, train: float, validation: float) -> dict[str, list[dict]]:
    test = 1.0 - train - validation
    if min(train, validation, test) <= 0 or abs(train + validation + test - 1.0) > 1e-9:
        raise ValueError("train and validation ratios must be positive and sum to less than 1")
    validate_unique_records(records)
    group_ids = sorted({record["group_id"] for record in records})
    ordering = sorted(
        group_ids,
        key=lambda group_id: hashlib.sha256(f"{seed}:{group_id}".encode("utf-8")).hexdigest(),
    )
    if len(ordering) < 3:
        raise ValueError("at least 3 distinct groups are required for train/validation/test")
    train_end = min(len(ordering) - 2, max(1, int(len(ordering) * train)))
    validation_end = max(train_end + 1, int(len(ordering) * (train + validation)))
    validation_end = min(validation_end, len(ordering) - 1)
    assignments = {
        group_id: (
            "train" if index < train_end
            else "validation" if index < validation_end
            else "test"
        )
        for index, group_id in enumerate(ordering)
    }
    result = {name: [] for name in ("train", "validation", "test")}
    for record in records:
        result[assignments[record["group_id"]]].append(record)
    assert_no_leakage(result)
    tasks = {record["task"] for record in records}
    if len(tasks) > 1:
        for split_name, split_records in result.items():
            missing_tasks = tasks - {record["task"] for record in split_records}
            if missing_tasks:
                raise ValueError(f"{split_name} split is missing task types: {sorted(missing_tasks)}")
    return result


def assert_no_leakage(splits: dict[str, list[dict]]) -> None:
    for field in ("group_id", "document_id"):
        seen: dict[str, str] = {}
        for split_name, records in splits.items():
            for record in records:
                value = record[field]
                if value in seen and seen[value] != split_name:
                    raise ValueError(f"{field} leakage across {seen[value]} and {split_name}: {value}")
                seen[value] = split_name
    seen_inputs: dict[str, str] = {}
    for split_name, records in splits.items():
        for record in records:
            fingerprint = json.dumps(
                {"task": record["task"], "input": record["input"]},
                ensure_ascii=False,
                sort_keys=True,
            )
            if fingerprint in seen_inputs and seen_inputs[fingerprint] != split_name:
                raise ValueError(f"duplicate task/input content across {seen_inputs[fingerprint]} and {split_name}")
            seen_inputs[fingerprint] = split_name


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--train", type=float, default=0.8)
    parser.add_argument("--validation", type=float, default=0.1)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    records = read_jsonl(args.input)
    splits = split_records(records, args.seed, args.train, args.validation)
    destinations = [args.output_dir / f"{name}.jsonl" for name in splits]
    manifest_path = args.output_dir / "split_manifest.json"
    existing = [path for path in destinations + [manifest_path] if path.exists()]
    if existing and not args.overwrite:
        raise FileExistsError(f"Refusing to overwrite existing split artifacts: {existing}")
    for name, split_records_list in splits.items():
        write_jsonl(args.output_dir / f"{name}.jsonl", split_records_list, overwrite=args.overwrite)
    manifest = {
        "seed": args.seed,
        "ratios": {"train": args.train, "validation": args.validation, "test": 1 - args.train - args.validation},
        "counts": {name: len(items) for name, items in splits.items()},
        "group_counts": {name: len({item["group_id"] for item in items}) for name, items in splits.items()},
        "task_counts": {
            name: {
                task: sum(item["task"] == task for item in items)
                for task in sorted({record["task"] for record in records})
            }
            for name, items in splits.items()
        },
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote split files to {args.output_dir}: {manifest['counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
