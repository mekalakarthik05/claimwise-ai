# Privacy and data handling

ClaimWise AI has no application database or persistent file store. The backend reads multipart uploads for the duration of a request, extracts structured evidence in memory, generates the PDF in `BytesIO`, returns it to the caller, and closes upload handles in a `finally` block. The browser holds the download in a temporary Blob and releases its object URL.

This describes application code only, not a guarantee of zero retention across the entire hosting path. Starlette's multipart parser may buffer/spool uploads; the OS, reverse proxy, host, crash reporting, process dumps, OCR stack, and a configured private model worker may retain or process data independently. Verify their behavior, logs, backups, request-body policies, and lifecycle settings before using real health information.

When enabled, ClaimWise-SLM receives extracted medical/bill evidence and exact policy clauses through the configured private endpoint. The worker must be access-restricted, avoid logging request bodies, validate its own retention controls, and return no invented result on inference failure. The browser never receives its API key.

The API has no login, user isolation, or authentication. Anyone who can reach an unprotected deployment may submit documents. CORS is not authentication. Use host-level access restrictions and abuse controls before public use; do not rely on the current application for regulated data access control.

Synthetic test fixtures contain no real identifiable patient information. This repository does not establish HIPAA/GDPR or other legal compliance, clinical validity, consent, or jurisdictional suitability. Obtain legal/privacy/security review and define consent, incident response, access, and retention procedures before operational use.
