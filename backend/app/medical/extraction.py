import re
from typing import Literal

from pydantic import BaseModel, Field

from ..config import settings

class MedicalFinding(BaseModel):
    category: Literal["diagnosis", "procedure", "medication", "clinical_finding", "date"]
    finding: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    source_category: Literal["doctor_documented", "document_extracted"]


class LabResultExtract(BaseModel):
    test_name: str = Field(min_length=1)
    measured_value: str = Field(min_length=1)
    unit: str | None = None
    reference_range: str | None = None
    test_date: str | None = None
    page_number: int = Field(ge=1)
    source_category: Literal["lab_measured"] = "lab_measured"


class DocumentExtractionError(RuntimeError):
    pass


def _ocr_image(image):
    try:
        import pytesseract
        from pytesseract import Output
    except ImportError as exc:
        raise DocumentExtractionError("OCR dependency missing: install pytesseract and the Tesseract OCR engine") from exc
    configured_executable = settings.tesseract_cmd
    if configured_executable:
        pytesseract.pytesseract.tesseract_cmd = configured_executable
    try:
        data = pytesseract.image_to_data(image, output_type=Output.DICT)
    except Exception as exc:
        raise DocumentExtractionError(
            "OCR failed. Verify the Tesseract OCR engine is installed and the document image is readable."
        ) from exc
    words = []
    coordinates = []
    confidences = []
    for index, word in enumerate(data.get("text", [])):
        word = word.strip()
        try:
            confidence = float(data["conf"][index])
        except (ValueError, KeyError, IndexError):
            confidence = -1
        if not word or confidence < 0:
            continue
        words.append(word)
        confidences.append(confidence)
        coordinates.append({
            "text": word,
            "x": int(data["left"][index]),
            "y": int(data["top"][index]),
            "width": int(data["width"][index]),
            "height": int(data["height"][index]),
            "confidence": confidence,
        })
    mean_confidence = (
        sum(confidences) / len(confidences) / 100
        if confidences else None
    )
    return " ".join(words).strip(), coordinates, mean_confidence


def extract_pdf_pages(pdf_bytes: bytes) -> list[dict]:
    try:
        import fitz
        from PIL import Image
    except ImportError as exc:
        raise DocumentExtractionError("PDF extraction dependencies are unavailable") from exc
    try:
        pdf = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise DocumentExtractionError("Malformed or unreadable PDF document") from exc
    if pdf.is_encrypted:
        pdf.close()
        raise DocumentExtractionError("Password-protected PDF files are not supported")
    pages = []
    with pdf:
        for page_number, page in enumerate(pdf, 1):
            text = page.get_text("text").strip()
            coordinates = []
            confidence = None
            extraction_error = None
            has_embedded_images = bool(page.get_images(full=True))
            if has_embedded_images and len(text) < 80:
                ocr_text = ""
                try:
                    if page.rect.width * page.rect.height * 4 > 40_000_000:
                        raise DocumentExtractionError(f"PDF page {page_number} exceeds the OCR pixel limit")
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                    ocr_text, coordinates, confidence = _ocr_image(image)
                except DocumentExtractionError as exc:
                    extraction_error = f"OCR failed on PDF page {page_number}: {exc}"
                except Exception as exc:
                    extraction_error = f"OCR failed on PDF page {page_number}"
                if ocr_text:
                    text = "\n".join(part for part in (text, ocr_text) if part)
                elif not extraction_error:
                    extraction_error = f"OCR found no readable text on PDF page {page_number}"
            elif text:
                layout = page.get_text("dict")
                for block in layout.get("blocks", []):
                    for line in block.get("lines", []):
                        for span in line.get("spans", []):
                            if span.get("text", "").strip():
                                x0, y0, x1, y1 = span["bbox"]
                                coordinates.append({
                                    "text": span["text"],
                                    "x": x0,
                                    "y": y0,
                                    "width": x1 - x0,
                                    "height": y1 - y0,
                                    "confidence": None,
                                })
            elif not extraction_error:
                extraction_error = f"No extractable text or OCR image on PDF page {page_number}"
            pages.append({
                "page_number": page_number,
                "text": text,
                "coordinates": coordinates,
                "extraction_method": "ocr_failed" if extraction_error else "ocr" if coordinates else "pdf_text",
                "confidence": confidence,
                "extraction_error": extraction_error,
            })
    return pages


def extract_image_page(image_bytes: bytes) -> list[dict]:
    try:
        from PIL import Image, ImageOps, ImageSequence
        import io
        source = Image.open(io.BytesIO(image_bytes))
    except Exception as exc:
        raise DocumentExtractionError("Malformed or unsupported image document") from exc
    pages = []
    for page_number, frame in enumerate(ImageSequence.Iterator(source), 1):
        if frame.width * frame.height > 40_000_000:
            pages.append({
                "page_number": page_number,
                "text": "",
                "coordinates": [],
                "extraction_method": "ocr_failed",
                "confidence": None,
                "extraction_error": "Image frame exceeds the OCR pixel limit",
            })
            continue
        try:
            image = ImageOps.exif_transpose(frame).convert("RGB")
            text, coordinates, confidence = _ocr_image(image)
            error = None if text else f"OCR found no readable text on image page {page_number}"
        except DocumentExtractionError as exc:
            text, coordinates, confidence = "", [], None
            error = f"OCR failed on image page {page_number}: {exc}"
        pages.append({
            "page_number": page_number,
            "text": text,
            "coordinates": coordinates,
            "extraction_method": "ocr" if text else "ocr_failed",
            "confidence": confidence,
            "extraction_error": error,
        })
    return pages


def extract_document_pages(content: bytes, content_type: str) -> list[dict]:
    if content_type == "application/pdf":
        return extract_pdf_pages(content)
    if content_type in {"image/jpeg", "image/png", "image/tiff"}:
        return extract_image_page(content)
    if content_type == "text/plain":
        try:
            if content.startswith((b"\xff\xfe", b"\xfe\xff")):
                text = content.decode("utf-16").strip()
            else:
                try:
                    text = content.decode("utf-8-sig").strip()
                except UnicodeDecodeError:
                    text = content.decode("cp1252").strip()
        except UnicodeDecodeError as exc:
            raise DocumentExtractionError("Text document encoding is unsupported") from exc
        if not text:
            raise DocumentExtractionError("Text document is empty")
        return [{
            "page_number": 1,
            "text": text,
            "coordinates": [],
            "extraction_method": "text",
            "confidence": None,
            "extraction_error": None,
        }]
    raise DocumentExtractionError("Unsupported document format for text extraction")


def extract_page_text(pdf_bytes: bytes) -> list[dict]:
    return extract_pdf_pages(pdf_bytes)


DATE_RE = re.compile(
    r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|"
    r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4})\b",
    re.IGNORECASE,
)

FINDING_PATTERNS = {
    "diagnosis": r"(?i)\b(?:final(?:\s+confirmed)?\s+diagnosis|primary\s+diagnosis|diagnosis|diagnosed with)\s*[:\-]\s*(.+)",
    "procedure": r"(?i)\b(?:procedure|surgery|operation|treatment performed)\s*[:\-]\s*(.+)",
    "medication": r"(?i)\b(?:medication|medications|prescription|rx)\s*[:\-]\s*(.+)",
    "clinical_finding": r"(?i)\b(?:clinical finding|finding|impression|result)\s*[:\-]\s*(.+)",
}
FINDING_LABELS = {
    "diagnosis": re.compile(r"(?i)^\s*(?:final(?:\s+confirmed)?\s+diagnosis|primary\s+diagnosis|diagnosis)\s*$"),
    "procedure": re.compile(r"(?i)^\s*(?:procedure|surgery|operation|treatment performed)\s*$"),
    "medication": re.compile(r"(?i)^\s*(?:medication|medications|prescription|rx)\s*$"),
    "clinical_finding": re.compile(r"(?i)^\s*(?:clinical finding|finding|impression|result)\s*$"),
}

LAB_LINE = re.compile(
    r"^\s*(?P<name>[A-Za-z][A-Za-z0-9 /().+-]{1,60}?)\s*[:\-]?\s+"
    r"(?P<value>-?\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-zµμ/%^0-9.]+)?"
    r"(?:\s*(?:\(|\[)?\s*(?:reference(?:\s+range)?|ref\.?)?\s*[:=]?\s*"
    r"(?P<range>-?\d+(?:\.\d+)?\s*(?:-|to)\s*-?\d+(?:\.\d+)?[^)\]]*)\s*(?:\)|\])?)?\s*$",
    re.IGNORECASE,
)


def extract_documented_medical_findings(pages: list[dict]) -> list[dict]:
    findings: list[dict] = []
    for page in pages:
        lines = page["text"].splitlines()
        for line_index, line in enumerate(lines):
            line = line.strip()
            if not line:
                continue
            for category, pattern in FINDING_PATTERNS.items():
                match = re.search(pattern, line)
                finding = match.group(1).strip(" .;") if match else None
                if finding is None and FINDING_LABELS[category].match(line):
                    candidates = []
                    for candidate in lines[line_index + 1:line_index + 5]:
                        candidate = candidate.strip()
                        if not candidate:
                            continue
                        if re.match(r"(?i)^(?:A\d{2}(?:\.\d+)?|D\d{2}(?:\.\d+)?)(?:\s*/\s*[A-Z0-9.]+)*$", candidate):
                            break
                        if any(label.match(candidate) for label in FINDING_LABELS.values()):
                            break
                        candidates.append(candidate)
                        if candidate.endswith((")", ".", ";")):
                            break
                    if candidates:
                        finding = " ".join(candidates)
                if finding:
                    if category == "diagnosis":
                        finding = re.sub(r"\s*\([^)]*\)", "", finding).strip()
                    findings.append(MedicalFinding(
                        category=category,
                        finding=finding,
                        page_number=page["page_number"],
                        source_category="document_extracted",
                    ).model_dump())
            for match in DATE_RE.finditer(line):
                if re.search(r"(?i)\b(date|admission|discharge|report date|visit)\b", line):
                    findings.append(MedicalFinding(
                        category="date",
                        finding=match.group(0),
                        page_number=page["page_number"],
                        source_category="document_extracted",
                    ).model_dump())
    return findings


def extract_lab_results(pages: list[dict]) -> list[dict]:
    results = []
    for page in pages:
        date_match = DATE_RE.search(page["text"])
        date = date_match.group(0) if date_match else None
        for line in page["text"].splitlines():
            match = LAB_LINE.match(line.strip())
            if not match:
                continue
            name = match.group("name").strip(" :")
            if name.lower() in {"date", "page", "patient", "reference"}:
                continue
            results.append(LabResultExtract(
                test_name=name,
                measured_value=match.group("value"),
                unit=match.group("unit"),
                reference_range=match.group("range"),
                test_date=date,
                page_number=page["page_number"],
            ).model_dump())
    return results
