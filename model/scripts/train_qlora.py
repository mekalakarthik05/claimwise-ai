"""QLoRA fine-tuning; this script never downloads or trains unless invoked."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

try:
    from .dataset_utils import read_jsonl, validate_unique_records
    from .split_dataset import assert_no_leakage
except ImportError:
    from dataset_utils import read_jsonl, validate_unique_records
    from split_dataset import assert_no_leakage

LICENSE_ACCEPTANCE = "I_VERIFIED_MODEL_LICENSE_AND_REVISION"
MODEL_ID = "Qwen/Qwen3-1.7B"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_model_acknowledgements() -> tuple[str, str]:
    revision = os.environ.get("CLAIMWISE_BASE_REVISION", "").strip()
    acceptance = os.environ.get("CLAIMWISE_MODEL_LICENSE_VERIFIED", "")
    if not revision:
        raise RuntimeError(
            "Set CLAIMWISE_BASE_REVISION to the exact base-model revision you independently verified."
        )
    if acceptance != LICENSE_ACCEPTANCE:
        raise RuntimeError(
            "Independently verify the base model's current license and the chosen revision, "
            f"then set CLAIMWISE_MODEL_LICENSE_VERIFIED={LICENSE_ACCEPTANCE}."
        )
    return revision, "user_asserted_verified"


def format_prompt(record: dict) -> str:
    return (
        "You are ClaimWise-SLM, an evidence extraction and explanation assistant. "
        "Use only the supplied text. Preserve source provenance, express uncertainty, "
        "and abstain when evidence is insufficient. Never calculate or decide claim settlement.\n"
        f"Task: {record['task']}\nInstruction: {record['instruction']}\n"
        f"Input: {record['input']}\nReturn only a JSON object matching the task schema.\nOutput JSON:"
    )


def format_example(record: dict, eos_token: str = "") -> str:
    return (
        f"{format_prompt(record)} "
        f"{json.dumps(record['output'], ensure_ascii=False, sort_keys=True)}{eos_token}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--validation", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--version", required=True, help="Human-assigned adapter version identifier")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[1] / "configs" / "qlora.yaml")
    parser.add_argument("--resume-from-checkpoint", type=Path)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    checkpoint_dir = args.output_dir / "trainer_checkpoints"
    if args.resume_from_checkpoint is not None:
        if not args.resume_from_checkpoint.is_dir():
            raise FileNotFoundError(f"Checkpoint directory does not exist: {args.resume_from_checkpoint}")
        try:
            args.resume_from_checkpoint.resolve().relative_to(checkpoint_dir.resolve())
        except ValueError as error:
            raise ValueError("Resume checkpoint must be inside this run's trainer_checkpoints directory") from error
    if args.output_dir.exists() and any(args.output_dir.iterdir()) and not args.overwrite and args.resume_from_checkpoint is None:
        raise FileExistsError(f"Refusing to overwrite non-empty output directory: {args.output_dir}")
    base_revision, license_status = require_model_acknowledgements()
    train_records = read_jsonl(args.train)
    validation_records = read_jsonl(args.validation)
    validate_unique_records(train_records)
    validate_unique_records(validation_records)
    assert_no_leakage({"train": train_records, "validation": validation_records})
    if not train_records or not validation_records:
        raise ValueError("Both training and validation datasets must contain records")

    try:
        import torch
        import yaml
        from datasets import Dataset
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            BitsAndBytesConfig,
            set_seed,
        )
        from trl import SFTConfig, SFTTrainer
    except ImportError as error:
        raise RuntimeError(
            "Training dependencies are optional. Install model/training-requirements.txt to train."
        ) from error

    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    set_seed(int(config["seed"]))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if config.get("base_model", MODEL_ID) != MODEL_ID:
        raise ValueError(f"Only the approved base model {MODEL_ID} is supported")
    if not torch.cuda.is_available():
        raise RuntimeError("QLoRA training requires an available CUDA GPU; no model was loaded or downloaded.")
    if not config.get("quantization_4bit", True):
        raise ValueError("This QLoRA training path requires 4-bit quantization to be enabled.")
    if bool(config["bf16"]) and not torch.cuda.is_bf16_supported():
        raise RuntimeError("bf16 is configured but unsupported by the available CUDA device.")
    train_tasks = {row["task"] for row in train_records}
    validation_tasks = {row["task"] for row in validation_records}
    if train_tasks != validation_tasks:
        raise ValueError("Training and validation splits must cover the same task types")
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, revision=base_revision)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    train_dataset = Dataset.from_list([
        {"text": format_example(row, tokenizer.eos_token or "")} for row in train_records
    ])
    validation_dataset = Dataset.from_list([
        {"text": format_example(row, tokenizer.eos_token or "")} for row in validation_records
    ])
    compute_dtype = torch.bfloat16 if config["bf16"] else torch.float16
    quantization = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=compute_dtype,
    )
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID,
        revision=base_revision,
        quantization_config=quantization,
        torch_dtype=compute_dtype,
        device_map="auto",
    )
    model = prepare_model_for_kbit_training(
        model, use_gradient_checkpointing=bool(config["gradient_checkpointing"])
    )
    model = get_peft_model(
        model,
        LoraConfig(
            r=int(config["rank"]),
            lora_alpha=int(config["alpha"]),
            lora_dropout=float(config["dropout"]),
            target_modules=[
                "q_proj", "k_proj", "v_proj", "o_proj",
                "gate_proj", "up_proj", "down_proj",
            ],
            task_type="CAUSAL_LM",
        ),
    )
    training_args = SFTConfig(
        output_dir=str(checkpoint_dir),
        per_device_train_batch_size=int(config["micro_batch_size"]),
        per_device_eval_batch_size=int(config["micro_batch_size"]),
        gradient_accumulation_steps=int(config["gradient_accumulation_steps"]),
        learning_rate=float(config["learning_rate"]),
        num_train_epochs=float(config["epochs"]),
        logging_steps=int(config["logging_steps"]),
        save_strategy=config["save_strategy"],
        eval_strategy="epoch",
        gradient_checkpointing=bool(config["gradient_checkpointing"]),
        bf16=bool(config["bf16"]),
        fp16=bool(config["fp16"]),
        max_length=int(config["sequence_length"]),
        dataset_text_field="text",
        packing=False,
        report_to=[],
        seed=int(config["seed"]),
        save_total_limit=int(config["save_total_limit"]),
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
    )
    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=train_dataset,
        eval_dataset=validation_dataset,
        processing_class=tokenizer,
    )
    trainer.train(
        resume_from_checkpoint=str(args.resume_from_checkpoint)
        if args.resume_from_checkpoint is not None
        else None
    )
    adapter_dir = args.output_dir / "adapter"
    trainer.save_model(str(adapter_dir))
    tokenizer.save_pretrained(adapter_dir)
    metadata = {
        "model_id": MODEL_ID,
        "base_revision": base_revision,
        "license_status": license_status,
        "license_note": "License and revision were asserted by the operator; not independently verified by this project.",
        "adapter_version": args.version,
        "trained": True,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "training_config": config,
        "resume_checkpoint": str(args.resume_from_checkpoint) if args.resume_from_checkpoint else None,
        "seed": config["seed"],
        "dataset_sha256": {
            "train": sha256_file(args.train),
            "validation": sha256_file(args.validation),
        },
        "record_counts": {"train": len(train_records), "validation": len(validation_records)},
        "frameworks": {
            "torch": torch.__version__,
            "transformers": __import__("transformers").__version__,
            "peft": __import__("peft").__version__,
            "trl": __import__("trl").__version__,
        },
    }
    (args.output_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Adapter export and metadata written to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
