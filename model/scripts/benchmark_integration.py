"""Benchmark the deterministic held-out sample-pack API path without model inference."""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import statistics
import time
import tracemalloc
from decimal import Decimal
from pathlib import Path
from typing import Callable


MEDICAL_FILES = (
    "01_Dengue_Medical_Record.pdf",
    "03_Dengue_Hospital_Bill.pdf",
    "04_Laboratory_Reports.pdf",
    "05_Pharmacy_Invoice.pdf",
    "06_Insurance_Claim_Form.pdf",
)
POLICY_FILE = "02_SecureCare_Insurance_Policy.pdf"
STAGES = (
    "document_extraction_ms",
    "ocr_ms",
    "policy_retrieval_ms",
    "evidence_matching_ms",
    "allocation_ms",
    "model_inference_ms",
    "pdf_generation_ms",
    "total_ms",
)


def percentile(values: list[float], percentile_value: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * percentile_value + 0.999999)))
    return round(ordered[index], 3)


def time_sync(target: dict[str, float], key: str, function: Callable):
    def wrapped(*args, **kwargs):
        started = time.perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            target[key] = target.get(key, 0.0) + (time.perf_counter() - started) * 1000
    return wrapped


async def main_async(sample_pack: Path, iterations: int) -> dict:
    from fastapi.testclient import TestClient

    from backend.app import stateless_service as service
    from backend.app.config import settings
    from backend.app.main import app
    from backend.app.medical import extraction

    settings.claimwise_model_enabled = False
    settings.claimwise_model_test_mode = False
    originals = {
        "extract_document_pages": service.extract_document_pages,
        "ocr_image": extraction._ocr_image,
        "extract_policy_clauses": service.extract_policy_clauses,
        "extract_structured_policy": service.extract_structured_policy,
        "clause_matches": service._clause_matches,
        "allocation": service.build_insurance_assessment,
        "model_assistance": service._model_assistance,
        "pdf": service._build_pdf,
    }
    per_run: list[dict[str, float]] = []
    current: dict[str, float] = {}

    service.extract_document_pages = time_sync(current, "document_extraction_ms", originals["extract_document_pages"])
    extraction._ocr_image = time_sync(current, "ocr_ms", originals["ocr_image"])
    service.extract_policy_clauses = time_sync(current, "policy_retrieval_ms", originals["extract_policy_clauses"])
    service.extract_structured_policy = time_sync(current, "policy_retrieval_ms", originals["extract_structured_policy"])
    service._clause_matches = time_sync(current, "evidence_matching_ms", originals["clause_matches"])
    service.build_insurance_assessment = time_sync(current, "allocation_ms", originals["allocation"])

    async def timed_model_assistance(*args, **kwargs):
        started = time.perf_counter()
        try:
            return await originals["model_assistance"](*args, **kwargs)
        finally:
            current["model_inference_ms"] = current.get("model_inference_ms", 0.0) + (
                time.perf_counter() - started
            ) * 1000

    service._model_assistance = timed_model_assistance
    service._build_pdf = time_sync(current, "pdf_generation_ms", originals["pdf"])
    files_by_name = {
        name: (sample_pack / name).read_bytes()
        for name in (*MEDICAL_FILES, POLICY_FILE)
    }
    tracemalloc.start()
    try:
        with TestClient(app) as client:
            for _ in range(iterations):
                current.clear()
                current.update({stage: 0.0 for stage in STAGES})
                files = [
                    ("medical_files", (name, files_by_name[name], "application/pdf"))
                    for name in MEDICAL_FILES
                ]
                files.append((
                    "policy_files",
                    (POLICY_FILE, files_by_name[POLICY_FILE], "application/pdf"),
                ))
                started = time.perf_counter()
                response = client.post("/api/v1/assess", files=files)
                current["total_ms"] = (time.perf_counter() - started) * 1000
                if response.status_code != 200:
                    raise RuntimeError(f"Sample-pack assessment failed: HTTP {response.status_code}")
                result = response.json()
                assessment = result.get("insurance_assessment") or {}
                expected = {
                    "total_hospital_bill": "85000",
                    "admissible_expenses": "81500",
                    "copayment_deduction": "8150",
                    "estimated_insurer_payable": "73350",
                    "patient_responsibility": "11650",
                    "remaining_sum_insured": "426650",
                }
                for field, expected_value in expected.items():
                    actual_value = assessment.get(field)
                    if actual_value is None or Decimal(str(actual_value)) != Decimal(expected_value):
                        raise RuntimeError(
                            f"Sample-pack regression failed for {field}: "
                            f"expected {expected_value}, received {assessment.get(field)}"
                        )
                if result.get("model_status") != "disabled":
                    raise RuntimeError("Benchmark must run with model inference disabled")
                if not base64.b64decode(result["report_pdf_base64"]):
                    raise RuntimeError("Sample-pack assessment returned an empty PDF")
                per_run.append(current.copy())
    finally:
        (
            service.extract_document_pages,
            extraction._ocr_image,
            service.extract_policy_clauses,
            service.extract_structured_policy,
            service._clause_matches,
            service.build_insurance_assessment,
            service._model_assistance,
            service._build_pdf,
        ) = (
            originals["extract_document_pages"],
            originals["ocr_image"],
            originals["extract_policy_clauses"],
            originals["extract_structured_policy"],
            originals["clause_matches"],
            originals["allocation"],
            originals["model_assistance"],
            originals["pdf"],
        )
    _, peak_memory = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    report = {
        "mode": "deterministic_baseline_model_disabled",
        "sample_pack": sample_pack.name,
        "iterations": iterations,
        "model_inference_executed": False,
        "regression": expected,
        "stages_ms": {
            stage: {
                "p50": percentile([row[stage] for row in per_run], 0.50),
                "p95": percentile([row[stage] for row in per_run], 0.95),
                "mean": round(statistics.fmean(row[stage] for row in per_run), 3),
            }
            for stage in STAGES
        },
        "non_ocr_document_extraction_ms": {
            "p50": percentile([
                max(0.0, row["document_extraction_ms"] - row["ocr_ms"])
                for row in per_run
            ], 0.50),
            "p95": percentile([
                max(0.0, row["document_extraction_ms"] - row["ocr_ms"])
                for row in per_run
            ], 0.95),
        },
        "peak_python_traced_memory_bytes": peak_memory,
        "memory_note": "Python tracemalloc peak only; excludes native libraries and GPU memory.",
        "model_comparison": {
            "base_qwen": "not run: optional model dependencies/GPU and verified base revision not available",
            "fine_tuned_adapter": "not run: no trained adapter exists",
            "integrated_pipeline": "model inference disabled; deterministic baseline was measured",
        },
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample-pack", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be positive")
    if not args.sample_pack.is_dir():
        parser.error(f"Sample-pack directory does not exist: {args.sample_pack}")
    required = (*MEDICAL_FILES, POLICY_FILE)
    missing = [name for name in required if not (args.sample_pack / name).is_file()]
    if missing:
        parser.error(f"Sample pack is missing required PDFs: {missing}")
    report = asyncio.run(main_async(args.sample_pack, args.iterations))
    serialized = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
