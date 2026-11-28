# ClaimWise AI

ClaimWise AI is a stateless document assessment prototype. The React frontend sends medical records, hospital bills, and actual insurance policy files to a FastAPI request. The backend extracts text and source references, applies deterministic matching/rules, optionally requests an explanation from a privately configured ClaimWise-SLM service, and creates a preliminary PDF report in memory.

It does not have user accounts, authentication, claim history, a database, persistent file storage, a queue, or public deployment verification. It never approves or rejects a claim or promises a settlement.

## Features and limits

- Upload PDF, JPG/JPEG, and PNG documents (25 MB per file, 80 MB per request).
- Extract searchable PDF text with page references; OCR scanned pages/images with Tesseract when installed.
- Extract document-classified medical findings, laboratory results, hospital bill lines, and policy clauses with source filename/page.
- Extract policy identity, patient identifiers, validity dates, sum insured, co-payment, deductible and available room-rent terms with page provenance.
- Match documented diagnoses and expense categories only to clauses from the policy files supplied in the same request.
- Show policy verification, expense-wise evidence, and a conservative allocation summary. Estimated insurer payable remains pending unless each required input and applicable condition is evidenced; previous utilization is never inferred and is used only when explicitly stated in the supplied policy.
- Generate the structured preliminary assessment in a downloadable PDF.
- Keep uploaded bytes and generated reports within the request process; no application database or object store is used.
- Do not diagnose raw X-ray, MRI, or CT images.

Extraction and matching are heuristic and require review against the originals. OCR accuracy is not certified. ClaimWise-SLM has not been trained or validated. Model inference is disabled unless a private endpoint is explicitly configured; model assistance is separately labeled unverified and never replaces deterministic findings.

## Architecture

```text
React + TypeScript + Vite
        | multipart upload / JSON response
        v
FastAPI -> validation -> PDF/OCR -> medical and policy extraction
                         -> deterministic matching/rules
                         -> optional private ClaimWise-SLM explanation
                         -> PDF in BytesIO
        |
        +-> no database, persistent document store, or job queue
```

See [docs/STATELESS_ARCHITECTURE.md](docs/STATELESS_ARCHITECTURE.md), [docs/API.md](docs/API.md), and [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).

## Local setup (Windows PowerShell)

Install Python 3.10+, Node.js 20+, and (for real OCR) the Tesseract OCR executable. From the repository root:

```powershell
Set-Location 'C:\path\to\claimwise-ai\backend'
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

In another PowerShell terminal:

```powershell
Set-Location 'C:\path\to\claimwise-ai\frontend'
npm ci
if (!(Test-Path .env)) { Copy-Item .env.example .env }
npm run dev
```

Open the Vite URL (normally `http://localhost:5173`). The frontend `.env` uses `VITE_API_BASE_URL=http://localhost:8000`. Configure `TESSERACT_CMD` in `backend/.env` only if Tesseract is not available on `PATH`.

## Configuration and model integration

Backend settings are documented in [backend/.env.example](backend/.env.example); frontend build configuration is in [frontend/.env.example](frontend/.env.example). Never commit actual `.env` files.

To enable an already deployed private ClaimWise-SLM worker, set `CLAIMWISE_MODEL_ENABLED=true`, its private `CLAIMWISE_MODEL_ENDPOINT`, and the backend-only API key and model identifiers. The worker must implement the contract in [model/serving/worker_contract.md](model/serving/worker_contract.md). Do not enable the test fixture outside `APP_ENV=test`. An unavailable model leaves extracted evidence intact and reports a clear status.

The `model/` tree contains a synthetic-data validator/generator, leakage-safe splitter, opt-in QLoRA training and evaluation scripts, and an authenticated private inference worker. No model was downloaded or trained; no adapter is included. The exact upstream Qwen revision and license remain unverified. See [model/README.md](model/README.md) and [docs/SLM_TRAINING.md](docs/SLM_TRAINING.md).

## Tests and builds

```powershell
Set-Location 'C:\path\to\claimwise-ai\backend'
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

Tests use synthetic documents and do not establish clinical validity, OCR accuracy, model quality, or deployment readiness. See [docs/TESTING.md](docs/TESTING.md).

Current baseline on this repository: backend 20 tests, frontend 6 tests, model preparation 11 tests. The six-document synthetic claim-pack regression runs only when `CLAIMWISE_SAMPLE_PACK_DIR` points at `ClaimWise_AI_Synthetic_Dengue_Claim_Pack` and expects the published preliminary allocation (hospital bill INR 85,000; covered INR 56,500; admissible INR 81,500; co-payment INR 8,150; preliminary insurer estimate INR 73,350; patient responsibility INR 11,650; remaining sum insured INR 4,26,650). Those values are asserted by tests only — they are never hardcoded in production logic.

GitHub Actions (`.github/workflows/ci.yml`) runs the backend tests and compilation, the model dataset validation plus preparation tests, and the frontend tests and production build on every push and pull request. CI installs no large model weights and performs no GPU training.

## Deployment and privacy

Deployment targets are Vercel (frontend) and Railway (backend), configured in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) with `backend/railway.json` and `frontend/vercel.json`. Deployment templates are provided, but no public deployment has been completed or verified. There is no database layer, so no migrations are required for the first deploy. The API has no user authentication or rate limiting; CORS is not an access-control mechanism. Do not expose it to unrestricted public traffic with real health information until appropriate edge access controls, abuse limits, provider retention review, legal/privacy review, and operational safeguards are in place. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) and [docs/privacy.md](docs/privacy.md).

Application code does not intentionally persist request documents, extracted contents, or reports. Multipart parsing, operating-system memory pressure, reverse proxies, hosting logs, OCR libraries, and an enabled model host may have separate buffering or retention behavior. Review those providers and configure retention before handling real patient information.
