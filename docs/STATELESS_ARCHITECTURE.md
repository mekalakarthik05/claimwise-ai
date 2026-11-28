# ClaimWise AI architecture

This document records the locked product direction and distinguishes it from what the repository currently implements. A target decision is not evidence that the feature is built, validated, or deployed.

## Product definition

ClaimWise AI is a stateless medical-insurance document analysis application. A user supplies medical documents and the actual insurance policy for one assessment. The system extracts evidence, relates it to wording from that policy, verifies structured outputs, and returns a preliminary report for human review.

The core workflow is:

**Upload → Classify → Extract → Structure evidence → Retrieve policy clauses → Analyze → Verify → Assess → Report**

The application must never promise a settlement or make a final insurer decision.

## Locked architecture decisions

| Concern | Decision |
|---|---|
| Frontend | React, TypeScript, Vite, Tailwind; hosted independently, with Vercel as the intended frontend host. |
| API | Python and FastAPI, independently hosted. |
| Persistence | No application database, claim history, user accounts, or persistent document/report storage. |
| Processing | Request-scoped; process bytes and generated reports in memory where possible, clean up temporary resources on all exits. |
| PDF/OCR | PyMuPDF for PDF text and page data; Tesseract or PaddleOCR for text in supported scanned documents. OCR is not image diagnosis. |
| Reasoning | The intended assessment path uses ClaimWise-SLM, a fine-tuned open-weight model, when a real trained and validated artifact is available. No external hosted LLM API or local Ollama dependency is part of this direction. |
| Verification | Deterministic validation/rules check evidence, amounts, citations, policy conditions, missing information, and contradictions. They do not turn an uncertain assessment into a final decision. |
| Policy grounding | Use only the policy submitted for the current request. Preserve exact wording and source page for every cited clause. Semantic retrieval is a desired retrieval method, not a claim that the current implementation has validated it. |
| Medical images | No general X-ray, MRI, or CT diagnosis. A written radiology report can be processed as text; raw-image interpretation requires a separately validated, modality-specific model and is unavailable otherwise. |
| Report | Generate a preliminary PDF in memory and return it to the browser. |
| Deployment | Public frontend, independently deployed API, and a private model worker when available. Do not expose worker credentials or endpoints to the browser. |

## Request-scoped processing flow

1. The browser uploads medical and policy documents to `POST /api/v1/assess`.
2. FastAPI validates file type/signature and request limits.
3. PDF text is extracted with page references; OCR is attempted for scanned pages/images where configured. Failed extraction must be surfaced, not silently reported as interpreted.
4. Parsers classify documents and structure written medical findings, labs, hospital bills, and policy clauses with source filename/page provenance.
5. Evidence is associated only with clauses extracted from the policy files in the same request.
6. When a trained and configured private ClaimWise-SLM becomes available, it may produce structured reasoning grounded in those supplied clauses. The deterministic verification stage validates references and calculations, identifies gaps/conflicts, and flags uncertain cases for human review.
7. The service returns a preliminary assessment and an in-memory PDF. The frontend creates a temporary Blob URL to download the report.
8. Upload handles, temporary files, and browser object URLs are released on completion and failure.

The no-persistence guarantee applies to application behavior, not automatically to hosting providers. Multipart parsers, reverse proxies, OCR/model providers, crash diagnostics, and logs may buffer data or retain metadata. Their settings and retention policies must be reviewed independently. Medical document contents must not be logged.

## Current implementation versus target

- The backend currently provides a stateless FastAPI assessment request, heuristic extraction, deterministic evidence matching/rules, and in-memory PDF generation.
- Tesseract OCR is optional and its accuracy has not been validated. Medical and policy extraction are heuristic.
- The configured ClaimWise-SLM client is optional and disabled by default. In the current implementation, its validated response is presented separately as unverified assistance and does **not** drive or change deterministic findings. Therefore the application is not yet an SLM-powered reasoning system.
- Dataset preparation, QLoRA scripts, evaluation tooling, and a private-worker implementation exist under `model/`, but no model was downloaded or trained; no adapter or live worker is available. The base model revision and license still require independent verification.
- No modality-specific image diagnosis is implemented.
- No public deployment has been completed or verified. The API has no application authentication or rate limiting; CORS is not access control.

Consequently, the current verified product is a local stateless document-assessment prototype, not the finished SLM-powered or production-deployed target.

## Assessment and safety boundaries

The report is preliminary and must identify supporting documents/pages, exact policy wording, missing information, conflicting evidence, and uncertainty. Use human-review status when evidence is inadequate, clauses are ambiguous, sources conflict, OCR fails, or the model is unavailable/invalid. Never fabricate missing diagnoses, amounts, clauses, or model output. Do not automatically approve, reject, or promise settlement.

Potential report labels such as potentially covered, potentially excluded, partially covered, insufficient evidence, and human review required are assessment categories only; none represents an insurer's final decision.

## Performance and release criteria

Under two seconds for a warm, simple digital-PDF request is an unverified optimization target, not a current guarantee. Measure digital PDFs, OCR-heavy uploads, multi-document assessments, and model inference separately. Do not optimize by skipping provenance, validation, or safety checks.

Before public release, implement and test request timeouts, rate/abuse limits, page-count limits, malformed-PDF handling, strict CORS, HTTPS, private worker authentication, secure temporary-resource cleanup, and hosting retention controls. Test the complete workflow using synthetic documents and verify the actual deployed frontend/API URLs. Do not claim production readiness until these checks pass.
