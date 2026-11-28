import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from model.scripts.dataset_utils import (
    ALLOWED_TASKS,
    read_jsonl,
    validate_record,
    validate_unique_records,
)
from model.scripts.evaluate import calculate_metrics, is_schema_valid
from model.scripts.generate_synthetic import generate, write_task_datasets
from model.scripts.split_dataset import assert_no_leakage, split_records
from model.scripts.train_qlora import LICENSE_ACCEPTANCE, format_prompt, require_model_acknowledgements
from model.serving.worker import AnalyzeRequest, AnalyzeResponse, ModelManager
from pydantic import ValidationError


class DatasetPreparationTests(unittest.TestCase):
    def test_checked_in_samples_are_generic_synthetic_examples(self):
        samples = read_jsonl(Path(__file__).resolve().parents[1] / "datasets" / "samples.jsonl")
        self.assertEqual(len(samples), 1)
        self.assertTrue(all(row["provenance"]["no_real_data"] for row in samples))
        self.assertFalse(any("synthetic-claim-pack-dengue" in row["group_id"] for row in samples))
        self.assertFalse(any("SYN-PAT-1001" in row["input"] for row in samples))

    def test_sample_record_obeys_task_specific_contract(self):
        record = read_jsonl(Path(__file__).resolve().parents[1] / "datasets" / "samples.jsonl")[0]
        self.assertEqual(record["task"], "missing_information_detection")
        self.assertTrue(is_schema_valid(record["task"], record["output"]))
        invalid_output = dict(record["output"], unknown_field="not allowed")
        with self.assertRaisesRegex(ValueError, "unexpected"):
            validate_record(dict(record, output=invalid_output))

    def test_generation_is_deterministic_and_covers_all_tasks(self):
        first = generate(4, 8, 19)
        self.assertEqual(first, generate(4, 8, 19))
        self.assertEqual(len(first), 32)
        self.assertEqual({row["task"] for row in first}, ALLOWED_TASKS)
        self.assertTrue(all(row["provenance"]["source"] == "synthetic" for row in first))
        self.assertTrue(all(row["provenance"]["no_real_data"] is True for row in first))
        for row in first:
            validate_record(row)
            self.assertTrue(is_schema_valid(row["task"], row["output"]))

    def test_generated_examples_ignore_bill_metadata_as_expenses(self):
        bill_record = next(row for row in generate(3, 8, 42) if row["task"] == "hospital_bill_understanding")
        self.assertIn("GSTIN", bill_record["input"])
        self.assertNotIn("GSTIN", str(bill_record["output"]["line_items"]))
        self.assertNotIn("INV-", str(bill_record["output"]["line_items"]))

    def test_task_datasets_are_written_separately_and_validated(self):
        records = generate(3, 8, 42)
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_dir = Path(temporary_directory)
            write_task_datasets(output_dir, records)
            files = list(output_dir.glob("*.jsonl"))
            self.assertEqual(len(files), len(ALLOWED_TASKS))
            for path in files:
                task_records = read_jsonl(path)
                self.assertEqual(len(task_records), 3)
                self.assertEqual({row["task"] for row in task_records}, {path.stem})
            with self.assertRaises(FileExistsError):
                write_task_datasets(output_dir, records)

    def test_split_is_deterministic_group_safe_and_task_complete(self):
        records = generate(20, 8, 5)
        first = split_records(records, 27, 0.8, 0.1)
        second = split_records(records, 27, 0.8, 0.1)
        self.assertEqual(first, second)
        self.assertTrue(all(first[name] for name in ("train", "validation", "test")))
        for split in first.values():
            self.assertEqual({row["task"] for row in split}, ALLOWED_TASKS)
        assert_no_leakage(first)

    def test_schema_metrics_report_structured_exact_match(self):
        records = generate(3, 8, 5)
        predictions = [row["output"] for row in records]
        report = calculate_metrics(records, predictions)
        self.assertEqual(report["schema_validity_rate"], 1.0)
        self.assertEqual(report["exact_structured_match_rate"], 1.0)
        self.assertEqual(set(report["task_metrics"]), ALLOWED_TASKS)
        self.assertIsNone(report["unsupported_statement_rate"])
        self.assertIsNone(report["abstention_quality"])
        report = calculate_metrics(records, [None] * len(records))
        self.assertEqual(report["schema_validity_rate"], 0.0)

    def test_split_rejects_duplicate_document_ids_and_duplicate_content(self):
        records = generate(4, 8, 1)
        duplicate_id = [dict(record) for record in records]
        duplicate_id[1]["document_id"] = duplicate_id[0]["document_id"]
        with self.assertRaisesRegex(ValueError, "duplicate document_id"):
            split_records(duplicate_id, 1, 0.8, 0.1)
        duplicate_content = [dict(record) for record in records]
        duplicate_content[1]["task"] = duplicate_content[0]["task"]
        duplicate_content[1]["input"] = duplicate_content[0]["input"]
        duplicate_content[1]["output"] = duplicate_content[0]["output"]
        with self.assertRaisesRegex(ValueError, "duplicate task/input/output"):
            validate_unique_records(duplicate_content)

    def test_prompt_contract_uses_task_instruction_and_input(self):
        record = generate(3, 8, 5)[0]
        prompt = format_prompt(record)
        self.assertIn(record["task"], prompt)
        self.assertIn(record["instruction"], prompt)
        self.assertIn(record["input"], prompt)
        self.assertIn("Return only a JSON object", prompt)

    def test_worker_accepts_only_structured_assessment_output_and_is_unavailable_without_adapter(self):
        record = next(
            row for row in generate(3, 8, 5)
            if row["task"] == "structured_assessment_explanation"
        )
        request = AnalyzeRequest(
            model_id="Qwen/Qwen3-1.7B",
            model_version="test-version",
            task="structured_assessment_explanation",
            document_type="synthetic assessment",
            text=record["input"],
        )
        self.assertEqual(request.task, "structured_assessment_explanation")
        with self.assertRaises(ValidationError):
            AnalyzeRequest(
                model_id="Qwen/Qwen3-1.7B",
                model_version="test-version",
                task="evidence_explanation",
                document_type="synthetic assessment",
                text=record["input"],
            )
        output = record["output"]
        response = AnalyzeResponse(
            summary=output["summary"],
            document_type=output["document_type"],
            key_details=output["reasons"],
            recommendations=[],
            structured_assessment=output,
        )
        self.assertTrue(response.structured_assessment["deterministic_calculation_required"])
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(ModelManager().ready())

    def test_training_requires_operator_verified_revision_and_license_ack(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "CLAIMWISE_BASE_REVISION"):
                require_model_acknowledgements()
            os.environ["CLAIMWISE_BASE_REVISION"] = "operator-supplied-revision"
            with self.assertRaisesRegex(RuntimeError, "Independently verify"):
                require_model_acknowledgements()
            os.environ["CLAIMWISE_MODEL_LICENSE_VERIFIED"] = LICENSE_ACCEPTANCE
            self.assertEqual(
                require_model_acknowledgements(),
                ("operator-supplied-revision", "user_asserted_verified"),
            )


if __name__ == "__main__":
    unittest.main()
