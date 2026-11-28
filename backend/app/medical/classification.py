import re
from typing import Literal

from pydantic import BaseModel


MedicalDocumentType = Literal[
    "discharge_summary",
    "lab_report",
    "prescription",
    "imaging_report",
    "diagnostic_report",
    "clinical_note",
    "medical_report",
    "insurance_policy",
    "hospital_bill",
    "pharmacy_receipt",
    "unclassified",
]


class MedicalDocumentClassification(BaseModel):
    document_type: MedicalDocumentType


def classify_document(pages: list[dict], kind: str) -> str:
    text = "\n".join(page.get("text", "") for page in pages).casefold()
    if not text.strip():
        return "unclassified"

    if kind == "insurance":
        if re.search(r"\b(policy wording|insurance policy|sum insured|policy schedule|insurance certificate)\b", text):
            return "insurance_policy"
        return "unclassified"
    if kind == "bill":
        if re.search(r"\b(insurance claim form|claim form|claim settlement form)\b", text):
            return "unclassified"
        if re.search(r"\b(itemized hospital expense breakdown|final inpatient bill)\b", text):
            return "hospital_bill"
        if re.search(r"\b(pharmacy (?:receipt|bill|invoice)|drug store|medical store)\b", text):
            return "pharmacy_receipt"
        if re.search(r"\b(hospital bill|inpatient bill|hospital invoice)\b", text):
            return "hospital_bill"
        if re.search(r"\b(invoice|bill no\.?|grand total|amount payable)\b", text):
            return "hospital_bill"
        return "unclassified"
    if kind != "medical":
        return "unclassified"

    if re.search(r"\b(insurance claim form|claim form|claim settlement form)\b", text):
        return "insurance_claim_form"

    signals = (
        ("discharge_summary", r"\bdischarge\s+summary\b|\bdischarge\s+diagnosis\b"),
        ("lab_report", r"\blaboratory\s+report\b|\blab(?:oratory)?\s+results?\b|\breference\s+range\b"),
        ("prescription", r"\bprescription\b|\bprescribed\b|\bmedication\s+order\b|\brx\s*:"),
        ("imaging_report", r"\b(?:x[\s-]?ray|mri|ct\s+scan|ultrasound)\s+(?:report|findings|impression)\b"),
        ("clinical_note", r"\b(?:progress|clinical|consultation)\s+note\b"),
        ("diagnostic_report", r"\bdiagnostic\s+report\b"),
        ("medical_report", r"\bmedical\s+report\b"),
    )
    for document_type, pattern in signals:
        if re.search(pattern, text):
            return MedicalDocumentClassification(document_type=document_type).document_type
    if re.search(r"(?im)^\s*(?:diagnosis|procedure|clinical finding)\s*:", text):
        return "medical_report"
    return "unclassified"


def classify_medical_document(pages: list[dict]) -> str:
    return classify_document(pages, "medical")
