import re
from datetime import date, datetime

from pydantic import BaseModel, Field


class PolicyClauseExtract(BaseModel):
    page_number: int = Field(ge=1)
    clause_identifier: str | None = None
    section_heading: str | None = None
    exact_text: str = Field(min_length=1)
    category: str
    requires_human_review: bool = False
    ambiguity: str | None = None


NUMBERED_HEADING = re.compile(
    r"(?im)^\s*(?:clause\s+)?(?P<identifier>(?:chapter\s+)?[A-Z]?\d+(?:\.\d+)*(?:[a-z])?)"
    r"\s*(?:[.):-])?\s+(?P<heading>[A-Za-z][^\n]{1,120})\s*$"
)
SEMANTIC_HEADING = re.compile(
    r"(?im)^\s*(?P<heading>(?:coverage|exclusions?|waiting period|pre-existing disease|"
    r"sub[- ]limits?|co[- ]?payment|deductibles?|room rent|policy period|policy dates)"
    r"[^\n]{0,100})\s*$"
)


def _category(text: str) -> str:
    value = text.lower()
    if "waiting period" in value or "waiting-period" in value:
        return "waiting_period"
    if "pre-existing" in value or "pre existing" in value:
        return "pre_existing_disease"
    negated_exclusion = re.search(
        r"\b(?:no|not|does not|do not|without)\b[^.\n]{0,50}\bexclusion\b",
        value,
    )
    if not negated_exclusion and re.search(r"\b(exclusion|excluded|not covered|will not cover)\b", value):
        return "exclusion"
    if re.search(r"\b(sub.limit|limit of|maximum payable|capped at)\b", value):
        return "sub_limit"
    if re.search(r"\b(co.payment|copayment|co-pay)\b", value):
        return "copayment"
    if "deductible" in value:
        return "deductible"
    if "room rent" in value or "room charge" in value:
        return "room_rent"
    if re.search(r"\b(policy period|effective date|valid from|commencement date)\b", value):
        return "effective_dates"
    if re.search(r"\b(cover(?:s|ed)?|coverage|benefit|payable)\b", value):
        return "coverage"
    return "policy_clause"


def extract_policy_clauses(pages: list[dict]) -> list[dict]:
    clauses = []
    for page in pages:
        page_text = page["text"]
        matches_by_start = {
            match.start(): match
            for match in NUMBERED_HEADING.finditer(page_text)
        }
        for match in SEMANTIC_HEADING.finditer(page_text):
            matches_by_start.setdefault(match.start(), match)
        matches = [matches_by_start[start] for start in sorted(matches_by_start)]
        for index, match in enumerate(matches):
            start = match.start()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(page_text)
            exact = page_text[start:end].strip()
            if not exact:
                continue
            heading = match.groupdict().get("heading", "").strip()
            category = _category(f"{heading}\n{exact}")
            incomplete = (
                len(exact) < 35
                or bool(re.search(r"(?i)\b(and|or|subject to|including|except)\s*$", exact))
                or bool(re.search(r"(?i)\b(may|subject to|unless|as applicable)\b", exact))
            )
            parsed = PolicyClauseExtract(
                page_number=page["page_number"],
                clause_identifier=match.groupdict().get("identifier"),
                section_heading=heading or None,
                exact_text=exact,
                category=category,
                requires_human_review=incomplete,
                ambiguity="Clause appears incomplete or unusually short." if incomplete else None,
            )
            clauses.append(parsed.model_dump())
        known_texts = {
            (clause["page_number"], clause["exact_text"].casefold())
            for clause in clauses
        }
        for raw_line in page_text.splitlines():
            exact = raw_line.strip()
            clause_key = (page["page_number"], exact.casefold())
            if not exact or clause_key in known_texts:
                continue
            if not re.search(
                r"(?i)\b(cover(?:s|ed)?|coverage|payable|excluded|exclusion|waiting period|"
                r"co[- ]?payment|deductible|room rent|sub[- ]?limit|sum insured)\b",
                exact,
            ):
                continue
            category = _category(exact)
            ambiguous = len(exact) < 20 or bool(
                re.search(r"(?i)\b(may|subject to|unless|as applicable)\b", exact)
            )
            clauses.append(PolicyClauseExtract(
                page_number=page["page_number"],
                exact_text=exact,
                category=category,
                requires_human_review=ambiguous,
                ambiguity="Clause appears incomplete or conditional." if ambiguous else None,
            ).model_dump())
            known_texts.add(clause_key)
    return clauses


POLICY_PERIOD_RE = re.compile(
    r"(?i)(?:policy\s+(?:period|term)|coverage\s+period|valid(?:ity)?|effective)"
    r"[^\n:]{0,40}[:\-]?\s*(?:from\s+)?"
    r"(?P<start>\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})"
    r"\s*(?:to|through|until|[-–])\s*"
    r"(?P<end>\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})"
)


def _parse_policy_date(value: str) -> date | None:
    for pattern in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%m/%d/%Y",
        "%d %b %Y",
        "%d %B %Y",
    ):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    return None


def extract_policy_period(pages: list[dict]) -> tuple[date | None, date | None]:
    for page in pages:
        match = POLICY_PERIOD_RE.search(page["text"])
        if match:
            start = _parse_policy_date(match.group("start"))
            end = _parse_policy_date(match.group("end"))
            if start and end and end >= start:
                return start, end
    return None, None
