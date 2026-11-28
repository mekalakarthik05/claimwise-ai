"""Evaluate strict JSON adherence and field-level metrics on a held-out split."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

try:
    from .dataset_utils import read_jsonl, validate_task_output
    from .train_qlora import MODEL_ID, format_prompt, require_model_acknowledgements
except ImportError:
    from dataset_utils import read_jsonl, validate_task_output
    from train_qlora import MODEL_ID, format_prompt, require_model_acknowledgements


def parse_prediction(text: str) -> dict[str, Any] | None:
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def is_schema_valid(task: str, value: Any) -> bool:
    try:
        validate_task_output(task, value)
    except (KeyError, TypeError, ValueError):
        return False
    return True


def calculate_metrics(references: list[dict], predictions: list[dict | None]) -> dict[str, Any]:
    if len(references) != len(predictions):
        raise ValueError("references and predictions must have the same length")
    valid = [
        prediction is not None and is_schema_valid(reference["task"], prediction)
        for reference, prediction in zip(references, predictions)
    ]
    exact_matches = [
        bool(ok and prediction == reference["output"])
        for ok, reference, prediction in zip(valid, references, predictions)
    ]
    task_metrics = {}
    for task in sorted({reference["task"] for reference in references}):
        indices = [index for index, row in enumerate(references) if row["task"] == task]
        task_metrics[task] = {
            "records": len(indices),
            "schema_validity_rate": sum(valid[index] for index in indices) / len(indices),
            "exact_structured_match_rate": sum(exact_matches[index] for index in indices) / len(indices),
        }

    fields = sorted({field for reference in references for field in reference["output"]})
    field_metrics: dict[str, dict[str, float]] = {}
    for field in fields:
        exact = 0
        true_positive = false_positive = false_negative = 0
        for reference, prediction in zip(references, predictions):
            gold = reference["output"].get(field)
            predicted = prediction.get(field) if isinstance(prediction, dict) else None
            exact += int(gold == predicted)
            if isinstance(gold, list) and isinstance(predicted, list):
                gold_items, predicted_items = set(map(str, gold)), set(map(str, predicted))
                true_positive += len(gold_items & predicted_items)
                false_positive += len(predicted_items - gold_items)
                false_negative += len(gold_items - predicted_items)
        denominator = 2 * true_positive + false_positive + false_negative
        field_metrics[field] = {
            "exact_match": exact / len(references) if references else 0.0,
            "list_precision": true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0,
            "list_recall": true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0,
            "list_f1": 2 * true_positive / denominator if denominator else 0.0,
        }

    return {
        "records": len(references),
        "schema_validity_rate": sum(valid) / len(valid) if valid else 0.0,
        "exact_structured_match_rate": sum(exact_matches) / len(exact_matches) if exact_matches else 0.0,
        "valid_schema_records": sum(valid),
        "task_metrics": task_metrics,
        "field_metrics": field_metrics,
        "unsupported_statement_rate": None,
        "abstention_quality": None,
        "metric_note": (
            "Exact synthetic-reference metrics do not establish clinical or insurance suitability. "
            "Unsupported-statement and abstention quality require independently annotated judgments; "
            "they are intentionally not fabricated."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model-kind", choices=("base", "adapter"), required=True)
    parser.add_argument("--adapter-dir", type=Path)
    parser.add_argument("--base-model", default=MODEL_ID)
    parser.add_argument("--max-new-tokens", type=int, default=512)
    args = parser.parse_args()
    if args.model_kind == "adapter" and args.adapter_dir is None:
        parser.error("--adapter-dir is required when --model-kind=adapter")
    records = read_jsonl(args.data)
    base_revision, _ = require_model_acknowledgements()
    metadata = None
    if args.model_kind == "adapter":
        metadata_path = args.adapter_dir.parent / "metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not metadata.get("trained") or not metadata.get("base_revision"):
            raise RuntimeError("Adapter metadata does not identify a trained adapter and base revision")
        if metadata["model_id"] != args.base_model or metadata["base_revision"] != base_revision:
            raise RuntimeError("Adapter base model/revision does not match the requested verified revision")

    try:
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except ImportError as error:
        raise RuntimeError(
            "Model evaluation dependencies are optional. Install model/training-requirements.txt."
        ) from error

    model = AutoModelForCausalLM.from_pretrained(
        args.base_model, revision=base_revision, device_map="auto"
    )
    if args.model_kind == "adapter":
        model = PeftModel.from_pretrained(model, args.adapter_dir)
        tokenizer = AutoTokenizer.from_pretrained(args.adapter_dir)
    else:
        tokenizer = AutoTokenizer.from_pretrained(args.base_model, revision=base_revision)
    model.eval()
    predictions = []
    for record in records:
        prompt = format_prompt(record)
        inputs = tokenizer(prompt, return_tensors="pt").to(model.device)
        with torch.no_grad():
            generated = model.generate(
                **inputs,
                max_new_tokens=args.max_new_tokens,
                do_sample=False,
                pad_token_id=tokenizer.eos_token_id,
            )
        completion = tokenizer.decode(
            generated[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True
        )
        predictions.append(parse_prediction(completion))
    report = calculate_metrics(records, predictions)
    report.update({
        "model_kind": args.model_kind,
        "adapter_version": metadata.get("adapter_version") if metadata else None,
        "base_model": args.base_model,
        "base_revision": base_revision,
        "split": str(args.data),
    })
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
