from datetime import datetime
from typing import Any


def calculate_policy_conditions(
    *,
    policy_start: datetime | None,
    policy_end: datetime | None,
    admission_date: datetime | None,
    amount: float | None,
    deductible: float | None,
    copayment_percent: float | None,
    sum_insured: float | None,
    sub_limit: float | None = None,
    sub_limit_required: bool = False,
    deductible_explicitly_zero: bool = False,
    copayment_explicitly_zero: bool = False,
    waiting_period_required: bool = False,
    waiting_period_end: datetime | None = None,
) -> dict[str, Any]:
    missing = []
    if policy_start is None:
        missing.append("Policy effective date")
    if policy_end is None:
        missing.append("Policy expiry date")
    if admission_date is None:
        missing.append("Admission date")
    if amount is None:
        missing.append("Expense amount")
    if deductible is None and not deductible_explicitly_zero:
        missing.append("Deductible or explicit no-deductible clause")
    if copayment_percent is None and not copayment_explicitly_zero:
        missing.append("Co-payment percentage or explicit no-co-payment clause")
    if sum_insured is None:
        missing.append("Applicable sum insured or remaining limit")
    if sub_limit_required and sub_limit is None:
        missing.append("Applicable expense sub-limit")
    if waiting_period_required and waiting_period_end is None:
        missing.append("Waiting-period duration or effective start date")
    if not missing:
        assert policy_start is not None and policy_end is not None and admission_date is not None and amount is not None
        elapsed_days = (admission_date - policy_start).days
        if admission_date < policy_start or admission_date > policy_end:
            return {
                "result": "outside_policy_period",
                "eligible_estimate": None,
                "policy_start": policy_start.isoformat(),
                "policy_end": policy_end.isoformat(),
                "admission_date": admission_date.isoformat(),
            }
        if waiting_period_required and waiting_period_end and admission_date < waiting_period_end:
            return {
                "result": "waiting_period_not_elapsed",
                "eligible_estimate": None,
                "waiting_period_end": waiting_period_end.isoformat(),
                "admission_date": admission_date.isoformat(),
            }
        base = amount
        deductible_applied = min(deductible if deductible is not None else 0, base)
        after_deductible = max(base - deductible_applied, 0)
        copayment_amount = after_deductible * ((copayment_percent if copayment_percent is not None else 0) / 100)
        eligible = max(after_deductible - copayment_amount, 0)
        if sum_insured is not None:
            eligible = min(eligible, sum_insured)
        if sub_limit is not None:
            eligible = min(eligible, sub_limit)
        return {
            "result": "calculated",
            "elapsed_policy_days": elapsed_days,
            "deductible_applied": round(deductible_applied, 2),
            "copayment_amount": round(copayment_amount, 2),
            "eligible_estimate": round(eligible, 2),
            "calculation": "amount - deductible, less co-payment, capped by available sum insured",
            "waiting_period_end": waiting_period_end.isoformat() if waiting_period_end else None,
        }
    return {
        "result": "insufficient_information",
        "missing": missing,
        "eligible_estimate": None,
    }
