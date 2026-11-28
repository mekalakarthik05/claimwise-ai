# Private inference worker contract

The implementation is `worker.py`; the backend currently calls one task, `structured_assessment_explanation`.

- `GET /health` is liveness and reports the adapter version or `unavailable`.
- `GET /ready` returns `503` unless a trained, versioned exported adapter with metadata and weights is configured.
- `POST /v1/analyze` requires bearer authentication, exact model/version identifiers, the supported task, document type, and bounded evidence text.
- The generated payload is validated against the `structured_assessment_explanation` contract in `datasets/schema.json`: status, summary, reasons, source document/page references, uncertainties, abstention flag, and `deterministic_calculation_required: true`.
- The worker rejects unknown fields, missing fields, invalid statuses, malformed provenance, and outputs that do not validate. It does not repair malformed output or invent a fallback.
- The backend treats the resulting explanation as unverified assistance. Deterministic assessment/allocation and PDF generation remain authoritative.
- Model and tokenizer are loaded once and reused. Payload text and model tokens are never written to logs.
- The worker is internal only. Protect it with private networking and an authenticated backend/proxy; do not make it public.
- No trained adapter is included. An absent/invalid adapter results in honest `503` availability responses.
