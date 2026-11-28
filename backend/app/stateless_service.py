import base64
import io
import json
import logging
import re
from xml.sax.saxutils import escape

from fastapi import HTTPException, UploadFile
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from .ai import get_model_client
from .config import settings
from .engine.allocation import build_insurance_assessment
from .insurance.clauses import extract_policy_clauses
from .insurance.structured import extract_person_details, extract_structured_policy
from .medical.bills import extract_hospital_bill
from .medical.classification import classify_document
from .medical.extraction import (
    DocumentExtractionError,
    extract_document_pages,
    extract_documented_medical_findings,
    extract_lab_results,
)
from .stateless_schemas import (
    AssessmentFinding,
    BillEvidenceResponse,
    BillLineItemResponse,
    DocumentProcessingSummary,
    EvidenceItem,
    LabEvidenceItem,
    ModelAssistanceResponse,
    PolicyClauseResponse,
    SourceReference,
    StatelessAssessmentResponse,
)


MAX_FILE_SIZE = 25 * 1024 * 1024
MAX_REQUEST_SIZE = 80 * 1024 * 1024
SUPPORTED_TYPES = {"application/pdf", "image/jpeg", "image/png"}
logger = logging.getLogger(__name__)


def validate_document(file: UploadFile, content: bytes) -> None:
    if file.content_type not in SUPPORTED_TYPES:
        raise HTTPException(status_code=415, detail="Only PDF, JPG/JPEG and PNG documents are supported")
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Each document exceeds the 25 MB limit")
    filename = file.filename or ""
    if "\\" in filename or "/" in filename:
        filename = re.sub(r".*[\\/]", "", filename)
    extension = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    allowed = {
        "application/pdf": (("pdf",), (b"%PDF-",)),
        "image/jpeg": (("jpg", "jpeg"), (b"\xff\xd8\xff",)),
        "image/png": (("png",), (b"\x89PNG\r\n\x1a\n",)),
    }
    extensions, signatures = allowed[file.content_type]
    if extension not in extensions:
        raise HTTPException(status_code=415, detail="File extension does not match the declared content type")
    if not any(content.startswith(signature) for signature in signatures):
        raise HTTPException(status_code=415, detail="File contents do not match the declared type")


def _tokens(text: str) -> set[str]:
    stop = {"and", "or", "the", "of", "a", "an", "to", "for", "with", "from", "due"}
    return {
        token.lower()
        for token in re.findall(r"[A-Za-z0-9]{3,}", text)
        if token.lower() not in stop
    }


def _clause_matches(finding: str, clauses: list[PolicyClauseResponse]) -> list[PolicyClauseResponse]:
    finding_tokens = _tokens(finding)
    return [
        clause for clause in clauses
        if finding_tokens and finding_tokens.issubset(_tokens(clause.exact_text))
    ][:5]


async def _model_assistance(
    medical_evidence: list[EvidenceItem],
    laboratory_results: list[LabEvidenceItem],
    bills: list[BillEvidenceResponse],
    policy_clauses: list[PolicyClauseResponse],
) -> tuple[str, ModelAssistanceResponse | None, str | None]:
    if settings.claimwise_model_test_mode and settings.app_env.lower() == "test":
        status = "test_adapter_only"
    elif not settings.claimwise_model_enabled:
        return "disabled", None, None
    else:
        status = "inference_completed"

    extracted_data = {
        "medical_evidence": [item.model_dump(mode="json") for item in medical_evidence],
        "laboratory_results": [item.model_dump(mode="json") for item in laboratory_results],
        "hospital_bills": [item.model_dump(mode="json") for item in bills],
        "policy_clauses": [item.model_dump(mode="json") for item in policy_clauses],
    }
    try:
        analysis = await get_model_client().analyze(
            json.dumps(extracted_data, ensure_ascii=True),
            "claim_assessment_evidence_summary",
        )
    except RuntimeError:
        logger.exception("ClaimWise-SLM inference failed; deterministic extraction was retained")
        return "unavailable", None, "ClaimWise-SLM inference is unavailable; extracted evidence is preserved."

    return status, ModelAssistanceResponse(
        summary=analysis.summary,
        key_details=analysis.key_details,
        recommendations=analysis.recommendations,
        structured_assessment=analysis.structured_assessment,
    ), None


def _build_pdf(
    response: StatelessAssessmentResponse,
) -> bytes:
    output = io.BytesIO()
    styles = getSampleStyleSheet()
    story = [
        Paragraph("ClaimWise AI", styles["Title"]),
        Paragraph(
            "<b>PRELIMINARY DOCUMENT-ASSISTED ASSESSMENT — NOT A FINAL CLAIM DECISION</b>",
            styles["Heading2"],
        ),
        Spacer(1, 12),
        Paragraph(escape(response.preliminary_assessment), styles["BodyText"]),
        Spacer(1, 12),
    ]
    assessment = response.insurance_assessment
    if assessment:
        def display_amount(value):
            return f"INR {value:,.2f}" if value is not None else "Pending verification"

        patient_fields = [
            ("Patient", assessment.patient.name),
            ("Patient ID", assessment.patient.identifier),
            ("Insurer", assessment.policy.insurer),
            ("Policy number", assessment.policy.policy_number),
            ("Policy type", assessment.policy.policy_type),
            ("Policy period", f"{assessment.policy.policy_start or 'Unknown'} to {assessment.policy.policy_end or 'Unknown'}"),
            ("Diagnosis", assessment.diagnosis),
            ("Diagnosis coverage", assessment.diagnosis_coverage_status.replace("_", " ")),
            ("Total sum insured", display_amount(assessment.policy.sum_insured)),
            ("Previously utilized", display_amount(assessment.policy.previous_claims_utilized)),
            ("Available sum insured before claim", display_amount(assessment.policy.available_sum_insured_before_claim)),
            ("Hospital bill", display_amount(assessment.total_hospital_bill)),
            ("Admissible expenses", display_amount(assessment.admissible_expenses)),
            ("Excluded expenses", display_amount(assessment.excluded_expenses)),
            ("Conditional expenses", display_amount(assessment.conditional_expenses)),
            ("Co-payment deduction", display_amount(assessment.copayment_deduction)),
            ("Deductible applied", display_amount(assessment.deductible_applied)),
            ("Estimated insurer payable", display_amount(assessment.estimated_insurer_payable)),
            ("Patient responsibility", display_amount(assessment.patient_responsibility)),
            ("Remaining sum insured", display_amount(assessment.remaining_sum_insured)),
            ("Settlement status", assessment.settlement_status),
        ]
        story.extend([
            Paragraph("Insurance assessment", styles["Heading1"]),
            Paragraph(escape(assessment.status.replace("_", " ").upper()), styles["Heading2"]),
            Paragraph(escape(assessment.explanation), styles["BodyText"]),
            Spacer(1, 8),
        ])
        for label, value in patient_fields:
            if value is not None:
                story.append(Paragraph(
                    f"<b>{escape(label)}:</b> {escape(str(value))}",
                    styles["BodyText"],
                ))
        story.append(Spacer(1, 8))
        story.append(Paragraph("Policy coverage verification", styles["Heading2"]))
        for check in assessment.coverage_checks:
            check_sources = check.sources or ([check.source] if check.source else [])
            source = "; ".join(
                f"{item.filename}, page {item.page_number}"
                for item in check_sources
            )
            check_text = f"{check.check}: {check.result}"
            if source:
                check_text += f" — {source}"
            story.append(Paragraph(
                escape(check_text),
                styles["BodyText"],
            ))
        story.append(Spacer(1, 8))
        story.append(Paragraph("Expense-wise assessment", styles["Heading2"]))
        if assessment.expenses:
            for expense in assessment.expenses:
                sources = expense.sources or [expense.source]
                source = "; ".join(
                    f"{item.filename}, page {item.page_number}"
                    for item in sources
                )
                story.append(Paragraph(
                    escape(
                        f"{expense.description} | {expense.category} | {expense.status} | "
                        f"{display_amount(expense.amount)} | {source}"
                    ),
                    styles["BodyText"],
                ))
                story.append(Paragraph(escape(expense.explanation), styles["BodyText"]))
                for reference in expense.policy_references:
                    story.append(Paragraph(escape(f"Policy reference: {reference}"), styles["BodyText"]))
        else:
            story.append(Paragraph(
                "No reliable bill line items were extracted for allocation.",
                styles["BodyText"],
            ))
        story.append(Spacer(1, 12))
    story.append(Paragraph("Uploaded documents", styles["Heading2"]))
    if response.model_assistance:
        story.extend([
            Spacer(1, 12),
            Paragraph("Unverified model-generated assistance", styles["Heading2"]),
            Paragraph(escape(response.model_assistance.summary), styles["BodyText"]),
        ])
        for detail in response.model_assistance.key_details:
            story.append(Paragraph(escape(detail), styles["BodyText"]))
        for recommendation in response.model_assistance.recommendations:
            story.append(Paragraph(escape(recommendation), styles["BodyText"]))
    if response.model_error:
        story.extend([
            Spacer(1, 12),
            Paragraph(escape(response.model_error), styles["BodyText"]),
        ])
    for document in response.processing_summary:
        story.append(Paragraph(
            escape(f"{document.filename} | {document.classification} | {document.status} | {document.page_count} page(s)"),
            styles["BodyText"],
        ))
    story.append(Spacer(1, 12))
    story.append(Paragraph("Medical evidence", styles["Heading2"]))
    if response.medical_evidence:
        for item in response.medical_evidence:
            story.append(Paragraph(
                escape(f"{item.category}: {item.finding} — {item.source.filename}, page {item.source.page_number}"),
                styles["BodyText"],
            ))
    else:
        story.append(Paragraph("No medical evidence was extracted.", styles["BodyText"]))
    story.append(Spacer(1, 12))
    story.append(Paragraph("Laboratory evidence", styles["Heading2"]))
    if response.laboratory_results:
        for item in response.laboratory_results:
            story.append(Paragraph(
                escape(
                    f"{item.test_name}: {item.measured_value} {item.unit or ''}"
                    f"{' (reference ' + item.reference_range + ')' if item.reference_range else ''}"
                    f" — {item.source.filename}, page {item.source.page_number}"
                ),
                styles["BodyText"],
            ))
    else:
        story.append(Paragraph("No laboratory values were extracted.", styles["BodyText"]))
    story.append(Spacer(1, 12))
    story.append(Paragraph("Policy clauses", styles["Heading2"]))
    if response.policy_clauses:
        for clause in response.policy_clauses:
            story.append(Paragraph(
                escape(
                    f"{clause.source.filename}, page {clause.source.page_number}: "
                    f"{clause.exact_text}"
                ),
                styles["BodyText"],
            ))
    else:
        story.append(Paragraph("No policy clauses were extracted.", styles["BodyText"]))
    story.append(Spacer(1, 12))
    story.append(Paragraph("Expense-wise assessment", styles["Heading2"]))
    if response.findings:
        for finding in response.findings:
            story.append(Paragraph(
                f"<b>{escape(finding.finding)}</b> — {escape(finding.status)}",
                styles["BodyText"],
            ))
            story.append(Paragraph(escape(finding.explanation), styles["BodyText"]))
            story.append(Paragraph(escape(finding.uncertainty), styles["BodyText"]))
    else:
        story.append(Paragraph("No expense-wise findings could be established.", styles["BodyText"]))
    story.append(Spacer(1, 12))
    story.append(Paragraph("Missing information", styles["Heading2"]))
    if response.missing_information:
        for item in response.missing_information:
            story.append(Paragraph(escape(item), styles["BodyText"]))
    else:
        story.append(Paragraph("No tracked missing-information categories were identified.", styles["BodyText"]))
    story.append(Spacer(1, 12))
    story.append(Paragraph(
        "Human review checklist: Verify source documents, exact policy wording, dates, bill arithmetic, "
        "waiting periods, exclusions, limits, deductibles and co-payments. "
        "This report is not an insurer approval or settlement promise.",
        styles["BodyText"],
    ))
    SimpleDocTemplate(output, pagesize=letter).build(story)
    return output.getvalue()


async def process_assessment(
    medical_files: list[UploadFile],
    policy_files: list[UploadFile],
) -> StatelessAssessmentResponse:
    request_total = 0
    processing_summary: list[DocumentProcessingSummary] = []
    medical_evidence: list[EvidenceItem] = []
    lab_results: list[LabEvidenceItem] = []
    hospital_bills: list[BillEvidenceResponse] = []
    policy_clauses: list[PolicyClauseResponse] = []
    policy_pages: list[dict] = []
    medical_pages: list[dict] = []
    missing: list[str] = []

    if not medical_files:
        missing.append("At least one medical document")
    if not policy_files:
        missing.append("At least one actual insurance policy document")

    async def process_files(files: list[UploadFile], kind: str) -> None:
        nonlocal request_total
        for file in files:
            content = await file.read(MAX_FILE_SIZE + 1)
            request_total += len(content)
            if request_total > MAX_REQUEST_SIZE:
                raise HTTPException(status_code=413, detail="The combined document upload exceeds the 80 MB limit")
            validate_document(file, content)
            filename = file.filename or "document"
            try:
                pages = extract_document_pages(content, file.content_type)
            except DocumentExtractionError as exc:
                processing_summary.append(DocumentProcessingSummary(
                    filename=filename,
                    document_kind="policy" if kind == "policy" else "medical",
                    classification="unclassified",
                    status="failed",
                    page_count=0,
                    extracted_text_chars=0,
                    warnings=[str(exc)],
                ))
                continue
            readable_pages = [page for page in pages if page.get("text", "").strip()]
            warnings = [
                page["extraction_error"]
                for page in pages
                if page.get("extraction_error")
            ]
            if not readable_pages:
                warnings.append("No readable text was extracted")
            classification = classify_document(pages, "insurance" if kind == "policy" else "medical")
            if kind == "medical":
                bill_classification = classify_document(pages, "bill")
                if bill_classification in {"hospital_bill", "pharmacy_receipt"}:
                    classification = bill_classification
            status = "needs_review" if warnings else "completed"
            extracted_chars = sum(len(page.get("text", "")) for page in readable_pages)
            processing_summary.append(DocumentProcessingSummary(
                filename=filename,
                document_kind="policy" if kind == "policy" else "medical",
                classification=classification,
                status=status,
                page_count=len(pages),
                extracted_text_chars=extracted_chars,
                warnings=warnings,
            ))
            if kind == "policy":
                policy_pages.extend({**page, "filename": filename} for page in pages)
                for clause in extract_policy_clauses(pages):
                    policy_clauses.append(PolicyClauseResponse(
                        exact_text=clause["exact_text"],
                        clause_identifier=clause.get("clause_identifier"),
                        section_heading=clause.get("section_heading"),
                        category=clause["category"],
                        source=SourceReference(
                            filename=filename,
                            page_number=clause["page_number"],
                            category="policy_clause",
                        ),
                        requires_human_review=clause["requires_human_review"],
                        ambiguity=clause.get("ambiguity"),
                    ))
                continue
            medical_pages.extend({**page, "filename": filename} for page in pages)
            is_imaging_photo = (
                file.content_type.startswith("image/")
                and classification == "imaging_report"
            )
            if not is_imaging_photo:
                for finding in extract_documented_medical_findings(pages):
                    medical_evidence.append(EvidenceItem(
                        finding=finding["finding"],
                        category=finding["category"],
                        source=SourceReference(
                            filename=filename,
                            page_number=finding["page_number"],
                            category=finding["category"],
                        ),
                        source_category=finding["source_category"],
                        uncertainty="Extracted from the uploaded document; verify against the original.",
                    ))
                for lab in extract_lab_results(pages):
                    lab_results.append(LabEvidenceItem(
                        test_name=lab["test_name"],
                        measured_value=lab["measured_value"],
                        unit=lab.get("unit"),
                        reference_range=lab.get("reference_range"),
                        test_date=lab.get("test_date"),
                        source=SourceReference(
                            filename=filename,
                            page_number=lab["page_number"],
                            category="laboratory_result",
                        ),
                    ))
            if classification == "hospital_bill":
                bill = extract_hospital_bill(pages)
                line_items = [
                    BillLineItemResponse(
                        description=item.description,
                        quantity=item.quantity,
                        amount=item.amount,
                        category=item.category,
                        source=SourceReference(
                            filename=filename,
                            page_number=item.page_number,
                            category="hospital_bill_line_item",
                        ),
                    )
                    for item in bill.line_items
                ]
                hospital_bills.append(BillEvidenceResponse(
                    filename=filename,
                    hospital_name=bill.hospital_name,
                    bill_number=bill.bill_number,
                    bill_date=bill.bill_date,
                    admission_date=bill.admission_date,
                    discharge_date=bill.discharge_date,
                    total_amount=bill.total_amount,
                    tax_amount=bill.tax_amount,
                    tax_sources=[
                        SourceReference(
                            filename=filename,
                            page_number=page_number,
                            category="bill_tax",
                        )
                        for page_number in bill.tax_page_numbers
                    ],
                    sources={
                        field: SourceReference(
                            filename=filename,
                            page_number=page_number,
                            category=f"bill_{field}",
                        )
                        for field, page_number in bill.field_page_numbers.items()
                    },
                    arithmetic_consistent=bill.arithmetic_consistent,
                    validation_message=bill.validation_message,
                    line_items=line_items,
                ))

    await process_files(medical_files, "medical")
    await process_files(policy_files, "policy")

    findings: list[AssessmentFinding] = []
    for evidence in medical_evidence:
        if evidence.category not in {"diagnosis", "procedure"}:
            continue
        matches = _clause_matches(evidence.finding, policy_clauses)
        exclusion_matches = [
            clause for clause in matches
            if clause.category in {"exclusion", "pre_existing_disease"}
        ]
        coverage_matches = [
            clause for clause in matches
            if clause.category in {"coverage", "policy_clause"}
            and re.search(r"(?i)\b(covered|coverage|payable|will\s+cover|shall\s+cover)\b", clause.exact_text)
            and not re.search(r"(?i)\b(not\s+covered|excluded|exclusion|will\s+not\s+cover)\b", clause.exact_text)
        ]
        if exclusion_matches:
            status = "potentially_excluded"
            explanation = "Related exclusion wording was found in the uploaded policy; scope requires human verification."
        elif coverage_matches:
            status = "potentially_covered"
            explanation = "Diagnosis-specific coverage wording was found in the uploaded policy; policy conditions still require verification."
        elif matches:
            status = "conditional"
            explanation = "Related policy wording was found, but it does not establish coverage."
        else:
            status = "insufficient_information"
            explanation = "No diagnosis-specific coverage or exclusion wording was extracted."
        findings.append(AssessmentFinding(
            finding=evidence.finding,
            status=status,
            medical_evidence=[evidence],
            policy_clauses=exclusion_matches or coverage_matches or matches,
            explanation=explanation,
            uncertainty="This is a preliminary document assessment, not an insurer decision.",
            requires_human_review=True,
        ))

    policy_values = extract_structured_policy(policy_pages)
    medical_person = extract_person_details(medical_pages)
    policy_person = extract_person_details(policy_pages)
    diagnoses = [
        (evidence.finding, evidence.source)
        for evidence in medical_evidence
        if evidence.category == "diagnosis"
    ]
    insurance_assessment = build_insurance_assessment(
        policy_values=policy_values,
        medical_person=medical_person,
        policy_person=policy_person,
        diagnoses=diagnoses,
        bills=hospital_bills,
        clauses=policy_clauses,
        policy_document_present=bool(policy_pages and any(page.get("text", "").strip() for page in policy_pages)),
    )

    if not policy_clauses:
        missing.append("Extractable policy clauses")
    if not policy_values["policy_start"] or not policy_values["policy_end"]:
        missing.append("Policy effective dates")
    if not policy_values["policy_number"]:
        missing.append("Policy number")
    if policy_values["sum_insured"] is None:
        missing.append("Total sum insured")
    if not medical_evidence and not lab_results:
        missing.append("Medical evidence or laboratory report")
    if not hospital_bills:
        missing.append("Hospital bill or bill line items")
    elif len(hospital_bills) > 1:
        missing.append("Reconcile multiple bill documents before calculating a combined total")
    if any(bill.arithmetic_consistent is False for bill in hospital_bills):
        missing.append("Resolve inconsistent hospital bill totals")
    if not diagnoses:
        missing.append("Documented diagnosis")
    if insurance_assessment.policy_active_status == "unknown":
        missing.append("Hospitalization date for policy-period verification")
    if insurance_assessment.diagnosis_coverage_status in {
        "unknown",
        "waiting_period_unknown",
    }:
        missing.append("Diagnosis-specific coverage and waiting-period verification")
    if not medical_person.get("name") and not medical_person.get("identifier"):
        missing.append("Patient identity details")
    if not policy_values["copayment_explicitly_zero"] and policy_values["copayment_percent"] is None:
        missing.append("Co-payment percentage or explicit no-co-payment wording")
    if not policy_values["deductible_explicitly_zero"] and policy_values["deductible"] is None:
        missing.append("Deductible amount or explicit no-deductible wording")
    if hospital_bills and any(
        line.category == "room_and_board" for bill in hospital_bills for line in bill.line_items
    ) and not policy_values["room_rent_limit_explicitly_unlimited"] and policy_values["room_rent_limit"] is None:
        missing.append("Applicable room-rent limit and per-day room details")
    if any(bill.tax_amount is not None and bill.tax_amount > 0 for bill in hospital_bills):
        missing.append("Tax amount treatment and policy admissibility")
    if any(item.status == "conditional" for item in insurance_assessment.expenses):
        missing.append("Expense-specific policy conditions or sub-limits")

    model_status, model_assistance, model_error = await _model_assistance(
        medical_evidence,
        lab_results,
        hospital_bills,
        policy_clauses,
    )
    preliminary_assessment = (
        f"{insurance_assessment.status.replace('_', ' ').upper()}. "
        f"{insurance_assessment.explanation} "
        f"Settlement status: {insurance_assessment.settlement_status}."
    )
    provisional = StatelessAssessmentResponse(
        processing_summary=processing_summary,
        medical_evidence=medical_evidence,
        laboratory_results=lab_results,
        hospital_bills=hospital_bills,
        policy_clauses=policy_clauses,
        insurance_assessment=insurance_assessment,
        findings=findings,
        missing_information=sorted(set(missing)),
        model_status=model_status,
        model_assistance=model_assistance,
        model_error=model_error,
        preliminary_assessment=preliminary_assessment,
        report_filename="claimwise-preliminary-assessment.pdf",
        report_pdf_base64="",
    )
    pdf_bytes = _build_pdf(provisional)
    provisional.report_pdf_base64 = base64.b64encode(pdf_bytes).decode("ascii")
    return provisional
