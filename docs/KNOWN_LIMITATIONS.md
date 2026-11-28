# Known limitations

- ClaimWise-SLM has not been trained, evaluated, or deployed. A private endpoint is only a contract; no real inference integration has been verified.
- The explicitly configured test fixture is synthetic and clearly labeled; it is not production AI.
- Medical/policy extraction and evidence matching are heuristic and may omit or misinterpret clauses, context, tables, or conflicting evidence. Human review of original sources is required.
- OCR depends on Tesseract being installed and has no measured accuracy guarantee.
- The rules engine requires complete, correctly extracted dates and policy terms; missing inputs result in insufficient-information findings.
- Raw X-ray, MRI, and CT diagnostic inference is unsupported.
- The request is synchronous and in-process. Restart, timeout, or cancellation can interrupt it; there is no durable job/retry queue.
- Application code does not persist documents, but multipart, OS, proxy, host, OCR, and model-worker behavior may involve buffering or retention beyond application control.
- There is no login, API authentication, user isolation, or application rate limiting. Public exposure requires host-level controls; CORS alone is not protection.
- No public deployment, real hosted OCR, private model worker, clinical validation, policy/legal validation, or regulatory compliance review has been verified.
- The software is not a substitute for clinical judgment, legal advice, or an insurer's claim decision.
