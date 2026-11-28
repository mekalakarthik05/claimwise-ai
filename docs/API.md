# API

The FastAPI application exposes:

- `GET /health` — liveness response. It does not test external services.
- `GET /ready` — current configuration/readiness summary.
- `POST /api/v1/assess` — request-scoped document assessment.
- `/docs` and `/openapi.json` — generated FastAPI documentation.

## Assessment request

Send `multipart/form-data` with one or more files under each field:

- `medical_files`: medical records, lab reports, hospital bills, or supported images.
- `policy_files`: the actual insurance policy document(s) to assess against.

Supported media are PDF (`application/pdf`), JPEG (`image/jpeg`), and PNG (`image/png`). File extension and file signature must agree with the declared MIME type. Limits are 25 MB per file and 80 MB combined. Unsupported or malformed content receives an HTTP error; an unreadable/OCR-failed page is reported in `processing_summary` and is not represented as successfully interpreted.

Example:

```powershell
curl.exe -X POST http://localhost:8000/api/v1/assess `
  -F "medical_files=@synthetic-medical.pdf;type=application/pdf" `
  -F "policy_files=@synthetic-policy.pdf;type=application/pdf"
```

The JSON response includes document processing status, medical/lab evidence, bill metadata and line items, exact extracted policy wording, missing information, model status, and an `insurance_assessment` summary. That summary includes patient/policy fields and their page provenance, policy-period and diagnosis checks, expense classifications with source/policy references, and separate sum-insured, bill, admissible, conditional, excluded, co-payment, deductible, estimated-payable, patient-responsibility, and remaining-sum-insured values.

The assessment is deliberately conservative. A missing term is not assumed to be satisfied; if expense limits, room-rent terms, waiting periods, bill arithmetic, or identity checks are incomplete, payable and responsibility values remain pending. Prior utilization and remaining sum insured are shown/calculated only when the uploaded policy explicitly states prior utilization. A returned estimate is preliminary, not insurer approval. Decode `report_pdf_base64` in the browser to download the structured report; the frontend does this without writing a report to the backend filesystem.

`model_assistance` is null unless a configured inference call succeeds or the explicitly enabled test-only fixture is active. When present it is labeled `model_generated_unverified`. Deterministic findings remain separate. On model failure, `model_status` is `unavailable`, a generic `model_error` is returned, and extracted evidence is preserved.

No authentication or user identity is implemented. Do not treat CORS as authorization. The endpoint processes only the files supplied in the current request; it does not search for or load other policies, user records, or claims.
