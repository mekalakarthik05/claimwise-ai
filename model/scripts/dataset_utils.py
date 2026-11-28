"""Shared, dependency-free dataset schema and JSONL helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable


REQUIRED_FIELDS = {
    "id",
    "group_id",
    "document_id",
    "task",
    "instruction",
    "input",
    "output",
    "provenance",
}
PROVENANCE_FIELDS = {
    "source",
    "generator",
    "generator_version",
    "seed",
    "scenario",
    "no_real_data",
}
ALLOWED_TASKS = {
    "medical_diagnosis_extraction",
    "laboratory_result_extraction",
    "hospital_bill_understanding",
    "policy_clause_interpretation",
    "evidence_policy_matching",
    "missing_information_detection",
    "contradictory_evidence_identification",
    "structured_assessment_explanation",
}
MAX_INPUT_CHARS = 20_000
MAX_OUTPUT_CHARS = 20_000


def _check_keys(value: Any, required: set[str], context: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{context} must be an object")
    missing, extra = required - value.keys(), value.keys() - required
    if missing or extra:
        raise ValueError(
            f"{context} has invalid fields; missing {sorted(missing)}, unexpected {sorted(extra)}"
        )
    return value


def _string(value: Any, context: str, *, non_empty: bool = True) -> None:
    if not isinstance(value, str) or (non_empty and not value.strip()):
        raise ValueError(f"{context} must be {'a non-empty' if non_empty else 'a'} string")


def _string_list(value: Any, context: str) -> None:
    if not isinstance(value, list):
        raise ValueError(f"{context} must be an array")
    for index, item in enumerate(value):
        _string(item, f"{context}[{index}]", non_empty=False)


def _source(value: Any, context: str) -> None:
    source = _check_keys(value, {"source_document", "source_page"}, context)
    _string(source["source_document"], f"{context}.source_document")
    if isinstance(source["source_page"], bool) or not isinstance(source["source_page"], int) or source["source_page"] < 1:
        raise ValueError(f"{context}.source_page must be a positive integer")


def validate_task_output(task: str, output: Any) -> None:
    common = {"document_type", "abstained", "uncertainties"}
    if task not in ALLOWED_TASKS:
        raise ValueError(f"unsupported task: {task}")
    if not isinstance(output, dict):
        raise ValueError("output must be an object")
    if len(json.dumps(output, ensure_ascii=False)) > MAX_OUTPUT_CHARS:
        raise ValueError(f"output exceeds {MAX_OUTPUT_CHARS} characters")
    _string(output.get("document_type"), "output.document_type")
    if not isinstance(output.get("abstained"), bool):
        raise ValueError("output.abstained must be a boolean")
    _string_list(output.get("uncertainties"), "output.uncertainties")

    def rows(field: str) -> list:
        result = output.get(field)
        if not isinstance(result, list):
            raise ValueError(f"output.{field} must be an array")
        return result

    if task == "medical_diagnosis_extraction":
        _check_keys(output, common | {"findings"}, "output")
        for index, item in enumerate(rows("findings")):
            row = _check_keys(item, {"finding", "source_document", "source_page", "provenance", "uncertainty", "supporting_text"}, f"output.findings[{index}]")
            for field in ("finding", "source_document", "supporting_text"):
                _string(row[field], f"output.findings[{index}].{field}")
            _string(row["uncertainty"], f"output.findings[{index}].uncertainty", non_empty=False)
            _source({"source_document": row["source_document"], "source_page": row["source_page"]}, f"output.findings[{index}]")
            if row["provenance"] != "document_extracted":
                raise ValueError("medical finding provenance must be document_extracted")
    elif task == "laboratory_result_extraction":
        _check_keys(output, common | {"results"}, "output")
        for index, item in enumerate(rows("results")):
            row = _check_keys(item, {"test_name", "measured_value", "unit", "source_document", "source_page", "provenance", "uncertainty", "supporting_text"}, f"output.results[{index}]")
            for field in ("test_name", "measured_value", "source_document", "supporting_text"):
                _string(row[field], f"output.results[{index}].{field}")
            if row["unit"] is not None:
                _string(row["unit"], f"output.results[{index}].unit")
            _string(row["uncertainty"], f"output.results[{index}].uncertainty", non_empty=False)
            _source({"source_document": row["source_document"], "source_page": row["source_page"]}, f"output.results[{index}]")
            if row["provenance"] != "document_extracted":
                raise ValueError("lab result provenance must be document_extracted")
    elif task == "hospital_bill_understanding":
        _check_keys(output, common | {
            "source_document",
            "invoice_number",
            "hospital_name",
            "patient_name",
            "admission_date",
            "discharge_date",
            "line_items",
            "total_amount",
        }, "output")
        _string(output["source_document"], "output.source_document")
        for field in ("invoice_number", "hospital_name", "patient_name", "admission_date", "discharge_date"):
            if output[field] is not None:
                _string(output[field], f"output.{field}")
        for field in ("total_amount",):
            amount = output[field]
            if amount is not None and (isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount < 0):
                raise ValueError(f"output.{field} must be a non-negative number or null")
        for index, item in enumerate(rows("line_items")):
            row = _check_keys(item, {"description", "quantity", "amount", "source_page", "supporting_text"}, f"output.line_items[{index}]")
            _string(row["description"], f"output.line_items[{index}].description")
            _string(row["supporting_text"], f"output.line_items[{index}].supporting_text")
            for field in ("quantity", "amount"):
                value = row[field]
                if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or (field == "amount" and value < 0)):
                    raise ValueError(f"output.line_items[{index}].{field} must be numeric or null")
            if isinstance(row["source_page"], bool) or not isinstance(row["source_page"], int) or row["source_page"] < 1:
                raise ValueError(f"output.line_items[{index}].source_page must be a positive integer")
    elif task == "policy_clause_interpretation":
        _check_keys(output, common | {"interpretations"}, "output")
        for index, item in enumerate(rows("interpretations")):
            row = _check_keys(item, {"clause_identifier", "exact_source_wording", "source_document", "source_page", "interpretation", "applicable_conditions", "uncertainties", "provenance"}, f"output.interpretations[{index}]")
            if row["clause_identifier"] is not None:
                _string(row["clause_identifier"], f"output.interpretations[{index}].clause_identifier")
            for field in ("exact_source_wording", "source_document", "interpretation"):
                _string(row[field], f"output.interpretations[{index}].{field}")
            _source({"source_document": row["source_document"], "source_page": row["source_page"]}, f"output.interpretations[{index}]")
            _string_list(row["applicable_conditions"], f"output.interpretations[{index}].applicable_conditions")
            _string_list(row["uncertainties"], f"output.interpretations[{index}].uncertainties")
            if row["provenance"] != "document_extracted":
                raise ValueError("policy interpretation provenance must be document_extracted")
    elif task == "evidence_policy_matching":
        _check_keys(output, common | {"matches"}, "output")
        for index, item in enumerate(rows("matches")):
            row = _check_keys(item, {"evidence_reference", "policy_clause_identifier", "status", "rationale", "uncertainties"}, f"output.matches[{index}]")
            _source(row["evidence_reference"], f"output.matches[{index}].evidence_reference")
            if row["policy_clause_identifier"] is not None:
                _string(row["policy_clause_identifier"], f"output.matches[{index}].policy_clause_identifier")
            if row["status"] not in {"supported", "not_supported", "uncertain"}:
                raise ValueError(f"output.matches[{index}].status is invalid")
            _string(row["rationale"], f"output.matches[{index}].rationale")
            _string_list(row["uncertainties"], f"output.matches[{index}].uncertainties")
    elif task == "missing_information_detection":
        _check_keys(output, common | {"known_fields", "missing_fields"}, "output")
        if not isinstance(output["known_fields"], dict):
            raise ValueError("output.known_fields must be an object")
        _string_list(output["missing_fields"], "output.missing_fields")
    elif task == "contradictory_evidence_identification":
        _check_keys(output, common | {"conflicts"}, "output")
        for index, item in enumerate(rows("conflicts")):
            row = _check_keys(item, {"field", "claims", "sources", "explanation"}, f"output.conflicts[{index}]")
            _string(row["field"], f"output.conflicts[{index}].field")
            _string_list(row["claims"], f"output.conflicts[{index}].claims")
            if len(row["claims"]) < 2:
                raise ValueError("each conflict needs at least two claims")
            if not isinstance(row["sources"], list) or len(row["sources"]) < 2:
                raise ValueError("each conflict needs at least two source references")
            for source_index, source in enumerate(row["sources"]):
                _source(source, f"output.conflicts[{index}].sources[{source_index}]")
            _string(row["explanation"], f"output.conflicts[{index}].explanation")
    else:
        _check_keys(output, common | {"summary", "eligibility_status", "reasons", "supporting_sources", "deterministic_calculation_required"}, "output")
        _string(output["summary"], "output.summary")
        if output["eligibility_status"] not in {"indicated", "not_indicated", "verification_required", "unknown"}:
            raise ValueError("output.eligibility_status is invalid")
        _string_list(output["reasons"], "output.reasons")
        if not isinstance(output["supporting_sources"], list):
            raise ValueError("output.supporting_sources must be an array")
        for index, source in enumerate(output["supporting_sources"]):
            _source(source, f"output.supporting_sources[{index}]")
        if output["deterministic_calculation_required"] is not True:
            raise ValueError("assessment explanation must defer calculations to deterministic logic")


def validate_record(record: Any, line_number: int = 0) -> dict[str, Any]:
    prefix = f"Line {line_number}: " if line_number else ""
    try:
        if not isinstance(record, dict):
            raise ValueError("record must be a JSON object")
        missing, extra = REQUIRED_FIELDS - record.keys(), record.keys() - REQUIRED_FIELDS
        if missing or extra:
            raise ValueError(
                f"invalid record fields; missing {sorted(missing)}, unexpected {sorted(extra)}"
            )
        for field in ("id", "group_id", "document_id", "task", "instruction", "input"):
            _string(record[field], field)
        if record["task"] not in ALLOWED_TASKS:
            raise ValueError(f"unsupported task: {record['task']}")
        if len(record["input"]) > MAX_INPUT_CHARS:
            raise ValueError(f"input exceeds {MAX_INPUT_CHARS} characters")
        validate_task_output(record["task"], record["output"])
        if len(json.dumps(record["output"], ensure_ascii=False)) > MAX_OUTPUT_CHARS:
            raise ValueError(f"output exceeds {MAX_OUTPUT_CHARS} characters")

        provenance = record["provenance"]
        provenance = _check_keys(provenance, PROVENANCE_FIELDS, "provenance")
        if provenance["source"] != "synthetic":
            raise ValueError("only synthetic provenance is permitted")
        for field in ("generator", "generator_version", "scenario"):
            _string(provenance[field], f"provenance.{field}")
        if isinstance(provenance["seed"], bool) or not isinstance(provenance["seed"], int):
            raise ValueError("provenance.seed must be an integer")
        if provenance["no_real_data"] is not True:
            raise ValueError("provenance.no_real_data must be true")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"{prefix}{error}") from error
    return record


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"Line {line_number}: invalid JSON: {error.msg}") from error
            records.append(validate_record(record, line_number))
    return records


def write_jsonl(path: Path, records: Iterable[dict[str, Any]], *, overwrite: bool = False) -> None:
    if path.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite existing file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as destination:
        for record in records:
            validate_record(record)
            destination.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def validate_unique_records(records: list[dict[str, Any]]) -> None:
    for field in ("id", "document_id"):
        values = [record[field] for record in records]
        if len(values) != len(set(values)):
            raise ValueError(f"duplicate {field} values found")
    fingerprints = [
        json.dumps(
            {"task": record["task"], "input": record["input"]},
            ensure_ascii=False,
            sort_keys=True,
        )
        for record in records
    ]
    if len(fingerprints) != len(set(fingerprints)):
        raise ValueError("duplicate task/input/output content found")
