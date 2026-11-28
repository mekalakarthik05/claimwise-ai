# Testing

Run from PowerShell:

```powershell
Set-Location 'C:\path\to\claimwise-ai\backend'
python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q app tests

Set-Location 'C:\path\to\claimwise-ai\frontend'
npm ci
npm test
npm run build

Set-Location 'C:\path\to\claimwise-ai'
python -m unittest model.tests.test_preparation
python -m model.scripts.validate_dataset model\datasets\samples.jsonl
```

To run the opt-in source-grounded integration test against the user-provided, explicitly synthetic Dengue pack:

```powershell
$env:CLAIMWISE_SAMPLE_PACK_DIR = 'C:\path\to\ClaimWise_AI_Synthetic_Dengue_Claim_Pack'
Set-Location 'C:\path\to\claimwise-ai\backend'
.\.venv\Scripts\python.exe -m pytest tests\test_api.py::test_synthetic_dengue_claim_pack_upload_matches_ground_truth -q
```

The test reads the PDFs from that external folder; it does not copy them into the repository or modify them.

The backend tests create synthetic PDFs/images in memory and cover API extraction, page references, structured policy and patient fields, named policy dates, hospital bill amount/metadata filtering, eligibility and allocation rules (including identity conflicts), PDF summary generation, malformed/unsupported/oversized files, scanned-page OCR success/failure, policy clauses, labs, waiting-period rules, unavailable-model behavior, test-fixture labeling, and upload-handle closure on failure. Frontend component tests cover mounting/service status, both upload groups and structured result rendering, hidden-by-default raw evidence, browser format validation, network errors, PDF Blob download, and safe API error messaging. Model preparation tests cover synthetic data provenance, validation, splitting, and preparation utilities without loading model weights.

The suites do not establish real OCR recognition accuracy, clinical or policy correctness, real model inference/training, public deployment, hosting-provider retention, or regulatory compliance. Do not treat passing tests as evidence of those properties.
