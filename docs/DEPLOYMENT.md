# Deployment

The repository includes Vercel SPA routing, a Railway backend configuration (`backend/railway.json` + `backend/Dockerfile`), a Render blueprint (`render.yaml`), and Docker development configurations (`docker-compose.yml`). These are templates only: no public services, DNS, production secrets, or end-to-end public deployment have been provisioned or verified.

Confirmed target stack:

| Layer | Provider |
|---|---|
| Frontend | Vercel (project root `frontend`) |
| Backend | Railway (service root directory `backend`) |
| Database | Railway MySQL 8 — provisioned but **not used** by the current stateless application |
| Object storage | Not integrated; documents are processed in-request and never persisted |

## Deployment prerequisites

The API is stateless with respect to application persistence, but unauthenticated. Before exposing it to public traffic, configure hosting-edge request limits/access controls, protect sensitive traffic appropriately, review provider retention/logging, and complete legal/privacy/security review. CORS only controls browser origins; it does not prevent non-browser clients from calling the API.

## Railway backend

1. Create a Railway service from this repository and set the service **root directory** to `backend`.
2. Railway picks up `backend/railway.json`: Dockerfile build, start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check path `/health`.
3. The Docker image installs Tesseract so scanned documents can be OCR'd; if OCR is unavailable at runtime, pages are marked for review instead of silently accepted.
4. Set `APP_ENV=production` and set `CORS_ALLOWED_ORIGINS` to the exact HTTPS Vercel origin (comma-separated for multiple origins).
5. Keep `CLAIMWISE_MODEL_ENABLED=false` until a private, trained, validated ClaimWise-SLM worker exists. Never claim the SLM is deployed when it is not.
6. Supply model endpoint credentials only as Railway service secrets if/when inference is enabled. Never expose them to Vercel or the browser.
7. Verify `GET /health` (liveness) and `GET /ready` (readiness, reports model status) over HTTPS after the first deploy.

Start command (derived from `backend/app/main.py`):

```sh
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Do not hardcode localhost URLs anywhere in the deployed services.

### Railway environment variables (names only)

| Variable | Purpose |
|---|---|
| `APP_ENV` | `production` in Railway; guards test-only adapters |
| `CORS_ALLOWED_ORIGINS` | Exact HTTPS frontend origin(s) |
| `CLAIMWISE_MODEL_ENABLED` | `false` until a real worker exists |
| `CLAIMWISE_MODEL_TEST_MODE` | Must be `false`/absent in production |
| `CLAIMWISE_MODEL_ENDPOINT` | Private SLM worker URL (optional) |
| `CLAIMWISE_MODEL_API_KEY` | Backend-only secret (optional) |
| `CLAIMWISE_MODEL_ID` | Model identifier |
| `CLAIMWISE_MODEL_VERSION` | Model revision |
| `CLAIMWISE_MODEL_TIMEOUT` | Inference timeout seconds |
| `TESSERACT_CMD` | Absolute Tesseract path if not on `PATH` |

`PORT` is provided by Railway and is read at process start.

## Vercel frontend

1. Import the repository into Vercel and set the project root directory to `frontend`.
2. Use the Vite framework preset and `npm run build`; output is `dist`.
3. Configure `VITE_API_BASE_URL` as the HTTPS origin of the deployed Railway backend. Vite embeds this value into browser assets; never put secrets in `VITE_*` variables — they are public by design.
4. `frontend/vercel.json` rewrites SPA paths to `index.html`.
5. After deployment, open the public frontend URL and verify the browser network request targets the configured HTTPS API.

### Vercel environment variables (names only)

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | HTTPS origin of the Railway backend (public, non-secret) |

## Database (MySQL 8)

The current application has **no database layer**: no SQLAlchemy models, no Alembic migrations, no `DATABASE_URL` setting, and no code that reads or writes persistent records. Assessment requests are processed in memory and discarded when the response is returned. A legacy local `claimwise.db` file existed and has been removed; nothing referenced it.

Consequences:

- No migration commands are required for the first deployment. Do not run `create_all`, and do not pre-create schema.
- A Railway MySQL 8 instance may be provisioned for future use (claim history, accounts), but `DATABASE_URL` must not be added to the application until a persistence layer is deliberately designed, reviewed, and covered by tests.
- Never point the running application at a database it does not schema-manage. Never store uploaded documents or PDF reports in the database or in container filesystem storage.

## Files and background processing

There is no object-storage integration, migration, or background-job service in the stateless architecture. Documents and PDF reports are processed during the HTTP request; a process restart interrupts an in-flight request. Uploaded file parsing may use framework/OS-managed temporary buffers, and model/OCR/hosting providers may have separate retention behavior.

If claim documents ever need to persist, add a private object-storage integration (S3-compatible bucket with private ACLs, per-object ownership, signed short-lived access, and explicit retention/deletion rules). Do not use an ephemeral container filesystem for permanent claim document storage.

## Release checklist

- [ ] Confirm the backend is protected against abuse and has request limits.
- [ ] Verify `GET /health` and `GET /ready` on the deployed HTTPS backend.
- [ ] Set the exact production frontend origin in `CORS_ALLOWED_ORIGINS`.
- [ ] Set `VITE_API_BASE_URL` to the deployed HTTPS backend before the Vercel build.
- [ ] Upload synthetic medical, bill, and policy PDFs; verify page citations, extracted wording, findings, and PDF download.
- [ ] Test malformed files, oversized requests, OCR errors, unavailable model, and browser/backend outage states.
- [ ] Inspect browser assets and client-side requests for secrets; confirm only backend holds model credentials.
- [ ] Review hosting logs, proxy buffering, Tesseract/model worker behavior, and retention/deletion policies.
- [ ] Do not claim production readiness until these checks and the required privacy/security reviews pass.

There is no deployment proof or public URL in this repository. Do not describe the application as deployed until an actual public end-to-end test has succeeded.
