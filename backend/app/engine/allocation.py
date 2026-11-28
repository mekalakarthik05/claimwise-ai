import calendar
import re
from datetime import date, datetime
from decimal import Decimal

from ..stateless_schemas import (
    BillEvidenceResponse,
    CoverageCheckResponse,
    ExpenseAssessmentResponse,
    InsuranceAssessmentResponse,
    PersonDetailsResponse,
    PolicyClauseResponse,
    PolicyDetailsResponse,
    SourceReference,
)


CATEGORY_TERMS = {
    "room_and_board": {"room", "bed", "ward", "accommodation"},
    "professional_fees": {"doctor", "physician", "consultation", "professional"},
    "medication": {"medicine", "medicines", "pharmacy", "drug", "medication"},
    "diagnostics": {"lab", "laboratory", "test", "pathology", "diagnostic", "investigation"},
    "procedure": {"procedure", "surgery", "operation"},
    "nursing": {"nursing"},
    "tax": {"tax", "gst"},
    "uncategorized": set(),
}
WORD_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
GENERIC_EXPENSE_WORDS = {
    "and", "the", "with", "for", "from", "charges", "charge", "fee", "fees",
    "expenses", "expense", "service", "services", "medical", "hospital",
}


def _normalized(value: str | None) -> str:
    return "".join(WORD_RE.findall((value or "").casefold()))


def _tokens(value: str | None) -> set[str]:
    return {
        token.casefold()
        for token in WORD_RE.findall(value or "")
        if len(token) > 2 and token.casefold() not in GENERIC_EXPENSE_WORDS
    }


def _matches_diagnosis(diagnosis: str | None, text: str) -> bool:
    diagnosis_tokens = _tokens(diagnosis)
    if not diagnosis_tokens:
        return False
    clause_tokens = _tokens(text)
    if {"dengue", "fever"}.issubset(diagnosis_tokens):
        return {"dengue", "fever"}.issubset(clause_tokens)
    return bool(diagnosis_tokens.issubset(clause_tokens))


def _is_positive_coverage(clause: PolicyClauseResponse) -> bool:
    return clause.category in {"coverage", "policy_clause", "waiting_period", "room_rent"} and bool(
        re.search(r"(?i)\b(?:cover(?:s|ed)?|coverage|payable|will\s+cover|shall\s+cover)\b", clause.exact_text)
    ) and not re.search(r"(?i)\b(not\s+covered|excluded|exclusion|will\s+not\s+cover)\b", clause.exact_text)


def _add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _waiting_end(policy_start: date, value: str | None) -> date | None:
    match = re.fullmatch(r"\s*(\d+)\s*(days?|months?|years?)\s*", value or "", re.IGNORECASE)
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2).casefold()
    if unit.startswith("day"):
        from datetime import timedelta

        return policy_start + timedelta(days=amount)
    if unit.startswith("month"):
        return _add_months(policy_start, amount)
    return _add_months(policy_start, amount * 12)


def _date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    for pattern in ("%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    return None


def _condition_for_diagnosis(
    diagnosis: str | None,
    clauses: list[PolicyClauseResponse],
    policy_start: date | None,
    admission: date | None,
    waiting_period: str | None,
    waiting_period_zero: bool,
) -> tuple[str, list[PolicyClauseResponse], str]:
    related = [clause for clause in clauses if _matches_diagnosis(diagnosis, clause.exact_text)]
    exclusions = [
        clause for clause in related
        if clause.category in {"exclusion", "pre_existing_disease"}
        and not re.search(
            r"(?i)\b(?:no\s+[\w -]*exclusion\s+applies|not\s+applicable|"
            r"expressly\s+exempt|do\s+not\s+fall\s+under|does\s+not\s+apply)\b",
            clause.exact_text,
        )
    ]
    if exclusions:
        return "excluded_indicated", exclusions, "The uploaded policy contains relevant exclusion wording."
    positive = [clause for clause in related if _is_positive_coverage(clause)]
    if not positive:
        return "unknown", related, "No explicit diagnosis-specific coverage wording was extracted."

    waiting_clauses = [
        clause for clause in clauses
        if clause.category == "waiting_period"
        and (_matches_diagnosis(diagnosis, clause.exact_text) or "initial" in clause.exact_text.casefold())
    ]
    if waiting_period_zero:
        return "covered_indicated", positive, "Explicit policy wording indicates no initial waiting period."
    if waiting_period is None and not waiting_clauses:
        return "waiting_period_unknown", positive, "Waiting-period terms were not established from the uploaded policy."
    if admission is None or policy_start is None:
        return "waiting_period_unknown", positive, "Policy start or hospitalization date is missing; waiting-period status cannot be checked."
    if waiting_period:
        end = _waiting_end(policy_start, waiting_period)
    elif waiting_clauses:
        duration_match = re.search(
            r"(?i)(\d+)\s*(days?|months?|years?)",
            " ".join(clause.exact_text for clause in waiting_clauses),
        )
        duration = f"{duration_match.group(1)} {duration_match.group(2)}" if duration_match else None
        end = _waiting_end(policy_start, duration)
    else:
        end = None
    if end is None:
        return "waiting_period_unknown", positive + waiting_clauses, "The waiting-period duration could not be calculated from the extracted wording."
    if admission < end:
        return "waiting_period_applies", positive + waiting_clauses, f"The extracted waiting period ends on {end.isoformat()}, after the hospitalization date."
    return "covered_indicated", positive + waiting_clauses, "The extracted waiting period is satisfied based on the supplied policy and hospitalization date."


def _expense_category_terms(line_category: str, description: str) -> set[str]:
    terms = set(CATEGORY_TERMS.get(line_category, set()))
    terms.update(_tokens(description))
    return terms


def _clause_applies_to_expense(clause: PolicyClauseResponse, terms: set[str]) -> bool:
    clause_terms = _tokens(clause.exact_text)
    return bool(terms.intersection(clause_terms))


def _expense_exclusion_applies(clause: PolicyClauseResponse, description: str) -> bool:
    clause_text = clause.exact_text.casefold()
    description_text = description.casefold()
    if "outpatient" in clause_text and not re.search(r"(?i)\b(?:outpatient|OPD)\b", description_text):
        return False
    if "unitemized" in clause_text and not re.search(
        r"(?i)\b(?:unitemized|miscellaneous|sundry)\b",
        description_text,
    ):
        return False
    concepts = (
        "admission kit", "registration", "medical record", "file processing",
        "toiletries", "diapers", "tissues", "personal hygiene", "attendant",
        "visitor meal", "extra bed", "telephone", "internet", "television",
        "administrative", "miscellaneous", "sundry", "non-medical", "cosmetic",
        "experimental", "self-inflicted", "substance abuse", "rest cure",
        "rehabilitation",
    )
    return any(concept in clause_text and concept in description_text for concept in concepts)


def _assess_expenses(
    bills: list[BillEvidenceResponse],
    clauses: list[PolicyClauseResponse],
    policy: PolicyDetailsResponse,
) -> list[ExpenseAssessmentResponse]:
    expenses = []
    for bill in bills:
        for line in bill.line_items:
            terms = _expense_category_terms(line.category, line.description)
            related = [
                clause for clause in clauses
                if _clause_applies_to_expense(clause, terms)
                and clause.category in {"coverage", "policy_clause", "exclusion", "sub_limit", "room_rent"}
                and not (
                    clause.category == "room_rent"
                    and line.category not in {"room_and_board", "nursing"}
                )
                and not (
                    clause.category == "room_rent"
                    and line.category == "nursing"
                    and "nursing" not in clause.exact_text.casefold()
                )
                and not (
                    clause.category == "exclusion"
                    and "outpatient" in clause.exact_text.casefold()
                    and not re.search(r"(?i)\b(?:outpatient|OPD)\b", line.description)
                )
            ]
            exclusions = [clause for clause in related if clause.category == "exclusion"]
            exclusions = [
                clause for clause in exclusions
                if _expense_exclusion_applies(clause, line.description)
            ]
            coverage = [clause for clause in related if _is_positive_coverage(clause)]
            unresolved_limits = [
                clause for clause in related
                if clause.category in {"sub_limit", "room_rent"}
                and not re.search(r"(?i)\b(?:none|no disease-specific|no sub-limit)\b", clause.exact_text)
                and not (clause.category == "room_rent" and policy.room_rent_limit_explicitly_unlimited)
                and not (clause.category == "room_rent" and line.category != "room_and_board")
                and not (
                    clause.category == "room_rent"
                    and policy.room_rent_limit is not None
                    and line.quantity is not None
                )
            ]
            references = [
                f"{clause.source.filename}, page {clause.source.page_number}"
                for clause in related
            ]
            if exclusions:
                status = "excluded"
                admissible = Decimal("0")
                explanation = "Matching exclusion wording was found; verify scope and applicability."
            elif unresolved_limits:
                status = "conditional"
                admissible = None
                explanation = "A matching policy limit or room-rent condition requires verification before admissibility can be calculated."
            elif line.category == "room_and_board" and not policy.room_rent_limit_explicitly_unlimited:
                if policy.room_rent_limit is not None and line.quantity is not None:
                    admissible = min(
                        line.amount,
                        policy.room_rent_limit * Decimal(str(line.quantity)),
                    )
                    status = "covered" if admissible == line.amount else "conditional"
                    explanation = (
                        f"Room rent is capped at INR {policy.room_rent_limit} per day for "
                        f"{line.quantity:g} billed days."
                    )
                else:
                    status = "conditional"
                    admissible = None
                    explanation = "Room-rent admissibility cannot be calculated without an explicit applicable limit and reliable per-day room details."
            elif coverage:
                status = "covered"
                admissible = line.amount
                explanation = "The uploaded policy contains matching coverage wording; limits and conditions still apply."
            else:
                status = "conditional"
                admissible = None
                explanation = "No explicit expense-specific coverage or exclusion was established; additional review is required."
            expenses.append(ExpenseAssessmentResponse(
                description=line.description,
                category=line.category,
                quantity=line.quantity,
                amount=line.amount,
                status=status,
                admissible_amount=admissible,
                source=line.source,
                sources=[line.source],
                policy_references=references,
                explanation=explanation,
            ))
        if bill.tax_amount is not None and bill.tax_amount > 0:
            line_total = sum((line.amount for line in bill.line_items), Decimal("0"))
            tax_is_separate = (
                bill.total_amount is not None
                and line_total + bill.tax_amount == bill.total_amount
                and line_total != bill.total_amount
            )
            if tax_is_separate:
                sources = bill.tax_sources or [
                    SourceReference(
                        filename=bill.filename,
                        page_number=1,
                        category="bill_tax",
                    )
                ]
                expenses.append(ExpenseAssessmentResponse(
                    description="Tax / GST",
                    category="tax",
                    amount=bill.tax_amount,
                    status="conditional",
                    source=sources[0],
                    sources=sources,
                    explanation="Tax was extracted separately; its policy admissibility requires verification.",
                ))
    return expenses


def build_insurance_assessment(
    *,
    policy_values: dict,
    medical_person: dict,
    policy_person: dict,
    diagnoses: list[tuple[str, SourceReference]],
    bills: list[BillEvidenceResponse],
    clauses: list[PolicyClauseResponse],
    policy_document_present: bool,
) -> InsuranceAssessmentResponse:
    if (
        policy_values.get("sum_insured") is not None
        and policy_values.get("previous_claims_utilized") is not None
    ):
        policy_values = {
            **policy_values,
            "available_sum_insured_before_claim": max(
                policy_values["sum_insured"] - policy_values["previous_claims_utilized"],
                Decimal("0"),
            ),
        }
    policy = PolicyDetailsResponse(**policy_values)
    selected_person = medical_person if medical_person.get("name") or medical_person.get("identifier") else policy_person
    patient = PersonDetailsResponse(**selected_person)
    policy_start = _date(policy.policy_start)
    policy_end = _date(policy.policy_end)
    bill_totals = [bill.total_amount for bill in bills]
    bill_total = bill_totals[0] if len(bill_totals) == 1 else None
    admissions = [_date(bill.admission_date) for bill in bills if bill.admission_date]
    admission = admissions[0] if len(admissions) == 1 else None
    diagnosis, diagnosis_source = diagnoses[0] if diagnoses else (None, None)
    admission_source = (
        bills[0].sources.get("admission_date")
        if len(bills) == 1 else None
    )

    if not policy_document_present:
        return InsuranceAssessmentResponse(
            status="no_policy_document_identified",
            policy_identified=False,
            patient=patient,
            policy=policy,
            diagnosis=diagnosis,
            diagnosis_coverage_status="unknown",
            policy_active_status="unknown",
            total_hospital_bill=bill_total,
            settlement_status="Pending verification",
            explanation="No readable insurance policy document was identified in this request.",
        )

    policy_identified = bool(
        policy.policy_number
        or policy.insurer
        or (policy.policy_start and policy.policy_end)
        or policy.sum_insured is not None
        or clauses
    )
    coverage_checks: list[CoverageCheckResponse] = []
    if policy.policy_number:
        coverage_checks.append(CoverageCheckResponse(check="Policy number", result=policy.policy_number, source=policy.sources.get("policy_number")))

    if policy_start and policy_end and admission:
        active = policy_start <= admission <= policy_end
        active_status = "active" if active else "inactive"
        coverage_checks.append(CoverageCheckResponse(
            check="Policy active during hospitalization",
            result="Yes" if active else "No",
            source=policy.sources.get("policy_start"),
            sources=[
                source
                for source in (policy.sources.get("policy_start"), admission_source)
                if source is not None
            ],
        ))
    else:
        active = None
        active_status = "unknown"
        coverage_checks.append(CoverageCheckResponse(
            check="Policy active during hospitalization",
            result="Unknown; policy period or admission date is missing",
        ))

    identity_comparisons = []
    if policy_person.get("name") and medical_person.get("name"):
        identity_comparisons.append(
            _normalized(policy_person["name"]) == _normalized(medical_person["name"])
        )
    if policy_person.get("identifier") and medical_person.get("identifier"):
        identity_comparisons.append(
            _normalized(policy_person["identifier"]) == _normalized(medical_person["identifier"])
        )
    identity_match = (
        False if False in identity_comparisons
        else True if identity_comparisons
        else None
    )
    coverage_checks.append(CoverageCheckResponse(
        check="Patient identity matches policy",
        result="Yes" if identity_match is True else "No" if identity_match is False else "Unknown; identity fields are incomplete",
        sources=[
            source
            for source in (
                policy_person.get("sources", {}).get("name"),
                policy_person.get("sources", {}).get("identifier"),
                medical_person.get("sources", {}).get("name"),
                medical_person.get("sources", {}).get("identifier"),
            )
            if source is not None
        ],
    ))

    diagnosis_status, diagnosis_clauses, diagnosis_explanation = _condition_for_diagnosis(
        diagnosis,
        clauses,
        policy_start,
        admission,
        policy.initial_waiting_period,
        policy.waiting_period_explicitly_zero,
    )
    coverage_checks.append(CoverageCheckResponse(
        check=f"{diagnosis or 'Diagnosis'} coverage",
        result=diagnosis_status.replace("_", " "),
        source=diagnosis_clauses[0].source if diagnosis_clauses else diagnosis_source,
        sources=[
            *[clause.source for clause in diagnosis_clauses],
            *([diagnosis_source] if diagnosis_source else []),
        ],
    ))
    has_waiting_clause = any(clause.category == "waiting_period" for clause in clauses)
    if policy.initial_waiting_period is not None or policy.waiting_period_explicitly_zero or has_waiting_clause:
        coverage_checks.append(CoverageCheckResponse(
            check="Applicable waiting period",
            result="Satisfied" if diagnosis_status == "covered_indicated" else "Applies" if diagnosis_status == "waiting_period_applies" else "Requires verification",
            source=policy.sources.get("initial_waiting_period"),
            sources=[
                source
                for source in (
                    policy.sources.get("initial_waiting_period"),
                    admission_source,
                    policy.sources.get("policy_start"),
                )
                if source is not None
            ],
        ))
    else:
        coverage_checks.append(CoverageCheckResponse(
            check="Initial waiting period",
            result="Not established from uploaded policy wording",
        ))
    if policy.copayment_percent is not None:
        coverage_checks.append(CoverageCheckResponse(
            check="Co-payment",
            result=f"{policy.copayment_percent}%",
            source=policy.sources.get("copayment_percent"),
        ))
    else:
        coverage_checks.append(CoverageCheckResponse(
            check="Co-payment",
            result="Not extracted; requires verification",
        ))
    if policy.deductible is not None:
        coverage_checks.append(CoverageCheckResponse(
            check="Deductible",
            result="Nil" if policy.deductible == 0 else str(policy.deductible),
            source=policy.sources.get("deductible"),
        ))
    else:
        coverage_checks.append(CoverageCheckResponse(
            check="Deductible",
            result="Not extracted; requires verification",
        ))
    coverage_checks.append(CoverageCheckResponse(
        check="Relevant exclusions",
        result="Relevant exclusion wording found" if diagnosis_status == "excluded_indicated" else "No matching exclusion extracted" if diagnosis_status == "covered_indicated" else "Requires verification",
        source=diagnosis_clauses[0].source if diagnosis_status == "excluded_indicated" and diagnosis_clauses else None,
    ))

    if policy.sum_insured is not None:
        coverage_checks.append(CoverageCheckResponse(
            check="Total sum insured",
            result=f"{policy.sum_insured}",
            source=policy.sources.get("sum_insured"),
        ))

    if policy.room_rent_limit is not None or policy.room_rent_limit_explicitly_unlimited:
        coverage_checks.append(CoverageCheckResponse(
            check="Room-rent limit",
            result=f"INR {policy.room_rent_limit}" if policy.room_rent_limit is not None else "Policy states no room-rent cap",
            source=policy.sources.get("room_rent_limit"),
        ))
    else:
        coverage_checks.append(CoverageCheckResponse(
            check="Room-rent limit",
            result="Not extracted; requires verification",
        ))
    expenses = _assess_expenses(bills, clauses, policy)
    covered_total = sum(
        (item.amount for item in expenses if item.status == "covered"),
        Decimal("0"),
    )
    excluded_total = sum(
        (item.amount for item in expenses if item.status == "excluded"),
        Decimal("0"),
    )
    conditional_total = sum(
        (item.amount for item in expenses if item.status in {"conditional", "requires_additional_evidence"}),
        Decimal("0"),
    )
    has_covered = any(item.status == "covered" for item in expenses)
    has_excluded = any(item.status == "excluded" for item in expenses)
    has_conditional = any(item.status in {"conditional", "requires_additional_evidence"} for item in expenses)
    admissible_amounts_known = bool(expenses) and all(
        item.admissible_amount is not None for item in expenses
    )
    admissible_total = (
        sum((item.admissible_amount for item in expenses), Decimal("0"))
        if admissible_amounts_known else covered_total if has_covered else None
    )
    copayment = None
    deductible_applied = None
    estimated_payable = None
    patient_responsibility = None
    remaining_sum_insured = None
    tax_unresolved = any(bill.tax_amount is not None and bill.tax_amount > 0 for bill in bills)
    if expenses and not tax_unresolved and admissible_amounts_known:
        if policy.copayment_percent is not None and policy.deductible is not None and policy.sum_insured is not None:
            deductible_applied = min(policy.deductible, admissible_total or Decimal("0"))
            after_deductible = max((admissible_total or Decimal("0")) - deductible_applied, Decimal("0"))
            copayment = after_deductible * policy.copayment_percent / Decimal("100")
            available_limit = (
                policy.available_sum_insured_before_claim
                if policy.available_sum_insured_before_claim is not None
                else policy.sum_insured
            )
            estimated_payable = min(
                max(after_deductible - copayment, Decimal("0")),
                available_limit,
            )
            if (
                bill_total is not None
                and len(bills) == 1
                and bills[0].arithmetic_consistent is True
                and diagnosis_status == "covered_indicated"
                and active is True
                and identity_match is True
            ):
                patient_responsibility = max(bill_total - estimated_payable, Decimal("0"))
                if policy.available_sum_insured_before_claim is not None:
                    remaining_sum_insured = max(
                        policy.available_sum_insured_before_claim - estimated_payable,
                        Decimal("0"),
                    )
            else:
                estimated_payable = None
                copayment = None
                deductible_applied = None

    if not expenses:
        settlement_status = "Pending verification"
    elif estimated_payable is None:
        settlement_status = "Pending verification"
    else:
        settlement_status = "Illustrative estimate; human verification required"

    if not policy_identified:
        status = "no_policy_document_identified"
    elif identity_match is False or active is False or diagnosis_status == "excluded_indicated":
        status = "policy_identified_coverage_not_indicated"
    elif identity_match is True and active is True and diagnosis_status == "covered_indicated":
        status = "policy_identified_coverage_indicated"
    else:
        status = "policy_identified_additional_verification_required"

    explanation = diagnosis_explanation
    if status == "policy_identified_coverage_indicated":
        explanation = "The supplied documents indicate an identifiable policy active during hospitalization and diagnosis-specific coverage. This is not an approval or settlement decision."
    elif status == "policy_identified_coverage_not_indicated":
        explanation = "The supplied documents show an identity mismatch, inactive policy period, or relevant exclusion. Human review is required; this is not a final claim decision."
    elif status == "no_policy_document_identified":
        explanation = "The uploaded documents did not establish an identifiable insurance policy."
    else:
        explanation = f"{diagnosis_explanation} Other policy conditions or identity/date information remain unverified."

    return InsuranceAssessmentResponse(
        status=status,
        policy_identified=policy_identified,
        patient=patient,
        policy=policy,
        diagnosis=diagnosis,
        diagnosis_coverage_status=diagnosis_status,
        policy_active_status=active_status,
        coverage_checks=coverage_checks,
        expenses=expenses,
        total_hospital_bill=bill_total,
        admissible_expenses=admissible_total,
        excluded_expenses=excluded_total if has_excluded else None,
        conditional_expenses=conditional_total if has_conditional else None,
        copayment_deduction=copayment,
        deductible_applied=deductible_applied,
        estimated_insurer_payable=estimated_payable,
        patient_responsibility=patient_responsibility,
        remaining_sum_insured=remaining_sum_insured,
        settlement_status=settlement_status,
        explanation=explanation,
    )
