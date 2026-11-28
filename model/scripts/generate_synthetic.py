"""Generate deterministic, explicitly synthetic task-specific instruction data."""

from __future__ import annotations

import argparse
import random
from pathlib import Path
from typing import Any

try:
    from .dataset_utils import ALLOWED_TASKS, read_jsonl, validate_unique_records, write_jsonl
except ImportError:
    from dataset_utils import ALLOWED_TASKS, read_jsonl, validate_unique_records, write_jsonl

GENERATOR_VERSION = "2.0"
TASKS = tuple(sorted(ALLOWED_TASKS))
INSTRUCTIONS = {
    "medical_diagnosis_extraction": "Extract explicitly documented diagnoses. Preserve exact wording and source provenance; do not infer a diagnosis.",
    "laboratory_result_extraction": "Extract laboratory test names, measured values and units only when present. Preserve source text and page.",
    "hospital_bill_understanding": "Extract actual bill line items and amounts. Ignore identifiers, addresses, dates, tax IDs and page metadata as expenses.",
    "policy_clause_interpretation": "Extract the exact supplied policy wording and explain its stated condition without extending its meaning.",
    "evidence_policy_matching": "Compare the supplied evidence with the supplied policy clause. Mark uncertain when the evidence is insufficient.",
    "missing_information_detection": "List fields absent from the supplied records. Do not treat unknown information as satisfied.",
    "contradictory_evidence_identification": "Identify directly conflicting claims and cite both sources. Do not reconcile unsupported conflicts.",
    "structured_assessment_explanation": "Summarize only the evidence-supported preliminary status. Defer all financial calculations to deterministic application logic.",
}


def _case(task: str, case_number: int, rng: random.Random) -> tuple[str, dict]:
    document = f"synthetic-{task}-{case_number:03d}.pdf"
    patient = f"Example Patient {case_number:03d}"
    page = rng.randint(1, 4)

    if task == "medical_diagnosis_extraction":
        diagnosis = rng.choice(("acute bronchitis", "iron deficiency anaemia", "renal calculus", "viral fever"))
        quote = f"Assessment: {diagnosis}."
        return (
            f"Synthetic discharge note for {patient}. Page {page}. {quote}",
            {
                "document_type": "synthetic discharge note",
                "findings": [{
                    "finding": diagnosis,
                    "source_document": document,
                    "source_page": page,
                    "provenance": "document_extracted",
                    "uncertainty": "",
                    "supporting_text": quote,
                }],
                "abstained": False,
                "uncertainties": [],
            },
        )
    if task == "laboratory_result_extraction":
        test_name, value, unit = rng.choice((
            ("Haemoglobin", "12.4", "g/dL"),
            ("Serum creatinine", "0.9", "mg/dL"),
            ("Platelet count", "180000", "cells/µL"),
            ("Fasting glucose", "96", "mg/dL"),
        ))
        quote = f"{test_name}: {value} {unit}"
        return (
            f"Synthetic laboratory report for {patient}. Page {page}. {quote}.",
            {
                "document_type": "synthetic laboratory report",
                "results": [{
                    "test_name": test_name,
                    "measured_value": value,
                    "unit": unit,
                    "source_document": document,
                    "source_page": page,
                    "provenance": "document_extracted",
                    "uncertainty": "",
                    "supporting_text": quote,
                }],
                "abstained": False,
                "uncertainties": [],
            },
        )
    if task == "hospital_bill_understanding":
        line = rng.choice((
            ("Ward nursing", 2, 1800),
            ("Laboratory services", 1, 2400),
            ("Consultation", 2, 1500),
            ("Room charges", 3, 2100),
        ))
        description, quantity, amount = line
        quote = f"{description} | {quantity} | INR {amount}"
        return (
            f"Synthetic Example City Hospital bill for {patient}. Invoice INV-{case_number:04d}. GSTIN 00ABCDE0000F0Z0. Admission 2025-02-10; discharge 2025-02-12. Page {page}. {quote}. Total INR {amount}.",
            {
                "document_type": "synthetic hospital bill",
                "source_document": document,
                "invoice_number": f"INV-{case_number:04d}",
                "hospital_name": "Example City Hospital",
                "patient_name": patient,
                "admission_date": "2025-02-10",
                "discharge_date": "2025-02-12",
                "line_items": [{
                    "description": description,
                    "quantity": quantity,
                    "amount": amount,
                    "source_page": page,
                    "supporting_text": quote,
                }],
                "total_amount": amount,
                "abstained": False,
                "uncertainties": [],
            },
        )
    if task == "policy_clause_interpretation":
        clause_id = f"BEN-{case_number:03d}"
        wording = "Eligible room charges are limited to the daily amount stated in the schedule."
        return (
            f"Synthetic policy schedule. Page {page}. Clause {clause_id}: \"{wording}\"",
            {
                "document_type": "synthetic policy schedule",
                "interpretations": [{
                    "clause_identifier": clause_id,
                    "exact_source_wording": wording,
                    "source_document": document,
                    "source_page": page,
                    "interpretation": "Eligible room charges are subject to the daily limit stated in the schedule.",
                    "applicable_conditions": ["The schedule must state the applicable daily amount."],
                    "uncertainties": [],
                    "provenance": "document_extracted",
                }],
                "abstained": False,
                "uncertainties": [],
            },
        )
    if task == "evidence_policy_matching":
        return (
            f"Medical evidence, {document} page {page}: outpatient consultation is documented. Policy clause BEN-{case_number:03d}: inpatient room charges are eligible subject to the schedule.",
            {
                "document_type": "synthetic evidence and policy excerpt",
                "matches": [{
                    "evidence_reference": {"source_document": document, "source_page": page},
                    "policy_clause_identifier": f"BEN-{case_number:03d}",
                    "status": "uncertain",
                    "rationale": "The evidence describes an outpatient consultation, while the supplied clause concerns inpatient room charges.",
                    "uncertainties": ["The excerpt does not establish whether the clause applies to this consultation."],
                }],
                "abstained": False,
                "uncertainties": [],
            },
        )
    if task == "missing_information_detection":
        return (
            f"Synthetic policy record for {patient}. Insurer and policy number are shown, but the policy schedule and admission dates are absent.",
            {
                "document_type": "synthetic policy record",
                "known_fields": {"patient": patient, "insurer": "Example Mutual"},
                "missing_fields": ["policy schedule", "admission dates"],
                "abstained": False,
                "uncertainties": ["Policy validity cannot be verified without the schedule and admission dates."],
            },
        )
    if task == "contradictory_evidence_identification":
        other_document = f"synthetic-claim-form-{case_number:03d}.pdf"
        return (
            f"Discharge note {document}, page {page}: admission date 2025-02-10. Claim form {other_document}, page 1: admission date 2025-02-12.",
            {
                "document_type": "synthetic records with conflicting dates",
                "conflicts": [{
                    "field": "admission date",
                    "claims": ["2025-02-10", "2025-02-12"],
                    "sources": [
                        {"source_document": document, "source_page": page},
                        {"source_document": other_document, "source_page": 1},
                    ],
                    "explanation": "The discharge note and claim form state different admission dates; the conflict requires verification.",
                }],
                "abstained": False,
                "uncertainties": ["The correct admission date cannot be determined from these conflicting records."],
            },
        )

    return (
        f"Synthetic assessment example for {patient}. A policy schedule is present, but hospitalization dates are not supplied. No calculation inputs are provided.",
        {
            "document_type": "synthetic assessment summary",
            "summary": "A policy is referenced, but active coverage during hospitalization cannot be verified because the hospitalization dates are absent.",
            "eligibility_status": "verification_required",
            "reasons": ["Hospitalization dates are missing.", "No financial calculation inputs are supplied."],
            "supporting_sources": [{"source_document": document, "source_page": page}],
            "uncertainties": ["The available information is insufficient to determine policy activity."],
            "abstained": False,
            "deterministic_calculation_required": True,
        },
    )


def generate(groups: int, examples_per_group: int, seed: int) -> list[dict]:
    if groups < 3 or examples_per_group < len(TASKS):
        raise ValueError(f"groups must be at least 3 and examples_per_group at least {len(TASKS)}")
    rng = random.Random(seed)
    records = []
    for group_index in range(groups):
        group_id = f"synthetic-group-{group_index:06d}"
        for example_index in range(examples_per_group):
            task = TASKS[example_index % len(TASKS)]
            case_number = group_index * examples_per_group + example_index + 1
            text, output = _case(task, case_number, rng)
            document_id = f"{group_id}-{task}-{example_index:03d}"
            records.append({
                "id": f"{document_id}-example",
                "group_id": group_id,
                "document_id": document_id,
                "task": task,
                "instruction": INSTRUCTIONS[task],
                "input": text,
                "output": output,
                "provenance": {
                    "source": "synthetic",
                    "generator": "claimwise_synthetic_generator",
                    "generator_version": GENERATOR_VERSION,
                    "seed": seed,
                    "scenario": task,
                    "no_real_data": True,
                },
            })
    validate_unique_records(records)
    return records


def write_task_datasets(output_dir: Path, records: list[dict[str, Any]], *, overwrite: bool = False) -> None:
    paths = {task: output_dir / f"{task}.jsonl" for task in TASKS}
    existing = [path for path in paths.values() if path.exists()]
    if existing and not overwrite:
        raise FileExistsError(f"Refusing to overwrite task dataset files: {existing}")
    for task, path in paths.items():
        write_jsonl(
            path,
            (record for record in records if record["task"] == task),
            overwrite=overwrite,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--task-output-dir", type=Path)
    parser.add_argument("--groups", type=int, default=12)
    parser.add_argument("--examples-per-group", type=int, default=len(TASKS))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--include",
        type=Path,
        action="append",
        default=[],
        help="Additional validated synthetic JSONL; source-pack examples must not be included.",
    )
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    records = generate(args.groups, args.examples_per_group, args.seed)
    for path in args.include:
        records.extend(read_jsonl(path))
    validate_unique_records(records)
    if not args.overwrite:
        destinations = [args.output]
        if args.task_output_dir is not None:
            destinations.extend(args.task_output_dir / f"{task}.jsonl" for task in TASKS)
        existing = [path for path in destinations if path.exists()]
        if existing:
            raise FileExistsError(f"Refusing to overwrite generated dataset files: {existing}")
    write_jsonl(args.output, records, overwrite=args.overwrite)
    if args.task_output_dir is not None:
        write_task_datasets(args.task_output_dir, records, overwrite=args.overwrite)
    counts = {task: sum(record["task"] == task for record in records) for task in TASKS}
    print(f"Wrote {len(records)} synthetic records to {args.output}; task counts: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
