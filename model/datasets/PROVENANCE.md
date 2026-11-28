# ClaimWise-SLM dataset provenance

## Source and generation

`constructed.jsonl` is generated locally by `model/scripts/generate_synthetic.py` using deterministic templates and Python's seeded `random.Random`. It contains no copied records, text, or expected answers from the six-document ClaimWise Dengue sample pack. It uses synthetic placeholder identities, synthetic document names, and synthetic policy/bill statements.

The checked-in generator configuration is seed `42`, `100` synthetic groups, and `8` task examples per group. It yields 800 records: 100 examples for each of the eight tasks listed in `schema.json`. `tasks/` holds the corresponding task-isolated JSONL datasets, and `constructed.jsonl` combines them for splitting/training. Each record identifies its generator/version, seed, scenario, and `no_real_data: true`. `samples.jsonl` is a separately hand-authored, generic synthetic fixture and is not included in these generated splits.

## Split policy

`model/scripts/split_dataset.py` assigns each complete `group_id` to exactly one split with a deterministic SHA-256 ordering. The checked-in `splits/` currently contains:

| Split | Groups | Records | Records per task |
|---|---:|---:|---:|
| Train | 80 | 640 | 80 |
| Validation | 10 | 80 | 10 |
| Test | 10 | 80 | 10 |

Every split contains examples for all eight tasks. The splitter rejects duplicate group/document IDs and duplicate task/input text across splits. The validator rejects malformed task outputs, unsupported tasks, extra keys, missing provenance, non-synthetic provenance, and non-positive source page numbers.

## Held-out sample pack

The six-document synthetic Dengue pack is reserved for end-to-end deterministic integration regression and latency benchmarking. Its source documents and expected allocation answers must not be added to training, validation, or model test data. The regression test is separate from the model test split and is not used to select checkpoints or tune prompts.

## Reproducibility

Regenerate from the repository root:

```powershell
python -m model.scripts.generate_synthetic --output model\datasets\constructed.jsonl --task-output-dir model\datasets\tasks --groups 100 --examples-per-group 8 --seed 42 --overwrite
python -m model.scripts.split_dataset --input model\datasets\constructed.jsonl --output-dir model\datasets\splits --seed 42 --overwrite
python -m model.scripts.validate_dataset model\datasets\constructed.jsonl
```

Changing the generator, seed, group count, or task schema changes the dataset and should be recorded here. These small, highly templated synthetic data are suitable only for validating the training pipeline and output shape; they are not enough to establish model quality or insurance-domain performance.
