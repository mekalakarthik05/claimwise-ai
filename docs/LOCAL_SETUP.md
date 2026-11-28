# Local setup (Windows PowerShell)

Install Python 3.10+, Node.js 20+, and Tesseract OCR if scanned documents need to be read. Tesseract can also be configured with `TESSERACT_CMD`.

## Backend

```powershell
Set-Location 'C:\path\to\claimwise-ai\backend'
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The `.env.example` defaults disable model inference and allow the local Vite origin. No database or storage service is needed.

## Frontend

In another terminal:

```powershell
Set-Location 'C:\path\to\claimwise-ai\frontend'
npm ci
if (!(Test-Path .env)) { Copy-Item .env.example .env }
npm run dev
```

Open the URL Vite prints (normally `http://localhost:5173`). The frontend API base URL is `VITE_API_BASE_URL=http://localhost:8000`.

## Synthetic request

After creating synthetic PDF files, send them to `POST http://localhost:8000/api/v1/assess` as `medical_files` and `policy_files`. See [API.md](./API.md) for a request example and response details. Never test with identifiable patient documents unless the environment has been reviewed and authorized.
