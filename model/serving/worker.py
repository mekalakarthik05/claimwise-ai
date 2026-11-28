"""Private FastAPI worker for an explicitly exported ClaimWise-SLM adapter."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import threading
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from starlette.responses import JSONResponse

try:
    from model.scripts.dataset_utils import validate_task_output
except ImportError:
    from ..scripts.dataset_utils import validate_task_output

LOGGER = logging.getLogger("claimwise.worker")
MAX_BODY_BYTES = 100_000
MAX_INPUT_CHARS = 20_000
MAX_INPUT_TOKENS = 4096
DEFAULT_TIMEOUT_SECONDS = 30


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AnalyzeRequest(StrictModel):
    model_id: Annotated[StrictStr, Field(min_length=1, max_length=100)]
    model_version: Annotated[StrictStr, Field(min_length=1, max_length=100)]
    task: Literal["structured_assessment_explanation"]
    document_type: Annotated[StrictStr, Field(min_length=1, max_length=100)]
    text: Annotated[StrictStr, Field(min_length=1, max_length=MAX_INPUT_CHARS)]


class AnalyzeResponse(StrictModel):
    summary: Annotated[StrictStr, Field(min_length=1, max_length=4000)]
    document_type: Annotated[StrictStr, Field(min_length=1, max_length=100)]
    key_details: list[Annotated[StrictStr, Field(max_length=1000)]] = Field(default_factory=list, max_length=20)
    recommendations: list[Annotated[StrictStr, Field(max_length=1000)]] = Field(default_factory=list, max_length=20)
    structured_assessment: dict[str, Any]


class ModelUnavailable(RuntimeError):
    pass


class ModelManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: Any = None
        self._tokenizer: Any = None
        self._metadata: dict[str, Any] | None = None

    @property
    def adapter_dir(self) -> Path | None:
        configured = os.environ.get("CLAIMWISE_ADAPTER_DIR", "").strip()
        return Path(configured) if configured else None

    def metadata_if_available(self) -> dict[str, Any] | None:
        adapter_dir = self.adapter_dir
        if adapter_dir is None:
            return None
        metadata_path = adapter_dir.parent / "metadata.json"
        adapter_weights = (
            adapter_dir / "adapter_model.safetensors",
            adapter_dir / "adapter_model.bin",
        )
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            adapter_config = json.loads((adapter_dir / "adapter_config.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if (
            metadata.get("trained") is not True
            or metadata.get("model_id") != "Qwen/Qwen3-1.7B"
            or not metadata.get("base_revision")
            or not metadata.get("adapter_version")
            or metadata.get("license_status") != "user_asserted_verified"
            or not adapter_config
            or not any(path.is_file() for path in adapter_weights)
        ):
            return None
        return metadata

    def ready(self) -> bool:
        return self.metadata_if_available() is not None

    def load(self) -> tuple[Any, Any, dict[str, Any]]:
        with self._lock:
            if self._model is not None and self._tokenizer is not None and self._metadata is not None:
                return self._model, self._tokenizer, self._metadata
            metadata = self.metadata_if_available()
            adapter_dir = self.adapter_dir
            if metadata is None or adapter_dir is None:
                raise ModelUnavailable("No trained adapter is configured")
            try:
                from peft import PeftModel
                from transformers import AutoModelForCausalLM, AutoTokenizer

                base = AutoModelForCausalLM.from_pretrained(
                    metadata["model_id"], revision=metadata["base_revision"], device_map="auto"
                )
                model = PeftModel.from_pretrained(base, adapter_dir)
                tokenizer = AutoTokenizer.from_pretrained(adapter_dir)
                model.eval()
            except Exception as error:
                LOGGER.error("Model initialization failed (%s)", type(error).__name__)
                raise ModelUnavailable("Configured model could not be loaded") from None
            self._model, self._tokenizer, self._metadata = model, tokenizer, metadata
            return model, tokenizer, metadata

    def infer(self, request_data: AnalyzeRequest, timeout_seconds: int) -> AnalyzeResponse:
        model, tokenizer, metadata = self.load()
        if request_data.model_id != metadata.get("model_id") or request_data.model_version != metadata.get("adapter_version"):
            raise HTTPException(status_code=409, detail="Requested model identifier or version is unavailable")
        prompt = (
            "Return only one JSON object with exactly these fields: document_type, summary, "
            "eligibility_status, reasons, supporting_sources, uncertainties, abstained, "
            "deterministic_calculation_required. eligibility_status must be indicated, "
            "not_indicated, verification_required, or unknown. Each supporting_sources item "
            "must contain source_document and positive integer source_page. Set "
            "deterministic_calculation_required to true. Use only the evidence below, abstain "
            "when it is insufficient, and never calculate an insurer payment or approve/reject a claim.\n"
            f"Task: {request_data.task}\nDocument type: {request_data.document_type}\n"
            f"Evidence JSON:\n{request_data.text}\nJSON:"
        )
        inputs = tokenizer(prompt, return_tensors="pt").to(model.device)
        if inputs["input_ids"].shape[1] > MAX_INPUT_TOKENS:
            raise HTTPException(status_code=413, detail="Tokenized input exceeds the configured limit")
        try:
            import torch

            with torch.no_grad():
                generated = model.generate(
                    **inputs,
                    max_new_tokens=600,
                    do_sample=False,
                    pad_token_id=tokenizer.eos_token_id,
                    max_time=timeout_seconds,
                )
            text = tokenizer.decode(
                generated[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True
            )
            start, end = text.find("{"), text.rfind("}")
            if start < 0 or end < start:
                raise ValueError("No JSON object produced")
            payload = json.loads(text[start:end + 1])
            validate_task_output(request_data.task, payload)
            response = AnalyzeResponse.model_validate({
                "summary": payload["summary"],
                "document_type": payload["document_type"],
                "key_details": payload["reasons"],
                "recommendations": [],
                "structured_assessment": payload,
            })
        except (ValueError, KeyError) as error:
            LOGGER.warning("Inference output rejected (%s)", type(error).__name__)
            raise ModelUnavailable("Model did not produce a valid response") from None
        return response


manager = ModelManager()
app = FastAPI(title="ClaimWise-SLM private worker", docs_url=None, redoc_url=None)


@app.middleware("http")
async def enforce_body_limit(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            too_large = int(content_length) > MAX_BODY_BYTES
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Invalid content length"})
        if too_large:
            return JSONResponse(status_code=413, content={"detail": "Request body too large"})
    return await call_next(request)


async def require_bearer_auth(authorization: Annotated[str | None, Header()] = None) -> None:
    configured_token = os.environ.get("CLAIMWISE_WORKER_TOKEN", "")
    if not configured_token:
        raise HTTPException(status_code=503, detail="Worker authentication is not configured")
    scheme, separator, supplied_token = (authorization or "").partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not supplied_token
        or not hmac.compare_digest(supplied_token, configured_token)
    ):
        raise HTTPException(status_code=401, detail="Invalid bearer token", headers={"WWW-Authenticate": "Bearer"})


@app.get("/health")
async def health() -> dict[str, str]:
    metadata = manager.metadata_if_available()
    return {
        "status": "ok",
        "model_version": metadata.get("adapter_version", "unavailable") if metadata else "unavailable",
    }


@app.get("/ready")
async def readiness() -> dict[str, str]:
    metadata = manager.metadata_if_available()
    if metadata is None:
        raise HTTPException(status_code=503, detail="No trained adapter is available")
    return {"status": "ready", "model_version": metadata["adapter_version"]}


@app.post("/v1/analyze", response_model=AnalyzeResponse)
async def analyze(
    payload: AnalyzeRequest,
    _: None = Depends(require_bearer_auth),
) -> AnalyzeResponse:
    if len(payload.text) > MAX_INPUT_CHARS:
        raise HTTPException(status_code=413, detail="Input exceeds the configured limit")
    try:
        timeout = max(1, min(int(os.environ.get("CLAIMWISE_WORKER_TIMEOUT", DEFAULT_TIMEOUT_SECONDS)), 120))
    except ValueError:
        timeout = DEFAULT_TIMEOUT_SECONDS
    try:
        return await asyncio.wait_for(asyncio.to_thread(manager.infer, payload, timeout), timeout=timeout)
    except asyncio.TimeoutError:
        LOGGER.warning("Inference timed out")
        raise HTTPException(status_code=504, detail="Inference timed out") from None
    except ModelUnavailable as error:
        if "No trained adapter" in str(error):
            raise HTTPException(status_code=503, detail="No trained adapter is available") from None
        raise HTTPException(status_code=502, detail="Inference is unavailable") from None
