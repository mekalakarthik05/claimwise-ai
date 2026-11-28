import re
from decimal import Decimal

from ..stateless_schemas import SourceReference
from .clauses import extract_policy_period


MONEY_PATTERN = r"(?:₹|Rs\.?|INR)?\s*([0-9][0-9,]*(?:\.\d{1,2})?)"
LABELS = {
    "patient_name": re.compile(
        r"(?i)^\s*(?:\d+(?:\.\d+)*\s+)?(?:patient\s+name|insured(?:\s+person)?\s+name|"
        r"policyholder\s+name|name\s+of\s+(?:the\s+)?insured|member\s+name)\s*[:\-]?\s*(.*?)\s*$"
    ),
    "patient_id": re.compile(
        r"(?i)^\s*(?:\d+(?:\.\d+)*\s+)?(?:patient\s+id(?:\s*\([^)]*\))?|member\s+id|"
        r"insured(?:\s+person)?\s+id|uhid)\s*[:#\-]?\s*([A-Z0-9/-]+)?\s*$"
    ),
    "insurer": re.compile(
        r"(?i)^\s*(?:\d+(?:\.\d+)*\s+)?(?:insurer|insurance\s+company|insurance\s+provider)\s*[:\-]?\s*(.*?)\s*$"
    ),
    "policy_number": re.compile(
        r"(?i)^\s*(?:\d+(?:\.\d+)*\s+)?(?:policy\s*(?:no|number|#)|policy\s+certificate\s+number)\s*[:#\-]?\s*([A-Z0-9/-]+)?\s*$"
    ),
    "policy_type": re.compile(
        r"(?i)^\s*(?:\d+(?:\.\d+)*\s+)?(?:policy\s+type|plan\s+type|product\s+type)\s*[:\-]?\s*(.*?)\s*$"
    ),
}


def _clean(value: str) -> str:
    return " ".join(value.strip(" \t:;,.|").split())


def _source(page: dict, category: str) -> SourceReference:
    return SourceReference(
        filename=page.get("filename", "document"),
        page_number=page["page_number"],
        category=category,
    )


def _labeled_value(pages: list[dict], field: str, *, continuation_lines: int = 2):
    pattern = LABELS[field]
    for page in pages:
        lines = page.get("text", "").splitlines()
        for index, line in enumerate(lines):
            match = pattern.match(line)
            if not match:
                continue
            value = match.group(1).strip() if match.lastindex else ""
            values = [value] if value else []
            if not value:
                for candidate in lines[index + 1:index + continuation_lines + 2]:
                    candidate = candidate.strip()
                    if (
                        not candidate
                        or re.match(r"(?i)^\d+(?:\.\d+)*\s+[A-Za-z]", candidate)
                        or any(label.match(candidate) for label in LABELS.values())
                    ):
                        break
                    if re.match(r"(?i)^(?:synthetic test document|page\s+\d+)", candidate):
                        break
                    values.append(candidate)
            joined = _clean(" ".join(values))
            if joined:
                joined = re.sub(r"\s*\((?:fictional|synthetic)\)\s*$", "", joined, flags=re.IGNORECASE)
                return joined, _source(page, f"policy_{field}" if field in {"insurer", "policy_number", "policy_type"} else f"patient_{field}")
    return None, None


def extract_person_details(pages: list[dict]) -> dict:
    result: dict = {"name": None, "identifier": None, "sources": {}}
    for field, key in (("patient_name", "name"), ("patient_id", "identifier")):
        value, source = _labeled_value(
            pages,
            field,
            continuation_lines=1 if key == "name" else 0,
        )
        if value:
            result[key] = value
            result["sources"][key] = source.model_copy(update={"category": f"patient_{key}"})
    return result


def _first_labeled_match(pages: list[dict], pattern: re.Pattern, field: str):
    for page in pages:
        for line in page.get("text", "").splitlines():
            match = pattern.search(line)
            if match:
                return match, _source(page, field)
    return None, None


def _money_value(value: str | None) -> Decimal | None:
    if not value:
        return None
    return Decimal(value.replace(",", ""))


def extract_structured_policy(pages: list[dict]) -> dict:
    output = {
        "insurer": None,
        "policy_number": None,
        "policy_type": None,
        "policy_start": None,
        "policy_end": None,
        "sum_insured": None,
        "previous_claims_utilized": None,
        "available_sum_insured_before_claim": None,
        "room_rent_limit": None,
        "room_rent_limit_explicitly_unlimited": False,
        "copayment_percent": None,
        "deductible": None,
        "initial_waiting_period": None,
        "deductible_explicitly_zero": False,
        "copayment_explicitly_zero": False,
        "waiting_period_explicitly_zero": False,
        "sources": {},
    }

    start, end = extract_policy_period(pages)
    if start and end:
        output["policy_start"] = start.isoformat()
        output["policy_end"] = end.isoformat()
        for page in pages:
            if re.search(r"(?i)\b(policy\s+(?:period|term)|coverage\s+period|valid(?:ity)?|effective)\b", page.get("text", "")):
                source = _source(page, "policy_period")
                output["sources"]["policy_start"] = source
                output["sources"]["policy_end"] = source
                break

    amount_patterns = {
        "sum_insured": re.compile(r"(?i)\b(?:total\s+)?sum\s+insured\b"),
        "room_rent_limit": re.compile(r"(?i)\broom\s+rent\s+limit\b"),
    }
    for field, pattern in amount_patterns.items():
        for page in pages:
            lines = page.get("text", "").splitlines()
            for index, line in enumerate(lines):
                match = pattern.search(line)
                if not match:
                    continue
                candidates = [line[match.end():], *lines[index + 1:index + 3]]
                amount = None
                for candidate in candidates:
                    amount_match = re.search(
                        rf"(?i)(?:INR|Rs\.?|₹)\s*([0-9][0-9,]*(?:\.\d{{1,2}})?)",
                        candidate,
                    )
                    if not amount_match:
                        amount_match = re.search(
                            r"(?<![\d.])([0-9][0-9,]*(?:\.\d{1,2})?)(?![\d.])",
                            candidate,
                        )
                    if amount_match:
                        amount = _money_value(amount_match.group(1))
                        break
                if amount is not None:
                    output[field] = amount
                    output["sources"][field] = _source(page, field)
                    break
            if output[field] is not None:
                break

    previous_utilization_pattern = re.compile(
        rf"(?i)\b(?:previous\s+claims\s+utilized|previously\s+utilized)\b"
        rf"[^\n₹\d]{{0,40}}{MONEY_PATTERN}"
    )
    match, source = _first_labeled_match(
        pages,
        previous_utilization_pattern,
        "previous_claims_utilized",
    )
    if match:
        output["previous_claims_utilized"] = _money_value(match.group(1))
        output["sources"]["previous_claims_utilized"] = source

    for page in pages:
        if re.search(
            r"(?i)\b(?:no\s+room\s+rent\s+limit|no\s+limit\s+on\s+room\s+rent|"
            r"room\s+rent\s+(?:is\s+)?unlimited|no\s+cap\s+on\s+room\s+rent)\b",
            page.get("text", ""),
        ):
            output["room_rent_limit_explicitly_unlimited"] = True
            output["sources"]["room_rent_limit"] = _source(page, "room_rent_limit")
            break

    copayment_pattern = re.compile(
        r"(?i)\b(?:co[- ]?payment|copayment|co[- ]?pay)\b\s*[:\-]?\s*"
        r"(?:is\s+)?(\d{1,3}(?:\.\d+)?)\s*%"
    )
    match, source = _first_labeled_match(pages, copayment_pattern, "copayment")
    if match:
        output["copayment_percent"] = Decimal(match.group(1))
        output["sources"]["copayment_percent"] = source
    else:
        for page in pages:
            text = page.get("text", "")
            if re.search(
                r"(?i)\b(?:no\s+co[- ]?payment|zero\s+co[- ]?payment|"
                r"co[- ]?payment\s*[:\-]?\s*(?:is\s+)?(?:nil|none|zero))\b",
                text,
            ):
                output["copayment_percent"] = Decimal("0")
                output["copayment_explicitly_zero"] = True
                output["sources"]["copayment_percent"] = _source(page, "copayment")
                break

    deductible_pattern = re.compile(rf"(?i)\bdeductible\b[^\n₹\d]{{0,30}}{MONEY_PATTERN}")
    match, source = _first_labeled_match(pages, deductible_pattern, "deductible")
    if match:
        output["deductible"] = _money_value(match.group(1))
        output["sources"]["deductible"] = source
    else:
        for page in pages:
            if re.search(
                r"(?i)\b(?:no\s+deductible|deductible\s*[:\-]?\s*(?:is\s+)?(?:nil|none|zero)|nil\s+deductible)\b",
                page.get("text", ""),
            ):
                output["deductible"] = Decimal("0")
                output["deductible_explicitly_zero"] = True
                output["sources"]["deductible"] = _source(page, "deductible")
                break

    for page in pages:
        text = re.sub(r"\s+", " ", page.get("text", ""))
        initial = re.search(r"(?i)\binitial\s+waiting\s+period\b[^.]{0,100}", text)
        if initial:
            clause = initial.group(0).strip()
            duration = re.search(r"(?i)(\d+)\s*(days?|months?|years?)", clause)
            if duration:
                output["initial_waiting_period"] = f"{duration.group(1)} {duration.group(2).lower()}"
            elif re.search(r"(?i)\b(?:not\s+applicable|waived|no\s+waiting|nil|zero)\b", clause):
                output["initial_waiting_period"] = "0 days"
                output["waiting_period_explicitly_zero"] = True
            output["sources"]["initial_waiting_period"] = _source(page, "waiting_period")
            break
    for field in ("insurer", "policy_number", "policy_type"):
        value, source = _labeled_value(pages, field)
        if value:
            output[field] = value
            output["sources"][field] = source
    return output
