import asyncio
from abc import ABC, abstractmethod

import httpx
from pydantic import ValidationError

from .config import Settings, settings
from .schemas import AnalysisResponse


class ClaimWiseModelClient(ABC):
    @abstractmethod
    async def health(self) -> dict:
        raise NotImplementedError

    @abstractmethod
    async def analyze(self, text: str, document_type: str) -> AnalysisResponse:
        raise NotImplementedError


class PrivateClaimWiseModelClient(ClaimWiseModelClient):
    def __init__(self, config: Settings = settings) -> None:
        self.endpoint = config.claimwise_model_endpoint.rstrip("/")
        self.api_key = config.claimwise_model_api_key
        self.timeout = config.claimwise_model_timeout
        self.model_id = config.claimwise_model_id
        self.model_version = config.claimwise_model_version

    @property
    def headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        return headers

    async def health(self) -> dict:
        if not self.endpoint:
            raise RuntimeError("Private ClaimWise-SLM endpoint is not configured")
        async with httpx.AsyncClient(
            timeout=min(self.timeout, 10),
            headers=self.headers,
        ) as client:
            response = await client.get(f"{self.endpoint}/health")
            response.raise_for_status()
            return response.json()

    async def analyze(self, text: str, document_type: str) -> AnalysisResponse:
        if not self.endpoint:
            raise RuntimeError("Private ClaimWise-SLM endpoint is not configured")
        payload = {
            "model_id": self.model_id,
            "model_version": self.model_version,
            "task": "structured_assessment_explanation",
            "document_type": document_type,
            "text": text[:12000],
        }
        last_error: Exception | None = None
        async with httpx.AsyncClient(
            timeout=self.timeout,
            headers=self.headers,
        ) as client:
            for attempt in range(3):
                try:
                    response = await client.post(f"{self.endpoint}/v1/analyze", json=payload)
                    if response.status_code == 429:
                        if attempt < 2:
                            await asyncio.sleep(1 + attempt)
                        continue
                    response.raise_for_status()
                    analysis = AnalysisResponse.model_validate(response.json())
                    if analysis.structured_assessment is None:
                        raise ValueError("SLM response omitted structured assessment output")
                    return analysis
                except (httpx.HTTPError, ValidationError, ValueError, KeyError) as exc:
                    last_error = exc
                    if attempt < 2:
                        await asyncio.sleep(0.5 * (attempt + 1))
        raise RuntimeError("Private ClaimWise-SLM inference is unavailable") from last_error


class TestFixtureClaimWiseModelClient(ClaimWiseModelClient):
    def __init__(self, config: Settings) -> None:
        self.config = config

    async def health(self) -> dict:
        return {"status": "test_fixture", "model_version": "fixture"}

    async def analyze(self, text: str, document_type: str) -> AnalysisResponse:
        if not self.config.claimwise_model_test_mode or self.config.app_env.lower() != "test":
            raise RuntimeError("Test fixtures are not enabled")
        return AnalysisResponse(
            summary="Deterministic test fixture: no clinical or coverage conclusion should be inferred.",
            document_type=document_type,
            key_details=["Synthetic test evidence only"],
            recommendations=["Request a human review"],
        )


def get_model_client(config: Settings = settings) -> ClaimWiseModelClient:
    if config.claimwise_model_test_mode:
        if config.app_env.lower() != "test":
            raise RuntimeError("ClaimWise-SLM test fixtures require APP_ENV=test")
        return TestFixtureClaimWiseModelClient(config)
    return PrivateClaimWiseModelClient(config)
