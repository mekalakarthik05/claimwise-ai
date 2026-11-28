# Implementation status

This status distinguishes repository implementation from external or model functionality.

| Area | Status |
|---|---|
| Stateless assessment endpoint | Implemented; synthetic API tests exercise upload, extraction, findings, and PDF response. |
| Database, accounts, claim history, and persistent storage code | Removed from the application. The legacy local SQLite file (`backend/claimwise.db`) was unreferenced and has been deleted during release preparation; local `storage/` uploads remain excluded from Git. |
| PDF/image validation and PDF extraction | Implemented and covered by synthetic tests. |
| OCR | Tesseract adapter and failure reporting implemented; tests mock OCR. Real OCR accuracy/runtime has not been measured. |
| Medical/lab/bill/policy extraction and provenance | Heuristic extraction supports multiline policy/person fields and coordinate-based itemized PDF bill tables. A source-grounded integration test verifies the supplied synthetic Dengue pack; completeness and broader accuracy are not established. |
| Matching and deterministic allocation | Structured eligibility and expense allocation include evidenced room-rent caps, explicitly named non-medical exclusions, co-payment, deductible, and prior utilization. The synthetic pack produces a preliminary INR 73,350 insurer estimate, INR 11,650 patient responsibility, and INR 426,650 remaining sum insured; human review remains mandatory and this is not approval. |
| PDF report | Generated in memory and returned as base64; the synthetic pack integration test verifies the structured allocation and the same payable/remaining amounts in the report. |
| Private SLM client | Optional private worker integration accepts a strictly validated structured-assessment explanation as advisory output. It does not drive deterministic findings or allocation. No live worker or trained model is available or verified. |
| Test model adapter | Guarded by `APP_ENV=test` and `CLAIMWISE_MODEL_TEST_MODE=true`, explicitly labeled; never real inference. |
| Frontend | Upload workflow and result/report UI implemented; 6 component/API tests pass and production build passes using the patched, audited test dependency set. |
| Model preparation | Eight strict task-specific JSON output contracts, eight separate 100-example task datasets, group-safe train/validation/test splits, resumable configurable QLoRA training, evaluation tooling, deterministic benchmark tooling, and a private authenticated worker are implemented. No model was downloaded or trained. |
| Deployment | Railway (`backend/railway.json`) and Vercel (`frontend/vercel.json`) configuration and instructions are templates; `render.yaml` is retained as an alternative backend blueprint. GitHub Actions CI (`.github/workflows/ci.yml`) is defined for backend, frontend, and model validation. No public deployment has been completed or verified. |
| Security/privacy | No authentication, user isolation, or app-level rate limiting. Public use with real health information requires additional host controls and review. |

The locked target architecture and the distinction between target decisions and current implementation are recorded in [STATELESS_ARCHITECTURE.md](./STATELESS_ARCHITECTURE.md).

## Latest local verification

- Backend clean dependency installation from `requirements-dev.txt`: passed.
- Backend tests: 20 passed with the synthetic claim-pack path enabled; 6 upstream/deprecation warnings. A live HTTP upload of the six PDFs returned 200 and a valid PDF report with the same allocation values.
- Python compilation: passed.
- Model preparation tests: 11 passed; 800 generated examples validate and split into 640/80/80 across all eight tasks. Each isolated task dataset contains 100 valid records. Searches of all model JSONL data found none of the held-out sample-pack identifiers; no model training or weight updates occurred.
- Sample-pack regression: passed with the six external PDFs and model inference disabled; expected bill/admissibility/co-payment/payable/patient/remaining values matched.
- Deterministic sample-pack benchmark: completed 5 iterations, with end-to-end P50 1,326.695 ms and P95 2,891.118 ms on this local Windows run. Document extraction was P50 219.364 ms / P95 1,082.972 ms; policy retrieval 26.085/182.799 ms; evidence matching 31.179/124.142 ms; allocation 139.889/714.927 ms; PDF generation 764.071/1,307.481 ms. OCR was not invoked for these text-based PDFs; SLM inference was disabled. Peak traced Python memory was 20,284,717 bytes and excludes native/GPU allocations. These local five-run measurements are noisy and are not production SLOs.
- Base Qwen evaluation and fine-tuned-adapter evaluation: not run. The available Windows Python has PyTorch but reports CUDA unavailable; `nvidia-smi`, Transformers, Datasets, PEFT, TRL, and BitsAndBytes are unavailable. No verified model revision or trained adapter exists. Model inference latency and GPU memory are therefore unavailable; model was disabled in deterministic benchmark.
- Frontend tests: 6 passed; production TypeScript/Vite build passed in an isolated clean dependency directory; npm audit reported 0 vulnerabilities.
- The in-place `npm ci` attempt was blocked because the existing Vite process held `node_modules/@esbuild/win32-x64/esbuild.exe`; a subsequent in-place build could not find `tsc`. The clean isolated build passed, but the live workspace's `node_modules` should be reinstalled after its running Vite process is stopped.
- Live synthetic HTTP assessment on a temporary local port: returned 200, extracted medical evidence and policy clauses, and returned a parseable PDF.
- No live SLM worker or public deployment was available for verification.

Consult [KNOWN_LIMITATIONS.md](./KNOWN_LIMITATIONS.md) for boundaries and [DEPLOYMENT.md](./DEPLOYMENT.md) for the release checklist.
