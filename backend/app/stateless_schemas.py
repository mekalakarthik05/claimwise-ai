from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from .schemas import StructuredAssessmentExplanation


class SourceReference(BaseModel):
    filename: str
    page_number: int = Field(ge=1)
    category: str


class EvidenceItem(BaseModel):
    finding: str
    category: str
    source: SourceReference
    source_category: Literal["doctor_documented", "document_extracted", "lab_measured"]
    uncertainty: str = "No uncertainty recorded."


class LabEvidenceItem(BaseModel):
    test_name: str
    measured_value: str
    unit: str | None = None
    reference_range: str | None = None
    test_date: str | None = None
    source: SourceReference


class BillLineItemResponse(BaseModel):
    description: str
    quantity: float | None = None
    amount: Decimal
    category: str
    source: SourceReference


class BillEvidenceResponse(BaseModel):
    filename: str
    hospital_name: str | None = None
    bill_number: str | None = None
    bill_date: str | None = None
    admission_date: str | None = None
    discharge_date: str | None = None
    total_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    tax_sources: list[SourceReference] = Field(default_factory=list)
    sources: dict[str, SourceReference] = Field(default_factory=dict)
    arithmetic_consistent: bool | None = None
    validation_message: str | None = None
    line_items: list[BillLineItemResponse] = Field(default_factory=list)


class PersonDetailsResponse(BaseModel):
    name: str | None = None
    identifier: str | None = None
    sources: dict[str, SourceReference] = Field(default_factory=dict)


class PolicyDetailsResponse(BaseModel):
    insurer: str | None = None
    policy_number: str | None = None
    policy_type: str | None = None
    policy_start: str | None = None
    policy_end: str | None = None
    sum_insured: Decimal | None = None
    previous_claims_utilized: Decimal | None = None
    available_sum_insured_before_claim: Decimal | None = None
    room_rent_limit: Decimal | None = None
    room_rent_limit_explicitly_unlimited: bool = False
    copayment_percent: Decimal | None = None
    deductible: Decimal | None = None
    initial_waiting_period: str | None = None
    deductible_explicitly_zero: bool = False
    copayment_explicitly_zero: bool = False
    waiting_period_explicitly_zero: bool = False
    sources: dict[str, SourceReference] = Field(default_factory=dict)


class PolicyClauseResponse(BaseModel):
    exact_text: str
    clause_identifier: str | None = None
    section_heading: str | None = None
    category: str
    source: SourceReference
    requires_human_review: bool
    ambiguity: str | None = None


class CoverageCheckResponse(BaseModel):
    check: str
    result: str
    source: SourceReference | None = None
    sources: list[SourceReference] = Field(default_factory=list)


class ExpenseAssessmentResponse(BaseModel):
    description: str
    category: str
    quantity: float | None = None
    amount: Decimal
    status: Literal["covered", "conditional", "excluded", "requires_additional_evidence"]
    admissible_amount: Decimal | None = None
    source: SourceReference
    sources: list[SourceReference] = Field(default_factory=list)
    policy_references: list[str] = Field(default_factory=list)
    explanation: str


class InsuranceAssessmentResponse(BaseModel):
    status: Literal[
        "policy_identified_coverage_indicated",
        "policy_identified_coverage_not_indicated",
        "policy_identified_additional_verification_required",
        "no_policy_document_identified",
    ]
    policy_identified: bool
    patient: PersonDetailsResponse = Field(default_factory=PersonDetailsResponse)
    policy: PolicyDetailsResponse = Field(default_factory=PolicyDetailsResponse)
    diagnosis: str | None = None
    diagnosis_coverage_status: str
    policy_active_status: str
    coverage_checks: list[CoverageCheckResponse] = Field(default_factory=list)
    expenses: list[ExpenseAssessmentResponse] = Field(default_factory=list)
    total_hospital_bill: Decimal | None = None
    admissible_expenses: Decimal | None = None
    excluded_expenses: Decimal | None = None
    conditional_expenses: Decimal | None = None
    copayment_deduction: Decimal | None = None
    deductible_applied: Decimal | None = None
    estimated_insurer_payable: Decimal | None = None
    patient_responsibility: Decimal | None = None
    remaining_sum_insured: Decimal | None = None
    settlement_status: str
    explanation: str


class AssessmentFinding(BaseModel):
    finding: str
    status: Literal[
        "potentially_covered",
        "potentially_excluded",
        "conditional",
        "insufficient_information",
        "human_review_required",
    ]
    medical_evidence: list[EvidenceItem] = Field(default_factory=list)
    policy_clauses: list[PolicyClauseResponse] = Field(default_factory=list)
    explanation: str
    rule_calculation: dict | None = None
    uncertainty: str
    requires_human_review: bool = True


class DocumentProcessingSummary(BaseModel):
    filename: str
    document_kind: Literal["medical", "policy"]
    classification: str
    status: Literal["completed", "needs_review", "failed"]
    page_count: int
    extracted_text_chars: int
    warnings: list[str] = Field(default_factory=list)


class ModelAssistanceResponse(BaseModel):
    summary: str
    key_details: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    structured_assessment: StructuredAssessmentExplanation | None = None
    provenance: Literal["model_generated_unverified"] = "model_generated_unverified"


class StatelessAssessmentResponse(BaseModel):
    processing_summary: list[DocumentProcessingSummary]
    medical_evidence: list[EvidenceItem]
    laboratory_results: list[LabEvidenceItem]
    hospital_bills: list[BillEvidenceResponse]
    policy_clauses: list[PolicyClauseResponse]
    insurance_assessment: InsuranceAssessmentResponse | None = None
    findings: list[AssessmentFinding]
    missing_information: list[str]
    model_status: Literal["disabled", "inference_completed", "unavailable", "test_adapter_only"]
    model_assistance: ModelAssistanceResponse | None = None
    model_error: str | None = None
    preliminary_assessment: str
    report_filename: str
    report_pdf_base64: str
