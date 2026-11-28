import asyncio
import base64
from contextlib import ExitStack
import io
import os
from decimal import Decimal
from pathlib import Path

import fitz
import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient
from PIL import Image
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.main import app
from app.config import settings
from app.engine.allocation import build_insurance_assessment
from app.engine.rules import calculate_policy_conditions
from app.medical.extraction import extract_documented_medical_findings, extract_lab_results
from app.insurance.clauses import extract_policy_clauses
from app.medical.bills import extract_hospital_bill
from app.stateless_schemas import (
    BillEvidenceResponse,
    BillLineItemResponse,
    ModelAssistanceResponse,
    PolicyClauseResponse,
    SourceReference,
    StatelessAssessmentResponse,
)
from app.stateless_service import _build_pdf


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def make_pdf(lines: list[str]) -> bytes:
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    y = 750
    for line in lines:
        pdf.drawString(72, y, line)
        y -= 20
        if y < 72:
            pdf.showPage()
            y = 750
    pdf.save()
    return output.getvalue()


def make_scanned_pdf() -> bytes:
    image_buffer = io.BytesIO()
    Image.new("RGB", (240, 120), "white").save(image_buffer, format="PNG")
    document = fitz.open()
    page = document.new_page()
    page.insert_image(fitz.Rect(20, 20, 220, 100), stream=image_buffer.getvalue())
    return document.tobytes()


def test_health_and_ready_without_database():
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/health").json()["database"] == "not_used"
        assert client.get("/ready").status_code == 200
        assert client.get("/ready").json()["storage"] == "stateless"


def test_ready_reports_unavailable_enabled_model(client, monkeypatch):
    monkeypatch.setattr(settings, "claimwise_model_enabled", True)
    monkeypatch.setattr(settings, "claimwise_model_test_mode", False)
    monkeypatch.setattr(settings, "claimwise_model_endpoint", "http://127.0.0.1:1")
    monkeypatch.setattr(settings, "claimwise_model_timeout", 0.1)
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["model"] == "unavailable"


def test_complete_stateless_assessment_and_pdf(client, monkeypatch):
    monkeypatch.setattr(settings, "claimwise_model_enabled", False)
    medical = make_pdf([
        "SYNTHETIC MEDICAL REPORT",
        "Diagnosis: Community-acquired pneumonia",
        "Procedure: Chest physiotherapy",
        "Hemoglobin 12.4 g/dL (12-16)",
        "Hospital: Synthetic City Hospital",
    ])
    policy = make_pdf([
        "SYNTHETIC INSURANCE POLICY",
        "Policy Period: 01/01/2025 to 31/12/2025",
        "2. Waiting Period",
        "Pre-existing diseases have a 24 month waiting period.",
        "4. Exclusions",
        "Cosmetic procedures are excluded.",
    ])
    bill = make_pdf([
        "Synthetic City Hospital",
        "Bill No: SYN-100",
        "Bill Date: 01/03/2025",
        "Room charges 2 3000 6000",
        "Lab test 1 800",
        "Grand Total: 6800",
    ])

    response = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("medical.pdf", medical, "application/pdf")),
            ("medical_files", ("bill.pdf", bill, "application/pdf")),
            ("policy_files", ("policy.pdf", policy, "application/pdf")),
        ],
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["model_status"] == "disabled"
    assert result["medical_evidence"]
    assert result["laboratory_results"]
    assert result["hospital_bills"]
    assert result["policy_clauses"]
    assert result["findings"]
    report = base64.b64decode(result["report_pdf_base64"])
    with fitz.open(stream=report, filetype="pdf") as pdf:
        assert "PRELIMINARY" in pdf[0].get_text()


def test_multiple_policy_documents_and_missing_policy(client):
    policy = make_pdf([
        "Policy Period: 01/01/2025 to 31/12/2025",
        "Room rent is capped at 5000 per day.",
        "Co-payment is 10 percent.",
        "No deductible.",
    ])
    response = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("medical.pdf", make_pdf(["Diagnosis: Asthma"]), "application/pdf")),
            ("policy_files", ("policy-a.pdf", policy, "application/pdf")),
            ("policy_files", ("policy-b.pdf", policy, "application/pdf")),
        ],
    )
    assert response.status_code == 200
    assert response.json()["policy_clauses"]
    missing = client.post(
        "/api/v1/assess",
        files=[("medical_files", ("medical.pdf", make_pdf(["Diagnosis: Asthma"]), "application/pdf"))],
    )
    assert missing.status_code == 200
    assert "At least one actual insurance policy document" in missing.json()["missing_information"]


def test_malformed_and_unsupported_file_types(client):
    malformed = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("fake.pdf", b"not a pdf", "application/pdf")),
            ("policy_files", ("policy.pdf", make_pdf(["Coverage applies"]), "application/pdf")),
        ],
    )
    unsupported = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("note.txt", b"Diagnosis: Asthma", "text/plain")),
            ("policy_files", ("policy.pdf", make_pdf(["Coverage applies"]), "application/pdf")),
        ],
    )
    wrong_extension = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("not-a-pdf.txt", make_pdf(["Diagnosis: Asthma"]), "application/pdf")),
            ("policy_files", ("policy.pdf", make_pdf(["Coverage applies"]), "application/pdf")),
        ],
    )
    assert malformed.status_code == 415
    assert unsupported.status_code == 415
    assert wrong_extension.status_code == 415


def test_oversized_document(client):
    response = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("large.pdf", b"%PDF-" + b"x" * (25 * 1024 * 1024), "application/pdf")),
            ("policy_files", ("policy.pdf", make_pdf(["Coverage applies"]), "application/pdf")),
        ],
    )
    assert response.status_code == 413


def test_scanned_pdf_and_failed_ocr(monkeypatch, client):
    monkeypatch.setattr(
        "app.medical.extraction._ocr_image",
        lambda _image: ("Diagnosis: Asthma", [{"text": "Asthma"}], 0.91),
    )
    response = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("scanned.pdf", make_scanned_pdf(), "application/pdf")),
            ("policy_files", ("policy.pdf", make_pdf(["Policy Period: 01/01/2025 to 31/12/2025"]), "application/pdf")),
        ],
    )
    assert response.status_code == 200
    assert response.json()["processing_summary"]

    monkeypatch.setattr(
        "app.medical.extraction._ocr_image",
        lambda _image: (_ for _ in ()).throw(Exception("OCR unavailable")),
    )
    failed = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("scanned.pdf", make_scanned_pdf(), "application/pdf")),
            ("policy_files", ("policy.pdf", make_pdf(["Coverage applies"]), "application/pdf")),
        ],
    )
    assert failed.status_code == 200
    assert any(item["status"] in {"needs_review", "failed"} for item in failed.json()["processing_summary"])


def test_tesseract_executable_uses_backend_settings(monkeypatch):
    import pytesseract

    monkeypatch.setattr(settings, "tesseract_cmd", r"C:\synthetic\tesseract.exe")
    monkeypatch.setattr(pytesseract.pytesseract, "tesseract_cmd", "initial")
    monkeypatch.setattr(
        pytesseract,
        "image_to_data",
        lambda _image, output_type: {
            "text": ["synthetic"],
            "conf": ["90"],
            "left": [1],
            "top": [2],
            "width": [3],
            "height": [4],
        },
    )
    from app.medical.extraction import _ocr_image

    text, _, confidence = _ocr_image(Image.new("RGB", (10, 10), "white"))
    assert text == "synthetic"
    assert confidence == 0.9
    assert pytesseract.pytesseract.tesseract_cmd == r"C:\synthetic\tesseract.exe"


def test_pdf_report_escapes_untrusted_model_text():
    response = StatelessAssessmentResponse(
        processing_summary=[],
        medical_evidence=[],
        laboratory_results=[],
        hospital_bills=[],
        policy_clauses=[],
        findings=[],
        missing_information=[],
        model_status="inference_completed",
        model_assistance=ModelAssistanceResponse(
            summary="<b>synthetic</b> & safe",
        ),
        preliminary_assessment="Synthetic assessment",
        report_filename="synthetic.pdf",
        report_pdf_base64="",
    )
    report = _build_pdf(response)
    with fitz.open(stream=report, filetype="pdf") as document:
        assert "synthetic" in document[0].get_text()


def test_diagnosis_lab_bill_and_policy_extraction_are_page_referenced():
    pages = [{
        "page_number": 2,
        "text": (
            "Diagnosis: Pneumonia\n"
            "Procedure: Nebulization\n"
            "Hemoglobin 12.4 g/dL (12-16)\n"
            "City Hospital\n"
            "Room charges 2 3000 6000\n"
            "Lab test 1 800\n"
            "Grand Total: 6800"
        ),
    }]
    findings = extract_documented_medical_findings(pages)
    labs = extract_lab_results(pages)
    bill = extract_hospital_bill(pages)
    policy = extract_policy_clauses([{
        "page_number": 3,
        "text": "4. Exclusions\nCosmetic procedures are excluded.",
    }])
    assert {item["category"] for item in findings}
    assert labs and labs[0]["page_number"] == 2
    assert bill.line_items
    assert all(item.page_number == 2 for item in bill.line_items)
    assert any(clause["page_number"] == 3 for clause in policy)


def test_bill_parser_ignores_identifiers_and_invoice_metadata():
    bill = extract_hospital_bill([{
        "page_number": 1,
        "text": (
            "Synthetic City Hospital\n"
            "Invoice No: INV-SYN-100\n"
            "GSTIN: 27ABCDE1234F1Z5\n"
            "Plot No: 17 450000\n"
            "Patient ID: SYN-PAT-1001\n"
            "Room Charges 1 20000 20000\n"
            "Lab Test 1 5000\n"
            "CGST 9%: 2250\n"
            "SGST 9%: 2250\n"
            "Grand Total: 29500"
        ),
    }])
    assert bill.bill_number == "INV-SYN-100"
    assert [item.description for item in bill.line_items] == ["Room Charges", "Lab Test"]
    assert [item.amount for item in bill.line_items] == [Decimal("20000"), Decimal("5000")]
    assert bill.tax_amount == Decimal("4500")
    assert bill.tax_page_numbers == [1]
    assert bill.total_amount == Decimal("29500")
    assert bill.arithmetic_consistent is True


def test_structured_dengue_assessment_extracts_policy_and_withholds_estimate(client):
    medical = make_pdf([
        "SYNTHETIC MEDICAL REPORT",
        "Patient Name: Aarav Sharma",
        "Patient ID: SYN-PAT-1001",
        "Diagnosis: Dengue",
    ])
    bill = make_pdf([
        "Synthetic City Hospital",
        "Patient Name: Aarav Sharma",
        "Invoice No: INV-SYN-85000",
        "GSTIN: 27ABCDE1234F1Z5",
        "Plot No: 17 450000",
        "Admission Date: 01 Mar 2025",
        "Discharge Date: 04 Mar 2025",
        "Room Charges 1 20000 20000",
        "Nursing Charges 1 5000 5000",
        "Consultation Charges 1 10000 10000",
        "Medicine Charges 1 50000 50000",
        "Grand Total: 85000",
    ])
    policy = make_pdf([
        "SYNTHETIC INSURANCE POLICY",
        "Insurer: SecureCare Health Insurance",
        "Policy Number: SYN-POL-2025-001",
        "Policy Type: Individual Health Insurance",
        "Insured Name: Aarav Sharma",
        "Insured ID: SYN-PAT-1001",
        "Policy Period: 01 Jan 2025 to 31 Dec 2026",
        "Sum Insured: INR 5,00,000",
        "Initial waiting period: 30 days",
        "Co-payment: 10%",
        "Deductible: Nil",
        "Dengue is covered under inpatient hospitalization benefits.",
    ])

    response = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("medical.pdf", medical, "application/pdf")),
            ("medical_files", ("bill.pdf", bill, "application/pdf")),
            ("policy_files", ("policy.pdf", policy, "application/pdf")),
        ],
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assessment = result["insurance_assessment"]
    assert assessment["patient"]["name"] == "Aarav Sharma"
    assert assessment["patient"]["identifier"] == "SYN-PAT-1001"
    assert assessment["policy"]["insurer"] == "SecureCare Health Insurance"
    assert assessment["policy"]["policy_number"] == "SYN-POL-2025-001"
    assert assessment["policy"]["policy_type"] == "Individual Health Insurance"
    assert assessment["policy"]["policy_start"] == "2025-01-01"
    assert assessment["policy"]["policy_end"] == "2026-12-31"
    assert assessment["policy"]["sources"]["policy_start"]["filename"] == "policy.pdf"
    assert assessment["policy"]["sources"]["policy_start"]["page_number"] == 1
    assert assessment["patient"]["sources"]["name"]["filename"] == "medical.pdf"
    assert assessment["patient"]["sources"]["name"]["page_number"] == 1
    bill_sources = result["hospital_bills"][0]["sources"]
    assert bill_sources["admission_date"]["filename"] == "bill.pdf"
    assert bill_sources["admission_date"]["page_number"] == 1
    assert Decimal(assessment["policy"]["sum_insured"]) == Decimal("500000")
    assert Decimal(assessment["policy"]["copayment_percent"]) == Decimal("10")
    assert Decimal(assessment["policy"]["deductible"]) == Decimal("0")
    assert assessment["diagnosis"] == "Dengue"
    assert assessment["diagnosis_coverage_status"] == "covered_indicated"
    assert assessment["policy_active_status"] == "active"
    assert {
        check["check"]: check["result"]
        for check in assessment["coverage_checks"]
    }["Applicable waiting period"] == "Satisfied"
    assert Decimal(assessment["total_hospital_bill"]) == Decimal("85000")
    assert assessment["settlement_status"] == "Pending verification"
    assert assessment["estimated_insurer_payable"] is None
    assert assessment["patient_responsibility"] is None
    assert assessment["remaining_sum_insured"] is None
    assert len(assessment["expenses"]) == 4
    assert all("GSTIN" not in item["description"] for item in assessment["expenses"])
    assert all("Plot No" not in item["description"] for item in assessment["expenses"])
    assert len(assessment["policy"]["sources"]) >= 6
    assert "Policy effective dates" not in result["missing_information"]
    assert "Total sum insured" not in result["missing_information"]
    assert "Applicable room-rent limit and per-day room details" in result["missing_information"]
    with fitz.open(stream=base64.b64decode(result["report_pdf_base64"]), filetype="pdf") as report:
        report_text = "\n".join(page.get_text() for page in report)
    assert "Insurance assessment" in report_text
    assert "SYN-POL-2025-001" in report_text
    assert "Pending verification" in report_text


@pytest.mark.skipif(
    not os.environ.get("CLAIMWISE_SAMPLE_PACK_DIR"),
    reason="Set CLAIMWISE_SAMPLE_PACK_DIR to run the user-supplied synthetic claim-pack regression",
)
def test_synthetic_dengue_claim_pack_upload_matches_ground_truth(client, monkeypatch):
    monkeypatch.setattr(settings, "claimwise_model_enabled", False)
    sample_dir = Path(os.environ["CLAIMWISE_SAMPLE_PACK_DIR"])
    medical_names = (
        "01_Dengue_Medical_Record.pdf",
        "03_Dengue_Hospital_Bill.pdf",
        "04_Laboratory_Reports.pdf",
        "05_Pharmacy_Invoice.pdf",
        "06_Insurance_Claim_Form.pdf",
    )
    with ExitStack() as stack:
        files = [
            (
                "medical_files",
                (name, stack.enter_context((sample_dir / name).open("rb")).read(), "application/pdf"),
            )
            for name in medical_names
        ]
        files.append((
            "policy_files",
            (
                "02_SecureCare_Insurance_Policy.pdf",
                stack.enter_context((sample_dir / "02_SecureCare_Insurance_Policy.pdf").open("rb")).read(),
                "application/pdf",
            ),
        ))
        response = client.post("/api/v1/assess", files=files)

    assert response.status_code == 200, response.text
    result = response.json()
    assessment = result["insurance_assessment"]
    assert assessment["patient"]["name"] == "Aarav Sharma"
    assert assessment["patient"]["identifier"] == "SYN-PAT-1001"
    assert assessment["policy"]["insurer"] == "SecureCare Health Insurance"
    assert assessment["policy"]["policy_number"] == "SYN-POL-2025-001"
    assert assessment["policy"]["policy_start"] == "2025-01-01"
    assert assessment["policy"]["policy_end"] == "2026-12-31"
    assert Decimal(assessment["policy"]["sum_insured"]) == Decimal("500000")
    assert Decimal(assessment["policy"]["previous_claims_utilized"]) == Decimal("0")
    assert Decimal(assessment["policy"]["room_rent_limit"]) == Decimal("5000")
    assert Decimal(assessment["policy"]["copayment_percent"]) == Decimal("10")
    assert Decimal(assessment["policy"]["deductible"]) == Decimal("0")
    assert "Dengue" in assessment["diagnosis"]
    assert assessment["diagnosis_coverage_status"] == "covered_indicated"
    assert assessment["policy_active_status"] == "active"
    assert assessment["status"] == "policy_identified_coverage_indicated"
    assert Decimal(assessment["total_hospital_bill"]) == Decimal("85000")
    assert len(assessment["expenses"]) == 12
    room = next(item for item in assessment["expenses"] if item["category"] == "room_and_board")
    assert room["status"] == "conditional"
    assert Decimal(room["amount"]) == Decimal("27500")
    assert Decimal(room["admissible_amount"]) == Decimal("25000")
    nonmedical = next(item for item in assessment["expenses"] if "admission kit" in item["description"].casefold())
    assert nonmedical["status"] == "excluded"
    assert Decimal(nonmedical["amount"]) == Decimal("1000")
    assert sum(
        (Decimal(item["amount"]) for item in assessment["expenses"] if item["status"] == "covered"),
        Decimal("0"),
    ) == Decimal("56500")
    assert Decimal(assessment["admissible_expenses"]) == Decimal("81500")
    assert Decimal(assessment["excluded_expenses"]) == Decimal("1000")
    assert Decimal(assessment["conditional_expenses"]) == Decimal("27500")
    assert Decimal(assessment["copayment_deduction"]) == Decimal("8150")
    assert Decimal(assessment["estimated_insurer_payable"]) == Decimal("73350")
    assert Decimal(assessment["patient_responsibility"]) == Decimal("11650")
    assert Decimal(assessment["remaining_sum_insured"]) == Decimal("426650")
    assert result["model_status"] == "disabled"
    assert not any(
        document["classification"] == "hospital_bill"
        for document in result["processing_summary"]
        if document["filename"] == "06_Insurance_Claim_Form.pdf"
    )
    assert all(
        not any(token in line["description"].casefold() for token in ("gstin", "plot ", "invoice number"))
        for bill in result["hospital_bills"]
        for line in bill["line_items"]
    )
    report_bytes = base64.b64decode(result["report_pdf_base64"])
    with fitz.open(stream=report_bytes, filetype="pdf") as report:
        report_text = "\n".join(page.get_text() for page in report)
    assert "73,350.00" in report_text
    assert "426,650.00" in report_text


def test_allocation_calculates_only_with_verified_policy_and_expense_inputs():
    patient = {"name": "Aarav Sharma", "identifier": "SYN-PAT-1001", "sources": {}}
    policy_person = {"name": "Aarav Sharma", "identifier": "SYN-PAT-1001", "sources": {}}
    policy = {
        "insurer": "Synthetic Health Insurance",
        "policy_number": "SYN-POL-1",
        "policy_type": "Individual",
        "policy_start": "2025-01-01",
        "policy_end": "2026-12-31",
        "sum_insured": Decimal("500000"),
        "room_rent_limit": None,
        "room_rent_limit_explicitly_unlimited": False,
        "copayment_percent": Decimal("10"),
        "deductible": Decimal("0"),
        "initial_waiting_period": "0 days",
        "deductible_explicitly_zero": True,
        "copayment_explicitly_zero": False,
        "waiting_period_explicitly_zero": True,
        "sources": {},
    }
    bill = BillEvidenceResponse(
        filename="bill.pdf",
        bill_number="INV-SYN-1",
        admission_date="2025-03-01",
        discharge_date="2025-03-03",
        total_amount=Decimal("85000"),
        arithmetic_consistent=True,
        line_items=[
            BillLineItemResponse(
                description="Consultation fees",
                quantity=1,
                amount=Decimal("85000"),
                category="professional_fees",
                source=SourceReference(
                    filename="bill.pdf",
                    page_number=1,
                    category="hospital_bill_line_item",
                ),
            )
        ],
    )
    clauses = [
        PolicyClauseResponse(
            exact_text="Dengue is covered.",
            category="coverage",
            source=SourceReference(filename="policy.pdf", page_number=2, category="policy_clause"),
            requires_human_review=False,
        ),
        PolicyClauseResponse(
            exact_text="Consultation fees are covered.",
            category="coverage",
            source=SourceReference(filename="policy.pdf", page_number=4, category="policy_clause"),
            requires_human_review=False,
        ),
    ]
    result = build_insurance_assessment(
        policy_values=policy,
        medical_person=patient,
        policy_person=policy_person,
        diagnoses=[(
            "Dengue",
            SourceReference(filename="medical.pdf", page_number=2, category="diagnosis"),
        )],
        bills=[bill],
        clauses=clauses,
        policy_document_present=True,
    )

    assert result.status == "policy_identified_coverage_indicated"
    assert result.expenses[0].status == "covered"
    assert result.admissible_expenses == Decimal("85000")
    assert result.deductible_applied == Decimal("0")
    assert result.copayment_deduction == Decimal("8500")
    assert result.estimated_insurer_payable == Decimal("76500")
    assert result.patient_responsibility == Decimal("8500")
    assert result.remaining_sum_insured is None
    bill_with_tax = bill.model_copy(update={
        "total_amount": Decimal("85100"),
        "tax_amount": Decimal("100"),
        "tax_sources": [
            SourceReference(filename="bill.pdf", page_number=1, category="bill_tax"),
        ],
    })
    with_tax = build_insurance_assessment(
        policy_values=policy,
        medical_person=patient,
        policy_person=policy_person,
        diagnoses=[(
            "Dengue",
            SourceReference(filename="medical.pdf", page_number=2, category="diagnosis"),
        )],
        bills=[bill_with_tax],
        clauses=clauses,
        policy_document_present=True,
    )
    assert with_tax.expenses[-1].description == "Tax / GST"
    assert with_tax.expenses[-1].status == "conditional"
    assert with_tax.conditional_expenses == Decimal("100")
    assert with_tax.estimated_insurer_payable is None
    conflicting = build_insurance_assessment(
        policy_values=policy,
        medical_person={"name": "Maya Sharma", "identifier": "SYN-PAT-1001", "sources": {}},
        policy_person=policy_person,
        diagnoses=[(
            "Dengue",
            SourceReference(filename="medical.pdf", page_number=2, category="diagnosis"),
        )],
        bills=[bill],
        clauses=clauses,
        policy_document_present=True,
    )
    assert conflicting.status == "policy_identified_coverage_not_indicated"
    assert conflicting.estimated_insurer_payable is None


def test_waiting_period_is_deterministic_and_not_a_settlement_promise():
    from datetime import datetime

    result = calculate_policy_conditions(
        policy_start=datetime(2025, 1, 1),
        policy_end=datetime(2026, 12, 31),
        admission_date=datetime(2025, 6, 1),
        amount=5000,
        deductible=0,
        copayment_percent=0,
        sum_insured=10000,
        deductible_explicitly_zero=True,
        copayment_explicitly_zero=True,
        waiting_period_required=True,
        waiting_period_end=datetime(2027, 1, 1),
    )
    assert result["result"] == "waiting_period_not_elapsed"
    assert result["eligible_estimate"] is None


def test_model_unavailable_keeps_extraction(client, monkeypatch):
    monkeypatch.setattr(settings, "claimwise_model_enabled", True)
    monkeypatch.setattr(settings, "claimwise_model_endpoint", "http://127.0.0.1:1")
    monkeypatch.setattr(settings, "claimwise_model_timeout", 0.1)
    response = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("medical.pdf", make_pdf(["Diagnosis: Asthma"]), "application/pdf")),
            ("policy_files", ("policy.pdf", make_pdf(["Coverage applies to Asthma"]), "application/pdf")),
        ],
    )
    assert response.status_code == 200
    assert response.json()["model_status"] == "unavailable"
    assert response.json()["model_assistance"] is None
    assert "extracted evidence is preserved" in response.json()["model_error"]
    assert response.json()["processing_summary"]


def test_model_assistance_uses_validated_private_client_output(client, monkeypatch):
    from app.schemas import AnalysisResponse, StructuredAssessmentExplanation

    class FakeModelClient:
        async def analyze(self, text: str, document_type: str) -> AnalysisResponse:
            assert "Asthma" in text
            assert "Coverage applies to Asthma" in text
            assert document_type == "claim_assessment_evidence_summary"
            return AnalysisResponse(
                summary="Synthetic evidence summary.",
                document_type=document_type,
                key_details=["Synthetic diagnosis retained"],
                recommendations=["Verify the original policy"],
                structured_assessment=StructuredAssessmentExplanation(
                    document_type=document_type,
                    summary="Synthetic evidence summary.",
                    eligibility_status="verification_required",
                    reasons=["Synthetic test requires manual verification."],
                    supporting_sources=[],
                    uncertainties=["Synthetic fixture only."],
                    abstained=False,
                    deterministic_calculation_required=True,
                ),
            )

    monkeypatch.setattr(settings, "claimwise_model_enabled", True)
    monkeypatch.setattr(settings, "claimwise_model_test_mode", False)
    monkeypatch.setattr("app.stateless_service.get_model_client", FakeModelClient)
    response = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("medical.pdf", make_pdf(["Diagnosis: Asthma"]), "application/pdf")),
            ("policy_files", ("policy.pdf", make_pdf(["Coverage applies to Asthma"]), "application/pdf")),
        ],
    )
    assert response.status_code == 200
    result = response.json()
    assert result["model_status"] == "inference_completed"
    assert result["model_assistance"]["summary"] == "Synthetic evidence summary."
    assert result["model_assistance"]["provenance"] == "model_generated_unverified"
    assert result["model_assistance"]["structured_assessment"]["deterministic_calculation_required"] is True


def test_test_adapter_is_explicit_and_labeled(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "claimwise_model_test_mode", True)
    monkeypatch.setattr(settings, "claimwise_model_enabled", False)
    response = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("medical.pdf", make_pdf(["Diagnosis: Asthma"]), "application/pdf")),
            ("policy_files", ("policy.pdf", make_pdf(["Coverage applies to Asthma"]), "application/pdf")),
        ],
    )
    assert response.status_code == 200
    result = response.json()
    assert result["model_status"] == "test_adapter_only"
    assert result["model_assistance"]["provenance"] == "model_generated_unverified"
    assert "test fixture" in result["model_assistance"]["summary"].lower()


def test_assess_closes_uploaded_files_when_processing_fails(monkeypatch):
    from app.main import assess

    upload = UploadFile(filename="synthetic.pdf", file=io.BytesIO(b"temporary upload"))

    async def fail_processing(_medical, _policy):
        raise RuntimeError("synthetic processing failure")

    monkeypatch.setattr("app.main.process_assessment", fail_processing)

    async def run_assessment():
        with pytest.raises(RuntimeError, match="synthetic processing failure"):
            await assess([upload], [])

    asyncio.run(run_assessment())
    assert upload.file.closed


def test_test_adapter_is_not_enabled_in_production(monkeypatch, client):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "claimwise_model_test_mode", True)
    monkeypatch.setattr(settings, "claimwise_model_enabled", True)
    response = client.post(
        "/api/v1/assess",
        files=[
            ("medical_files", ("medical.pdf", make_pdf(["Diagnosis: Asthma"]), "application/pdf")),
            ("policy_files", ("policy.pdf", make_pdf(["Coverage applies to Asthma"]), "application/pdf")),
        ],
    )
    assert response.status_code == 200
    result = response.json()
    assert result["model_status"] == "unavailable"
    assert result["model_assistance"] is None
