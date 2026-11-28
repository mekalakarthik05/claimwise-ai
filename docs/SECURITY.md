# Security status and operational requirements

This is a stateless prototype, not a production security certification.

## Implemented controls

- Validates supported MIME types, file extensions, signatures, per-file size, and combined request size.
- Reports malformed PDF/image content and OCR failures rather than marking it as successfully extracted.
- Does not intentionally log uploaded document contents.
- Uses backend-only model credentials and validates model responses with Pydantic.
- Keeps raw medical imaging as evidence; no X-ray/MRI/CT diagnosis is claimed.
- Closes upload handles after processing, including when processing raises.

## Important gaps

- The API has no authentication or user-level isolation.
- No application-level rate limiting, request concurrency limit, or durable background worker exists.
- CORS is not an access-control mechanism.
- Multipart parsers, reverse proxies, hosting logs, memory dumps, OCR/model providers, and hosting platforms may buffer or retain content outside application control.
- Model output is unverified and is never a claim approval/rejection or settlement promise.
- No penetration test, external security review, real provider retention audit, or regulatory compliance assessment has been completed.

Before any public use with real health information, deploy behind appropriate access and abuse controls, use HTTPS, restrict CORS to the real frontend, restrict the model worker to backend-only access, inspect logs and request-body settings, review provider retention, and obtain privacy/legal/security approval. Never commit actual `.env` values.
