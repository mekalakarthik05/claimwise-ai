# ClaimWise-SLM preparation and training status

ClaimWise-SLM is **not trained**. No base model was downloaded, no adapter or checkpoint is included, and no model quality or clinical/insurance validation has been performed.

The `model/` tree now contains a synthetic-only dataset schema and fixtures, validation/generation/splitting tools, an optional QLoRA training and evaluation path, and a private authenticated inference worker. These are preparation and integration components, not evidence that a trained model is available. The worker reports unavailable until it finds a valid exported adapter.

## Preparation and local checks

Follow [model/README.md](../model/README.md) for exact commands. The dependency-free checks are:

```powershell
python -m unittest model.tests.test_preparation
python -m model.scripts.validate_dataset model\datasets\samples.jsonl
```

Only synthetic records are included. The splitter keeps groups together and checks group/document leakage. Do not add identifiable patient, member, or claim data.

## Training and serving requirements

Before training, an operator must independently verify the exact `Qwen/Qwen3-1.7B` revision, license, model architecture, and hardware compatibility. The training script requires an exact operator-supplied revision and an explicit license-verification acknowledgement; those values are operator assertions, not a verification performed by this project.

Training and serving dependencies are intentionally isolated from the backend requirements. Training is opt-in and may require compatible GPU/quantization support. Evaluation reports schema and field-level metrics only; it does not establish medical or insurance reliability. The inference worker is intended for private networking behind the backend and requires bearer authentication. Do not expose it directly to the public internet.

No training, model download, GPU execution, adapter export, live inference, or private-worker deployment has been completed or verified here.
