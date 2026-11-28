# ClaimWise-SLM model card

## Status

This repository contains an 800-example, synthetic-only dataset, a reproducible training path, and a private worker scaffold, not a trained model. No model weights or adapter are included. No model has been evaluated for quality, safety, coverage accuracy, or production fitness. Generated fixtures are synthetic and are not evidence of real-world performance.

## Intended use and limits

The proposed assistant extracts documented medical/laboratory evidence, bill line items, and policy clauses; identifies missing or contradictory information; matches supplied evidence to policy wording; and explains a preliminary assessment for human review. It must not diagnose, determine actual insurance coverage, calculate claim allocation, or approve, reject, or settle claims. Deterministic application rules remain authoritative for all financial calculations. Outputs are unverified assistance and require review against source documents and applicable policy wording. It is not a substitute for professional or legal judgment.

## Base model and licensing

The training configuration targets `Qwen/Qwen3-1.7B`. The exact upstream revision and current license status have **not** been independently verified by this project. Before any model download or training, the operator must independently verify both and supply an exact revision using `CLAIMWISE_BASE_REVISION` plus the explicit acknowledgement `CLAIMWISE_MODEL_LICENSE_VERIFIED=I_VERIFIED_MODEL_LICENSE_AND_REVISION`. The checkpoint metadata records that this assertion came from the operator; it does not represent independent verification. No revision hash or license is invented here.

## Data

`datasets/constructed.jsonl` has 800 generated examples: 100 for each of the eight task schemas. Group-safe splits contain 640 training, 80 validation, and 80 test examples. Every generated record has source, generator, version, seed, scenario, and no-real-data provenance labels. Duplicate task/input data and group/document/input leakage are rejected. The six-document Dengue sample pack is excluded from all model splits and reserved for deterministic integration regression only. Do not place real patient, member, or claim data in this directory or use it for this preparation path.

## Training and evaluation

See `README.md` for the opt-in commands. Training requires a suitable temporary CUDA GPU and optional dependencies in `training-requirements.txt`; it is never run by validation or tests. Evaluation reports schema validity, exact structured match, and field-level exact-match/list-overlap metrics on the held-out model test split. Unsupported-statement and abstention quality require independently annotated judgments and are not claimed. No base-model or adapter evaluation has been produced; current dataset metrics do not establish clinical, insurance, or fairness suitability.

## Serving

The optional worker is intended for private network deployment behind an authenticated backend. It validates structured assessment-explanation output and rejects requests when no valid exported adapter is present. The backend treats generated text as advisory and never delegates allocation to the model. It is not production-ready or a public API.
