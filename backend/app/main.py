import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from .ai import get_model_client
from .config import settings
from .stateless_schemas import StatelessAssessmentResponse
from .stateless_service import process_assessment


app = FastAPI(title="ClaimWise AI", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {
        "status": "healthy",
        "storage": "stateless",
        "database": "not_used",
        "authentication": "not_required",
    }


@app.get("/ready")
async def ready() -> dict:
    if settings.claimwise_model_test_mode and settings.app_env.lower() == "test":
        model_status = "test_adapter_only"
    elif settings.claimwise_model_enabled:
        try:
            await get_model_client().health()
        except (httpx.HTTPError, RuntimeError, ValueError):
            return {
                "status": "degraded",
                "database": "not_used",
                "storage": "stateless",
                "model": "unavailable",
            }
        model_status = "available"
    else:
        model_status = "disabled"

    return {
        "status": "ready",
        "database": "not_used",
        "storage": "stateless",
        "model": model_status,
    }


@app.post("/api/v1/assess", response_model=StatelessAssessmentResponse)
async def assess(
    medical_files: list[UploadFile] | None = File(default=None),
    policy_files: list[UploadFile] | None = File(default=None),
) -> StatelessAssessmentResponse:
    medical = medical_files or []
    policy = policy_files or []
    if not medical and not policy:
        raise HTTPException(status_code=422, detail="Upload at least one medical and one policy document")
    try:
        return await process_assessment(medical, policy)
    finally:
        for upload in (*medical, *policy):
            await upload.close()
