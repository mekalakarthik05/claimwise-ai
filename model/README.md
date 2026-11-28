# ClaimWise-SLM preparation path

This tree contains synthetic instruction data, a Qwen3-1.7B QLoRA training scaffold, strict output validation, evaluation tools, and a private inference worker. It does **not** contain trained weights. No training, base-model download, or adapter evaluation has been completed. The deterministic backend remains authoritative and works with model inference disabled.

## Dataset and provenance

The eight task contracts are defined in `datasets/schema.json` and enforced without third-party validation dependencies:

- Medical diagnosis extraction with supporting text, document/page provenance, and uncertainty.
- Laboratory result extraction with exact measured values, units, and provenance.
- Hospital bill understanding that excludes invoice metadata from line items.
- Policy clause interpretation with exact wording, page, conditions, and uncertainties.
- Evidence-to-policy matching with an explicit uncertain state.
- Missing-information detection without treating unknown fields as satisfied.
- Contradictory-evidence identification with both source references.
- Structured assessment explanations that require deterministic financial calculations to remain outside the model.

`datasets/constructed.jsonl` contains 800 deterministic synthetic examples (100 per task); `datasets/tasks/` contains one validated JSONL file per task. Provenance records include generator version, seed, scenario, and `no_real_data: true`. `datasets/splits/` contains group-separated files: 640 training, 80 validation, and 80 test examples. Each split includes all eight tasks. Duplicate IDs, duplicate task/input content, task-schema violations, and group/document/input leakage are rejected.

The user-provided six-document Dengue claim pack is **held out**. It is not included in the dataset or model test split and must not be used for training or validation. It is reserved for the separate deterministic integration regression and benchmark only.

Regenerate and validate the checked-in splits from the repository root:

```powershell
python -m model.scripts.generate_synthetic --output model\datasets\constructed.jsonl --task-output-dir model\datasets\tasks --groups 100 --examples-per-group 8 --seed 42 --overwrite
python -m model.scripts.validate_dataset model\datasets\constructed.jsonl
python -m model.scripts.split_dataset --input model\datasets\constructed.jsonl --output-dir model\datasets\splits --seed 42 --overwrite
python -m unittest model.tests.test_preparation
```

`datasets/samples.jsonl` is one additional hand-authored synthetic schema fixture; it is not the six-document claim pack.

## QLoRA training

Training dependencies are optional and isolated in `training-requirements.txt`; they are not part of the backend environment. The training path requires Linux with a compatible CUDA GPU, 4-bit quantization support, and sufficient temporary GPU memory. It does not silently fall back to CPU training.

Before any base-model download, independently verify the exact `Qwen/Qwen3-1.7B` revision and its current license. This repository has not verified either. The operator must supply an exact revision and explicit acknowledgement:

```powershell
$env:CLAIMWISE_BASE_REVISION = "<exact independently verified revision>"
$env:CLAIMWISE_MODEL_LICENSE_VERIFIED = "I_VERIFIED_MODEL_LICENSE_AND_REVISION"
python -m pip install -r model\training-requirements.txt
python -m model.scripts.train_qlora --train model\datasets\splits\train.jsonl --validation model\datasets\splits\validation.jsonl --output-dir model\outputs\run-001 --version 1.0.0
```

The config in `configs/qlora.yaml` controls rank, alpha, dropout, batch sizes, sequence length, learning rate, epochs, quantization, precision, gradient checkpointing, logging, and checkpoint retention. Checkpoints are saved under `trainer_checkpoints/`. Resume using a checkpoint from that same run:

```powershell
python -m model.scripts.train_qlora --train model\datasets\splits\train.jsonl --validation model\datasets\splits\validation.jsonl --output-dir model\outputs\run-001 --version 1.0.0 --resume-from-checkpoint model\outputs\run-001\trainer_checkpoints\checkpoint-<step>
```

The export contains a PEFT adapter, tokenizer, and `metadata.json` with the base revision, operator-asserted license status, training config, dataset hashes/counts, timestamp, and framework versions. No adapter is currently present.

## Evaluation and held-out integration benchmark

Evaluation measures schema validity, exact structured output match, and field-level exact/list overlap. Unsupported-statement and abstention quality remain unscored unless independently annotated; the evaluator reports them as unavailable rather than inventing measurements.

```powershell
python -m model.scripts.evaluate --data model\datasets\splits\test.jsonl --model-kind base --output model\outputs\base-evaluation.json
python -m model.scripts.evaluate --data model\datasets\splits\test.jsonl --model-kind adapter --adapter-dir model\outputs\run-001\adapter --output model\outputs\run-001\evaluation.json
```

Both require the operator-verified revision environment variables above. Evaluate the fine-tuned adapter only after a real training run and never tune on the held-out claim pack.

Run the end-to-end deterministic sample-pack regression and stage timing report (no model inference):

```powershell
python -m model.scripts.benchmark_integration --sample-pack "C:\path\to\ClaimWise_AI_Synthetic_Dengue_Claim_Pack" --iterations 5 --output model\outputs\deterministic-benchmark.json
```

The benchmark verifies the expected synthetic allocation and reports P50/P95 for extraction, OCR, policy retrieval, evidence matching, allocation, model-inference path, PDF generation, and total request time. Its memory number is Python `tracemalloc` only, not process RSS or GPU memory. Base-Qwen and fine-tuned comparisons are marked unavailable unless actually run.

## Private inference worker

The deterministic application remains usable if the worker is absent. The worker's current live task is `structured_assessment_explanation`, with a strict structured JSON contract that marks the explanation as unverified and requires deterministic calculations. The backend treats its result as advisory only. Unsupported worker outputs are rejected; there is no success-shaped fallback.

Install `serving-requirements.txt` only in the isolated worker environment. Configure `CLAIMWISE_ADAPTER_DIR` and a high-entropy `CLAIMWISE_WORKER_TOKEN`; optionally configure `CLAIMWISE_WORKER_TIMEOUT` (1–120 seconds). The worker reports `503` until it finds valid trained metadata, adapter configuration, and weights.

```powershell
$env:CLAIMWISE_ADAPTER_DIR = "model\outputs\run-001\adapter"
$env:CLAIMWISE_WORKER_TOKEN = "<secret from your secret manager>"
python -m uvicorn model.serving.worker:app --host 127.0.0.1 --port 8081
```

`GET /health` is liveness; `GET /ready` is unavailable without an exported adapter. Keep the worker private behind an authenticated backend/proxy. Payload text and model tokens are not logged.

See `MODEL_CARD.md` for intended use, limits, and licensing status.
