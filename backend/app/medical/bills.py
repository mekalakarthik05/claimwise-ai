import re
from decimal import Decimal

from pydantic import BaseModel, Field


class BillLine(BaseModel):
    description: str = Field(min_length=2)
    quantity: float | None = None
    amount: Decimal = Field(ge=0)
    category: str
    page_number: int = Field(ge=1)


class BillExtraction(BaseModel):
    hospital_name: str | None = None
    bill_number: str | None = None
    bill_date: str | None = None
    admission_date: str | None = None
    discharge_date: str | None = None
    total_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    tax_page_numbers: list[int] = Field(default_factory=list)
    field_page_numbers: dict[str, int] = Field(default_factory=dict)
    line_items: list[BillLine] = Field(default_factory=list)
    arithmetic_consistent: bool | None = None
    validation_message: str | None = None


MONEY = r"(?:₹|Rs\.?|INR)?\s*([0-9][0-9,]*(?:\.\d{1,2})?)"
TOTAL_RE = re.compile(
    rf"(?i)\b(?:grand\s+total|net\s+total|total\s+bill\s+amount|total\s+amount|bill\s+total|total)\b\s*[:\-]?\s*{MONEY}"
)
TAX_RE = re.compile(
    rf"(?i)\b(?:GST|tax|CGST|SGST|IGST)\b"
    rf"(?:\s*\d+(?:\.\d+)?\s*%)?[^0-9\n]*{MONEY}"
)
AMOUNT_TOKEN_RE = re.compile(rf"(?:₹|Rs\.?|INR)?\s*[0-9][0-9,]*(?:\.\d{{1,2}})?")
DATE_TOKEN_RE = re.compile(
    r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|"
    r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4})\b",
    re.IGNORECASE,
)
NON_EXPENSE_METADATA = re.compile(
    r"(?i)\b(?:GSTIN|GST\s+IN|PAN|CIN|invoice|bill\s*(?:no|number|#)|"
    r"patient\s*(?:id|no|number)|member\s*id|UHID|registration\s*(?:no|number)|"
    r"admission\s*(?:no|number)|discharge\s*(?:no|number)|plot\s*(?:no|number)|"
    r"address|pin\s*code|postal\s*code|phone|mobile|contact|email|website|"
    r"date\s+of\s+(?:birth|issue)|subtotal|discount|balance|paid|advance)\b"
)
EXPENSE_DESCRIPTION = re.compile(
    r"(?i)\b(?:room|bed|ward|accommodation|lodging|ICU|nursing|consultation|"
    r"doctor|physician|professional\s+fees?|medicine|medicines|pharmacy|drug|"
    r"laboratory|lab|test|pathology|diagnostic|investigation|radiology|x[- ]?ray|"
    r"scan|surgery|procedure|operation|injection|infusion|consumables?|"
    r"medical\s+suppl(?:y|ies)|ambulance|emergency|hospitalization|treatment|oxygen)\b"
)


def _decimal(value: str) -> Decimal:
    normalized = re.sub(r"(?i)(?:₹|Rs\.?|INR)\s*", "", value)
    return Decimal(normalized.replace(",", "").strip())


def _category(description: str) -> str:
    value = description.lower()
    for pattern, category in (
        (r"\b(?:room|bed|ward|accommodation)\b", "room_and_board"),
        (r"\b(?:doctor|consult(?:ation)?|physician)\b", "professional_fees"),
        (r"\b(?:medicine|medicines|pharmacy|drug|medication|fluid|fluids)\b", "medication"),
        (r"\b(?:lab|laboratory|test|pathology|diagnostic|diagnostics|investigation)\b", "diagnostics"),
        (r"\b(?:surgery|procedure|procedures|operation|cannulation|infusion)\b", "procedure"),
        (r"\bnursing\b", "nursing"),
        (r"\b(?:tax|gst)\b", "tax"),
    ):
        if re.search(pattern, value):
            return category
    return "uncategorized"


TABLE_ROW_CATEGORIES = {
    "doctor", "diagnostic", "diagnostics", "laboratory", "nursing",
    "other", "pharmacy", "procedure", "procedures", "room",
}


def _coordinate_line_items(page: dict, *, continue_table: bool = False) -> list[BillLine]:
    spans = page.get("coordinates", [])
    description_headers = [
        span["y"] for span in spans
        if 150 <= span["x"] < 300 and re.search(r"(?i)^description$", span["text"].strip())
    ]
    if not description_headers and not continue_table:
        return []
    header_y = min(description_headers) if description_headers else 0
    table_end_y = min(
        (
            span["y"] for span in spans
            if span["y"] > header_y
            and re.search(r"(?i)^billing summary", span["text"].strip())
        ),
        default=float("inf"),
    )
    starts = [
        span for span in spans
        if span["y"] > header_y
        and span["y"] < table_end_y
        and span["x"] < 110
        and span["text"].strip().casefold().split()[0].rstrip(":") in TABLE_ROW_CATEGORIES
    ]
    starts.sort(key=lambda span: span["y"])
    extracted = []
    for index, start in enumerate(starts):
        row_y = start["y"]
        end_y = starts[index + 1]["y"] if index + 1 < len(starts) else table_end_y
        row_spans = [
            span for span in spans
            if row_y - 1 <= span["y"] < end_y - 1
        ]
        description_spans = [
            span for span in row_spans
            if 155 <= span["x"] < 300
        ]
        description = " ".join(
            span["text"].strip()
            for span in sorted(description_spans, key=lambda span: (span["y"], span["x"]))
            if span["text"].strip()
        )
        total_spans = [
            span for span in spans
            if abs(span["y"] - row_y) <= 2 and span["x"] >= 500
        ]
        quantity_spans = [
            span for span in spans
            if abs(span["y"] - row_y) <= 2 and 390 <= span["x"] < 435
        ]
        if not description or not total_spans:
            continue
        amount_match = AMOUNT_TOKEN_RE.search(total_spans[-1]["text"])
        if not amount_match:
            continue
        quantity_match = AMOUNT_TOKEN_RE.search(quantity_spans[0]["text"]) if quantity_spans else None
        quantity = _decimal(quantity_match.group(0)) if quantity_match else None
        category = start["text"].strip()
        extracted.append(BillLine(
            description=f"{category}: {description}",
            quantity=float(quantity) if quantity is not None else None,
            amount=_decimal(amount_match.group(0).replace("Rs", "").replace("INR", "").replace("₹", "").strip()),
            category=_category(f"{category} {description}"),
            page_number=page["page_number"],
        ))
    return extracted


def extract_hospital_bill(pages: list[dict]) -> BillExtraction:
    lines: list[BillLine] = []
    coordinate_lines = []
    table_active = False
    for page in pages:
        if re.search(r"(?i)itemized\s+hospital\s+expense\s+breakdown", page.get("text", "")):
            table_active = True
        if table_active:
            coordinate_lines.extend(_coordinate_line_items(page, continue_table=True))
    totals: list[Decimal] = []
    taxes: list[tuple[Decimal, int]] = []
    hospital_name = None
    bill_number = None
    bill_date = None
    admission_date = None
    discharge_date = None
    field_page_numbers: dict[str, int] = {}

    for page in pages:
        page_lines = page["text"].splitlines()
        for line_index, raw_line in enumerate(page_lines):
            line = " ".join(raw_line.split())
            if not line:
                continue
            if hospital_name is None and re.search(r"(?i)\b(hospital|clinic|medical center)\b", line):
                hospital_name = line[:255]
                field_page_numbers["hospital_name"] = page["page_number"]
            bill_match = re.search(r"(?i)\b(?:bill|invoice)\s*(?:no|number|#)\s*[:\-]?\s*([A-Z0-9/-]+)", line)
            if not bill_match and re.search(r"(?i)\b(?:bill|invoice)\s*(?:no|number|#)\s*$", line):
                next_line = page_lines[line_index + 1].strip() if line_index + 1 < len(page_lines) else ""
                bill_match = re.match(r"([A-Z0-9/-]+)", next_line, re.IGNORECASE)
            if bill_match:
                bill_number = bill_match.group(1)
                field_page_numbers["bill_number"] = page["page_number"]
            date_match = DATE_TOKEN_RE.search(line)
            next_line = page_lines[line_index + 1].strip() if line_index + 1 < len(page_lines) else ""
            if not date_match:
                date_match = DATE_TOKEN_RE.search(next_line)
            if date_match and re.search(r"(?i)\b(?:bill|invoice)\s+date\b", line):
                bill_date = date_match.group(0)
                field_page_numbers["bill_date"] = page["page_number"]
            if date_match and re.search(r"(?i)\badmission\b", line):
                admission_date = date_match.group(0)
                field_page_numbers["admission_date"] = page["page_number"]
            if date_match and re.search(r"(?i)\bdischarge\b", line):
                discharge_date = date_match.group(0)
                field_page_numbers["discharge_date"] = page["page_number"]

            if re.search(r"(?i)\b(?:bill|invoice)\s*(?:no|number|#)\b|\b(?:bill|invoice)\s+date\b|\b(?:admission|discharge)\s+date\b", line):
                continue
            if NON_EXPENSE_METADATA.search(line):
                continue
            total_match = TOTAL_RE.search(line)
            if not total_match and re.search(r"(?i)\b(?:grand\s+total|net\s+total|total\s+bill\s+amount|total\s+amount|bill\s+total)\b", line):
                next_total = AMOUNT_TOKEN_RE.search(next_line)
                if next_total:
                    total_match = next_total
            if total_match:
                totals.append(_decimal(total_match.group(1) if total_match.lastindex else total_match.group(0)))
                field_page_numbers["total_amount"] = page["page_number"]
                continue
            tax_match = TAX_RE.search(line)
            if tax_match:
                taxes.append((_decimal(tax_match.group(1)), page["page_number"]))
                continue
            if re.search(r"(?i)\b(subtotal|discount|balance|paid|advance)\b", line):
                continue
            amounts = list(AMOUNT_TOKEN_RE.finditer(line))
            if not amounts:
                continue
            last_amount = amounts[-1]
            quantity = None
            description_end = last_amount.start()
            if len(amounts) > 2:
                qty_candidate = line[amounts[-3].start():amounts[-3].end()]
                try:
                    quantity_decimal = _decimal(qty_candidate)
                except Exception:
                    quantity_decimal = Decimal("1001")
                if quantity_decimal <= 1000:
                    quantity = float(quantity_decimal)
                    description_end = amounts[-3].start()
            elif len(amounts) == 2:
                qty_candidate = line[amounts[-2].start():amounts[-2].end()]
                try:
                    quantity_decimal = _decimal(qty_candidate)
                except Exception:
                    quantity_decimal = Decimal("1001")
                if quantity_decimal <= 1000:
                    quantity = float(quantity_decimal)
                    description_end = amounts[-2].start()
            description = line[:description_end].strip(" :-")
            if (
                len(description) < 2
                or re.search(r"(?i)\b(total|tax|gst)\b", description)
                or not EXPENSE_DESCRIPTION.search(description)
            ):
                continue
            lines.append(BillLine(
                description=description,
                quantity=quantity,
                amount=_decimal(last_amount.group(0).replace("Rs", "").replace("INR", "").replace("₹", "").strip()),
                category=_category(description),
                page_number=page["page_number"],
            ))

    if coordinate_lines:
        lines = coordinate_lines
    total = totals[-1] if totals else None
    tax = sum((amount for amount, _page in taxes), Decimal("0")) if taxes else None
    tax_pages = sorted({page_number for _amount, page_number in taxes})
    consistent = None
    message = None
    if total is not None and lines:
        line_sum = sum((item.amount for item in lines), Decimal("0"))
        consistent = line_sum == total or (tax is not None and line_sum + tax == total)
        if not consistent:
            message = f"Extracted line-item sum {line_sum} does not reconcile with total {total}; human review required."
    elif total is None:
        message = "Bill total was not found; no total has been inferred."
    return BillExtraction(
        hospital_name=hospital_name,
        bill_number=bill_number,
        bill_date=bill_date,
        admission_date=admission_date,
        discharge_date=discharge_date,
        total_amount=total,
        tax_amount=tax,
        tax_page_numbers=tax_pages,
        field_page_numbers=field_page_numbers,
        line_items=lines,
        arithmetic_consistent=consistent,
        validation_message=message,
    )
