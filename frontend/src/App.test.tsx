import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AxiosError } from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { api, getApiErrorMessage } from "./api";

const assessmentResponse = {
  processing_summary: [
    {
      filename: "synthetic-medical.pdf",
      document_kind: "medical",
      classification: "medical_report",
      status: "completed",
      page_count: 1,
      extracted_text_chars: 50,
      warnings: [],
    },
  ],
  medical_evidence: [
    {
      finding: "Diagnosis: Asthma",
      category: "diagnosis",
      source: { filename: "synthetic-medical.pdf", page_number: 1, category: "diagnosis" },
      source_category: "doctor_documented",
      uncertainty: "Verify the original.",
    },
  ],
  laboratory_results: [],
  hospital_bills: [],
  policy_clauses: [
    {
      exact_text: "Cosmetic procedures are excluded.",
      category: "exclusion",
      source: { filename: "synthetic-policy.pdf", page_number: 2, category: "policy_clause" },
      requires_human_review: false,
    },
  ],
  insurance_assessment: {
    status: "policy_identified_additional_verification_required",
    policy_identified: true,
    patient: { name: null, identifier: null },
    policy: {
      insurer: null,
      policy_number: null,
      policy_type: null,
      policy_start: null,
      policy_end: null,
      sum_insured: null,
      room_rent_limit: null,
      copayment_percent: null,
      deductible: null,
      initial_waiting_period: null,
    },
    diagnosis: "Asthma",
    diagnosis_coverage_status: "unknown",
    policy_active_status: "unknown",
    coverage_checks: [],
    expenses: [],
    total_hospital_bill: null,
    admissible_expenses: null,
    excluded_expenses: null,
    conditional_expenses: null,
    copayment_deduction: null,
    deductible_applied: null,
    estimated_insurer_payable: null,
    patient_responsibility: null,
    remaining_sum_insured: null,
    settlement_status: "Pending verification",
    explanation: "Synthetic policy requires review.",
  },
  findings: [
    {
      finding: "Asthma",
      status: "insufficient_information",
      explanation: "No applicable clause was found.",
      uncertainty: "Human review required.",
      requires_human_review: true,
      policy_clauses: [],
      medical_evidence: [],
    },
  ],
  missing_information: ["Hospital bill or bill line items"],
  model_status: "disabled",
  model_assistance: null,
  model_error: null,
  preliminary_assessment: "Preliminary review only.",
  report_filename: "claimwise-preliminary-assessment.pdf",
  report_pdf_base64: "JVBERi0xLjQ=",
};

function chooseSyntheticPdfs() {
  const medicalInput = document.querySelectorAll<HTMLInputElement>('input[type="file"]')[0];
  if (!medicalInput) throw new Error("Medical document input was not rendered");
  const medicalFile = new File(["synthetic medical"], "synthetic-medical.pdf", {
    type: "application/pdf",
  });
  const policyFile = new File(["synthetic policy"], "synthetic-policy.pdf", {
    type: "application/pdf",
  });
  fireEvent.change(medicalInput, {
    target: { files: [medicalFile] },
  });
  const policyInput = document.querySelectorAll<HTMLInputElement>('input[type="file"]')[1];
  if (!policyInput) throw new Error("Insurance policy input was not rendered");
  fireEvent.change(policyInput, {
    target: { files: [policyFile] },
  });
  return { medicalFile, policyFile };
}

describe("ClaimWise assessment interface", () => {
  beforeEach(() => {
    vi.spyOn(api, "get").mockResolvedValue({ data: { status: "healthy" } } as never);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("mounts the React upload experience and service status", async () => {
    render(<App />);

    expect(screen.getByRole("heading", { name: "Upload your claim documents" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Medical documents" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Insurance policy" })).toBeInTheDocument();
    expect(await screen.findByText("Service online")).toBeInTheDocument();
  });

  it("uploads both groups and leads with the structured assessment while keeping raw evidence collapsed", async () => {
    const post = vi.spyOn(api, "post").mockResolvedValue({ data: assessmentResponse } as never);
    render(<App />);
    const { medicalFile, policyFile } = chooseSyntheticPdfs();

    fireEvent.click(screen.getByRole("button", { name: "Run preliminary assessment" }));

    await screen.findByRole("button", { name: "Download PDF report" });
    expect(post).toHaveBeenCalledOnce();
    const form = post.mock.calls[0][1] as FormData;
    expect(form.getAll("medical_files")).toEqual([medicalFile]);
    expect(form.getAll("policy_files")).toEqual([policyFile]);
    expect(screen.getByRole("heading", { name: "ClaimWise — Insurance Assessment" })).toBeInTheDocument();
    expect(screen.getByText("VERIFICATION REQUIRED")).toBeInTheDocument();
    expect(screen.getByText("Claim settlement amount: Pending verification")).toBeInTheDocument();
    expect(screen.getByText(/Cosmetic procedures are excluded/)).not.toBeVisible();
    fireEvent.click(screen.getByText("Technical extraction details"));
    expect(screen.getByText(/diagnosis: Asthma/i)).toBeInTheDocument();
    expect(screen.getByText(/Cosmetic procedures are excluded/)).toBeInTheDocument();
    expect(screen.getByText("Hospital bill or bill line items")).toBeInTheDocument();
  });

  it("rejects unsupported files in the browser and does not send them", () => {
    const post = vi.spyOn(api, "post");
    render(<App />);
    const fileInput = document.querySelector<HTMLInputElement>('input[type="file"]');
    const unsupported = new File(["synthetic"], "notes.txt", { type: "text/plain" });
    if (!fileInput) throw new Error("Medical document input was not rendered");

    fireEvent.change(fileInput, {
      target: { files: [unsupported] },
    });

    expect(screen.getByRole("alert")).toHaveTextContent("Some files were not added");
    expect(post).not.toHaveBeenCalled();
  });

  it("shows a clear backend/network error after an assessment request fails", async () => {
    vi.spyOn(api, "post").mockRejectedValue(new AxiosError("Network Error"));
    render(<App />);
    chooseSyntheticPdfs();

    fireEvent.click(screen.getByRole("button", { name: "Run preliminary assessment" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Cannot reach the assessment service",
      );
    });
  });

  it("decodes the report into a PDF download blob", async () => {
    vi.spyOn(api, "post").mockResolvedValue({ data: assessmentResponse } as never);
    const createObjectUrl = vi.fn((_object: Blob) => "blob:claimwise-test");
    const clickAnchor = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const NativeURL = URL;
    class URLForDownload extends NativeURL {
      static createObjectURL = createObjectUrl;
      static revokeObjectURL = vi.fn();
    }
    vi.stubGlobal("URL", URLForDownload);
    render(<App />);
    chooseSyntheticPdfs();
    fireEvent.click(screen.getByRole("button", { name: "Run preliminary assessment" }));
    fireEvent.click(await screen.findByRole("button", { name: "Download PDF report" }));

    expect(createObjectUrl).toHaveBeenCalledOnce();
    expect(createObjectUrl.mock.calls[0][0]).toBeInstanceOf(Blob);
    expect(clickAnchor).toHaveBeenCalledOnce();
  });
});

describe("API error messages", () => {
  it("uses a safe server detail without exposing request internals", () => {
    const error = Object.assign(new AxiosError("Request failed"), {
      response: { data: { detail: "The combined upload exceeds the size limit" } },
    });

    expect(getApiErrorMessage(error)).toBe("The combined upload exceeds the size limit");
  });
});
