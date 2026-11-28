import { useEffect, useRef, useState } from "react";
import { Activity, FileText, HeartPulse, Info, ShieldCheck, Trash2, UploadCloud } from "lucide-react";
import { API_CONFIGURATION_ERROR, api, getApiErrorMessage } from "./api";

type Source = {
  filename: string;
  page_number: number;
  category: string;
};

type Evidence = {
  finding: string;
  category: string;
  source: Source;
  source_category: string;
  uncertainty: string;
};

type Clause = {
  exact_text: string;
  clause_identifier?: string | null;
  section_heading?: string | null;
  category: string;
  source: Source;
  requires_human_review: boolean;
  ambiguity?: string | null;
};

type Lab = {
  test_name: string;
  measured_value: string;
  unit?: string | null;
  reference_range?: string | null;
  test_date?: string | null;
  source: Source;
};

type Bill = {
  filename: string;
  hospital_name?: string | null;
  total_amount?: string | number | null;
  arithmetic_consistent?: boolean | null;
  validation_message?: string | null;
  line_items: Array<{
    description: string;
    amount: string | number;
    category: string;
    source: Source;
  }>;
};

type MoneyValue = string | number | null;

type InsuranceAssessment = {
  status:
    | "policy_identified_coverage_indicated"
    | "policy_identified_coverage_not_indicated"
    | "policy_identified_additional_verification_required"
    | "no_policy_document_identified";
  policy_identified: boolean;
  patient: {
    name: string | null;
    identifier: string | null;
    sources?: Record<string, Source>;
  };
  policy: {
    insurer: string | null;
    policy_number: string | null;
    policy_type: string | null;
    policy_start: string | null;
    policy_end: string | null;
    sum_insured: MoneyValue;
    previous_claims_utilized: MoneyValue;
    available_sum_insured_before_claim: MoneyValue;
    room_rent_limit: MoneyValue;
    copayment_percent: MoneyValue;
    deductible: MoneyValue;
    initial_waiting_period: string | null;
    sources?: Record<string, Source>;
  };
  diagnosis: string | null;
  diagnosis_coverage_status: string;
  policy_active_status: string;
  coverage_checks: Array<{
    check: string;
    result: string;
    source: Source | null;
    sources?: Source[];
  }>;
  expenses: Array<{
    description: string;
    category: string;
    quantity: number | null;
    amount: MoneyValue;
    status: "covered" | "conditional" | "excluded" | "requires_additional_evidence";
    admissible_amount: MoneyValue;
    source: Source;
    sources?: Source[];
    policy_references: string[];
    explanation: string;
  }>;
  total_hospital_bill: MoneyValue;
  admissible_expenses: MoneyValue;
  excluded_expenses: MoneyValue;
  conditional_expenses: MoneyValue;
  copayment_deduction: MoneyValue;
  deductible_applied: MoneyValue;
  estimated_insurer_payable: MoneyValue;
  patient_responsibility: MoneyValue;
  remaining_sum_insured: MoneyValue;
  settlement_status: string;
  explanation: string;
};

type Finding = {
  finding: string;
  status: string;
  explanation: string;
  uncertainty: string;
  requires_human_review: boolean;
  policy_clauses: Clause[];
  medical_evidence: Evidence[];
};

type ProcessingSummary = {
  filename: string;
  document_kind: "medical" | "policy";
  classification: string;
  status: "completed" | "needs_review" | "failed";
  page_count: number;
  extracted_text_chars: number;
  warnings: string[];
};

type Assessment = {
  processing_summary: ProcessingSummary[];
  medical_evidence: Evidence[];
  laboratory_results: Lab[];
  hospital_bills: Bill[];
  policy_clauses: Clause[];
  insurance_assessment: InsuranceAssessment;
  findings: Finding[];
  missing_information: string[];
  model_status: "disabled" | "inference_completed" | "unavailable" | "test_adapter_only";
  model_assistance: {
    summary: string;
    key_details: string[];
    recommendations: string[];
    provenance: "model_generated_unverified";
  } | null;
  model_error: string | null;
  preliminary_assessment: string;
  report_filename: string;
  report_pdf_base64: string;
};

const SUPPORTED = ["PDF", "JPG", "JPEG", "PNG"];

function formatMoney(value: MoneyValue): string {
  if (value === null || value === undefined || value === "") return "Pending verification";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return "Pending verification";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(amount);
}

function formatPolicyDate(value: string | null): string {
  if (!value) return "Not extracted";
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return value;
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(date);
}

function insuranceStatusLabel(status: InsuranceAssessment["status"]): string {
  if (status === "policy_identified_coverage_indicated") return "YES — COVERAGE INDICATED";
  if (status === "policy_identified_coverage_not_indicated") return "NO — COVERAGE NOT INDICATED";
  if (status === "no_policy_document_identified") return "NO POLICY IDENTIFIED";
  return "VERIFICATION REQUIRED";
}

function expenseStatusLabel(status: InsuranceAssessment["expenses"][number]["status"]): string {
  return status.replace(/_/g, " ");
}

function sourceCaption(source?: Source): string | null {
  return source ? `${source.filename} · Page ${source.page_number}` : null;
}

function ImagePreview({ file }: { file: File }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    if (!file.type.startsWith("image/")) return;
    const objectUrl = URL.createObjectURL(file);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [file]);
  return url
    ? <img src={url} alt={file.name} className="h-14 w-14 rounded-lg object-cover" />
    : <span className="h-14 w-14" />;
}

export default function App() {
  const [medicalFiles, setMedicalFiles] = useState<File[]>([]);
  const [policyFiles, setPolicyFiles] = useState<File[]>([]);
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [loading, setLoading] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [processingStage, setProcessingStage] = useState("");
  const [error, setError] = useState(API_CONFIGURATION_ERROR);
  const [backendHealthy, setBackendHealthy] = useState<boolean | null>(null);
  const medicalInput = useRef<HTMLInputElement>(null);
  const policyInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.get("/health")
      .then(() => setBackendHealthy(true))
      .catch(() => setBackendHealthy(false));
  }, []);

  function validFiles(files: File[]) {
    const accepted = files.filter((file) => {
      const extension = file.name.split(".").pop()?.toLowerCase();
      return ["pdf", "jpg", "jpeg", "png"].includes(extension || "") &&
        ["application/pdf", "image/jpeg", "image/png"].includes(file.type) &&
        file.size <= 25 * 1024 * 1024;
    });
    if (accepted.length !== files.length) {
      setError("Some files were not added. Use PDF, JPG, JPEG, or PNG files no larger than 25 MB each.");
    }
    return accepted;
  }

  function addMedical(files: FileList | null) {
    if (!files) return;
    const accepted = validFiles(Array.from(files));
    if (!API_CONFIGURATION_ERROR && accepted.length === files.length) setError("");
    setMedicalFiles((current) => [...current, ...accepted]);
  }

  function addPolicy(files: FileList | null) {
    if (!files) return;
    const accepted = validFiles(Array.from(files));
    if (!API_CONFIGURATION_ERROR && accepted.length === files.length) setError("");
    setPolicyFiles((current) => [...current, ...accepted]);
  }

  function clearSession() {
    setMedicalFiles([]);
    setPolicyFiles([]);
    setAssessment(null);
    setError("");
    setProgress(0);
    setProcessingStage("");
    if (medicalInput.current) medicalInput.current.value = "";
    if (policyInput.current) policyInput.current.value = "";
  }

  async function assessDocuments() {
    if (API_CONFIGURATION_ERROR) {
      setError(API_CONFIGURATION_ERROR);
      return;
    }
    const totalBytes = [...medicalFiles, ...policyFiles].reduce((total, file) => total + file.size, 0);
    if (totalBytes > 80 * 1024 * 1024) {
      setError("The combined upload must not exceed 80 MB.");
      return;
    }
    if (!medicalFiles.length) {
      setError("Upload at least one medical document.");
      return;
    }
    if (!policyFiles.length) {
      setError("Upload at least one insurance policy document.");
      return;
    }
    setLoading(true);
    setError("");
    setProgress(null);
    setProcessingStage("Uploading documents");
    const form = new FormData();
    medicalFiles.forEach((file) => form.append("medical_files", file));
    policyFiles.forEach((file) => form.append("policy_files", file));
    try {
      const response = await api.post<Assessment>("/api/v1/assess", form, {
        onUploadProgress: (event) => {
          if (event.total) {
            const uploaded = Math.min(100, Math.round((event.loaded / event.total) * 100));
            setProgress(uploaded);
            setProcessingStage(uploaded === 100
              ? "Documents uploaded; extracting evidence and preparing report"
              : "Uploading documents");
          }
        },
      });
      setAssessment(response.data);
      setProgress(100);
      setProcessingStage("Assessment complete");
    } catch (err: unknown) {
      setError(getApiErrorMessage(err));
      setProgress(null);
      setProcessingStage("");
    } finally {
      setLoading(false);
    }
  }

  function downloadReport() {
    if (!assessment) return;
    const bytes = window.atob(assessment.report_pdf_base64);
    const array = new Uint8Array(bytes.length);
    for (let index = 0; index < bytes.length; index += 1) array[index] = bytes.charCodeAt(index);
    const url = URL.createObjectURL(new Blob([array], { type: "application/pdf" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = assessment.report_filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function statusLabel(status: string) {
    return status.replace(/_/g, " ");
  }

  const previewFile = (file: File) => file.type.startsWith("image/")
    ? <ImagePreview file={file} />
    : <span className="grid h-14 w-14 place-items-center rounded-lg bg-emerald-50 text-emerald-700"><FileText size={24} /></span>;

  function DropZone({
    title,
    subtitle,
    files,
    onAdd,
    onRemove,
    inputRef,
  }: {
    title: string;
    subtitle: string;
    files: File[];
    onAdd: (files: FileList | null) => void;
    onRemove: (index: number) => void;
    inputRef: { current: HTMLInputElement | null };
  }) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4">
          <h2 className="font-semibold text-slate-900">{title}</h2>
          <p className="mt-1 text-sm text-slate-500">{subtitle}</p>
        </div>
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => {
            event.preventDefault();
            onAdd(event.dataTransfer.files);
          }}
          className="flex w-full min-h-36 flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 px-4 py-8 text-emerald-700 transition hover:border-emerald-400 hover:bg-emerald-50"
        >
          <UploadCloud size={30} />
          <span className="mt-2 text-sm font-semibold">Drop files here or browse</span>
          <span className="mt-1 text-xs text-slate-500">PDF, JPG, JPEG or PNG · 25 MB per file</span>
        </button>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
          className="hidden"
          onChange={(event) => {
            onAdd(event.target.files);
            event.currentTarget.value = "";
          }}
        />
        {files.length > 0 && (
          <div className="mt-4 space-y-2">
            {files.map((file, index) => (
              <div key={`${file.name}-${file.size}-${index}`} className="flex items-center gap-3 rounded-xl border border-slate-100 p-2">
                {previewFile(file)}
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-slate-800">{file.name}</p>
                  <p className="text-xs text-slate-500">{(file.size / 1024 / 1024).toFixed(2)} MB</p>
                </div>
                <button
                  type="button"
                  onClick={() => onRemove(index)}
                  className="rounded-lg p-2 text-slate-400 hover:bg-red-50 hover:text-red-600"
                  aria-label={`Remove ${file.name}`}
                >
                  <Trash2 size={18} />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-800">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-5 py-4">
          <div className="flex items-center gap-2 font-bold text-slate-900">
            <span className="grid h-9 w-9 place-items-center rounded-lg bg-emerald-600 text-white"><HeartPulse size={20} /></span>
            ClaimWise AI
          </div>
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-500">
            <span className={`h-2 w-2 rounded-full ${backendHealthy ? "bg-emerald-500" : backendHealthy === false ? "bg-red-500" : "bg-amber-400"}`} />
            {backendHealthy === null ? "Checking service" : backendHealthy ? "Service online" : "Service unavailable"}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-5 py-8">
        <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-xs font-bold uppercase tracking-[0.18em] text-emerald-700">Preliminary document assessment</p>
            <h1 className="mt-2 text-3xl font-bold tracking-tight text-slate-950">Upload your claim documents</h1>
            <p className="mt-2 max-w-2xl text-sm text-slate-500">
              Documents are processed for this request only and are not saved as claim records.
            </p>
          </div>
          {(medicalFiles.length > 0 || policyFiles.length > 0 || assessment) && (
            <button type="button" onClick={clearSession} disabled={loading} className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50">
              Start new assessment
            </button>
          )}
        </div>

        {error && (
          <div role="alert" className="mb-5 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>
        )}

        <section className="grid gap-5 lg:grid-cols-2">
          <DropZone
            title="Medical documents"
            subtitle="Medical reports, labs, prescriptions and hospital bills"
            files={medicalFiles}
            onAdd={addMedical}
            onRemove={(index) => setMedicalFiles((current) => current.filter((_, itemIndex) => itemIndex !== index))}
            inputRef={medicalInput}
          />
          <DropZone
            title="Insurance policy"
            subtitle="The actual policy, endorsements or schedule of benefits"
            files={policyFiles}
            onAdd={addPolicy}
            onRemove={(index) => setPolicyFiles((current) => current.filter((_, itemIndex) => itemIndex !== index))}
            inputRef={policyInput}
          />
        </section>

        <div className="mt-5 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          {loading && (
            <div className="mb-3">
              <div className="mb-2 flex items-center justify-between text-xs font-semibold text-slate-600">
                <span role="status">{processingStage}</span>
                {progress !== null && <span>{progress}% uploaded</span>}
              </div>
              <div
                className="h-2 overflow-hidden rounded-full bg-slate-100"
                role="progressbar"
                aria-label={processingStage}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={progress ?? undefined}
              >
                {progress === null || progress === 100 ? (
                  <div className="h-full w-1/3 animate-pulse rounded-full bg-emerald-600" />
                ) : (
                  <div className="h-full rounded-full bg-emerald-600 transition-all" style={{ width: `${progress}%` }} />
                )}
              </div>
            </div>
          )}
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <ShieldCheck size={16} className="text-emerald-600" />
              Supported formats: {SUPPORTED.join(", ")}
            </div>
            <button
              type="button"
              onClick={assessDocuments}
              disabled={loading || !medicalFiles.length || !policyFiles.length}
              className="rounded-lg bg-emerald-700 px-5 py-3 text-sm font-bold text-white hover:bg-emerald-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? "Processing..." : "Run preliminary assessment"}
            </button>
          </div>
        </div>

        {assessment && (
          <section className="mt-6 space-y-5">
            {(() => {
              const summary = assessment.insurance_assessment;
              const statusColor = summary.status === "policy_identified_coverage_indicated"
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : summary.status === "policy_identified_coverage_not_indicated" || summary.status === "no_policy_document_identified"
                  ? "border-red-200 bg-red-50 text-red-900"
                  : "border-amber-200 bg-amber-50 text-amber-950";
              return (
                <>
                  <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                      <div>
                        <h2 className="text-xs font-bold uppercase tracking-[0.14em] text-emerald-700">ClaimWise — Insurance Assessment</h2>
                        <h2 className={`mt-3 inline-flex rounded-xl border px-4 py-3 text-lg font-extrabold ${statusColor}`}>
                          {insuranceStatusLabel(summary.status)}
                        </h2>
                        <p className="mt-3 max-w-3xl text-sm text-slate-600">{summary.explanation}</p>
                      </div>
                      <button type="button" onClick={downloadReport} className="shrink-0 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-bold text-white hover:bg-slate-800">
                        Download PDF report
                      </button>
                    </div>
                    <p className="mt-4 text-xs font-semibold text-amber-800">
                      Preliminary document assessment only. This is not an insurance approval or settlement promise.
                    </p>
                  </div>

                  <div className="grid gap-5 lg:grid-cols-2">
                    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                      <h3 className="font-bold text-slate-900">Patient and policy details</h3>
                      <dl className="mt-4 grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
                        <div><dt className="text-xs text-slate-500">Patient</dt><dd className="font-semibold">{summary.patient.name || "Not extracted"}</dd>{sourceCaption(summary.patient.sources?.name) && <p className="text-xs text-slate-400">{sourceCaption(summary.patient.sources?.name)}</p>}</div>
                        <div><dt className="text-xs text-slate-500">Patient ID</dt><dd className="font-semibold">{summary.patient.identifier || "Not extracted"}</dd>{sourceCaption(summary.patient.sources?.identifier) && <p className="text-xs text-slate-400">{sourceCaption(summary.patient.sources?.identifier)}</p>}</div>
                        <div><dt className="text-xs text-slate-500">Insurer</dt><dd className="font-semibold">{summary.policy.insurer || "Not extracted"}</dd>{sourceCaption(summary.policy.sources?.insurer) && <p className="text-xs text-slate-400">{sourceCaption(summary.policy.sources?.insurer)}</p>}</div>
                        <div><dt className="text-xs text-slate-500">Policy number</dt><dd className="font-semibold">{summary.policy.policy_number || "Not extracted"}</dd>{sourceCaption(summary.policy.sources?.policy_number) && <p className="text-xs text-slate-400">{sourceCaption(summary.policy.sources?.policy_number)}</p>}</div>
                        <div><dt className="text-xs text-slate-500">Policy type</dt><dd className="font-semibold">{summary.policy.policy_type || "Not extracted"}</dd>{sourceCaption(summary.policy.sources?.policy_type) && <p className="text-xs text-slate-400">{sourceCaption(summary.policy.sources?.policy_type)}</p>}</div>
                        <div><dt className="text-xs text-slate-500">Policy validity</dt><dd className="font-semibold">{formatPolicyDate(summary.policy.policy_start)} – {formatPolicyDate(summary.policy.policy_end)}</dd>{sourceCaption(summary.policy.sources?.policy_start) && <p className="text-xs text-slate-400">{sourceCaption(summary.policy.sources?.policy_start)}</p>}</div>
                      </dl>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                      <h3 className="font-bold text-slate-900">Diagnosis and policy verification</h3>
                      <p className="mt-3 text-sm"><span className="text-slate-500">Documented diagnosis:</span> <strong>{summary.diagnosis || "Not extracted"}</strong></p>
                      <p className="mt-1 text-sm"><span className="text-slate-500">Diagnosis coverage:</span> <strong className="capitalize">{summary.diagnosis_coverage_status.replace(/_/g, " ")}</strong></p>
                      <p className="mt-1 text-sm"><span className="text-slate-500">Policy at hospitalization:</span> <strong className="capitalize">{summary.policy_active_status}</strong></p>
                      <div className="mt-4 divide-y divide-slate-100">
                        {summary.coverage_checks.map((check, index) => (
                          <div key={`${check.check}-${index}`} className="flex flex-col gap-1 py-2 text-sm sm:flex-row sm:justify-between">
                            <span className="text-slate-600">{check.check}</span>
                            <span className="font-semibold sm:text-right">
                              {check.result}
                              {!!check.sources?.length && <span className="mt-1 block text-xs font-normal text-slate-400">{check.sources.map((source) => `${source.filename} · Page ${source.page_number}`).join("; ")}</span>}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <h3 className="font-bold text-slate-900">Insurance allocation</h3>
                    <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                      {[
                        ["Total sum insured", formatMoney(summary.policy.sum_insured)],
                        ["Previously utilized", formatMoney(summary.policy.previous_claims_utilized)],
                        ["Available before claim", formatMoney(summary.policy.available_sum_insured_before_claim)],
                        ["Hospital bill", formatMoney(summary.total_hospital_bill)],
                        ["Admissible expenses", formatMoney(summary.admissible_expenses)],
                        ["Excluded expenses", formatMoney(summary.excluded_expenses)],
                        ["Conditional expenses", formatMoney(summary.conditional_expenses)],
                        ["Co-payment deduction", formatMoney(summary.copayment_deduction)],
                        ["Deductible applied", formatMoney(summary.deductible_applied)],
                        ["Estimated insurer payable", formatMoney(summary.estimated_insurer_payable)],
                        ["Patient responsibility", formatMoney(summary.patient_responsibility)],
                        ["Remaining sum insured", formatMoney(summary.remaining_sum_insured)],
                      ].map(([label, amount]) => (
                        <div key={label} className="rounded-xl bg-slate-50 p-3">
                          <p className="text-xs font-medium text-slate-500">{label}</p>
                          <p className="mt-1 break-words text-base font-bold text-slate-900">{amount}</p>
                        </div>
                      ))}
                    </div>
                    <p className="mt-4 rounded-lg bg-amber-50 px-3 py-2 text-sm font-semibold text-amber-900">
                      Claim settlement amount: {summary.settlement_status}
                    </p>
                    <p className="mt-2 text-xs text-slate-500">
                      Remaining sum insured is not calculated unless prior policy utilization is known. Missing amounts are never inferred.
                    </p>
                  </div>

                  <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <h3 className="font-bold text-slate-900">Expense-wise assessment</h3>
                    {summary.expenses.length ? (
                      <div className="mt-4 overflow-x-auto">
                        <table className="w-full min-w-[720px] border-collapse text-left text-sm">
                          <thead>
                            <tr className="border-b border-slate-200 text-xs uppercase text-slate-500">
                              <th className="px-3 py-2">Expense</th><th className="px-3 py-2">Amount</th><th className="px-3 py-2">Assessment</th><th className="px-3 py-2">Evidence / policy source</th>
                            </tr>
                          </thead>
                          <tbody>
                            {summary.expenses.map((expense, index) => (
                              <tr key={`${expense.source.filename}-${expense.source.page_number}-${index}`} className="border-b border-slate-100 align-top">
                                <td className="px-3 py-3"><strong>{expense.description}</strong><div className="text-xs capitalize text-slate-500">{expense.category.replace(/_/g, " ")}{expense.quantity !== null ? ` · Qty ${expense.quantity}` : ""}</div></td>
                                <td className="whitespace-nowrap px-3 py-3">{formatMoney(expense.amount)}</td>
                                <td className="px-3 py-3">
                                  <span className="rounded-full bg-slate-100 px-2 py-1 text-xs font-bold capitalize">{expenseStatusLabel(expense.status)}</span>
                                  <p className="mt-2 max-w-xs text-xs text-slate-600">{expense.explanation}</p>
                                </td>
                                <td className="px-3 py-3 text-xs text-slate-600">
                                  {(expense.sources?.length ? expense.sources : [expense.source]).map((source) => (
                                    <p key={`${source.filename}-${source.page_number}`}>{source.filename} · Page {source.page_number}</p>
                                  ))}
                                  {expense.policy_references.map((reference) => <p key={reference} className="mt-1">Policy: {reference}</p>)}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="mt-3 text-sm text-amber-800">The bill total may be available, but no reliable individual expense lines were extracted. Admissibility and payable amount remain pending.</p>
                    )}
                  </div>

                  {assessment.missing_information.length > 0 && (
                    <div className="rounded-2xl border border-amber-200 bg-amber-50 p-5">
                      <h3 className="font-bold text-amber-950">Additional information needed</h3>
                      <ul className="mt-3 space-y-2">
                        {assessment.missing_information.map((item) => (
                          <li key={item} className="flex gap-2 text-sm text-amber-900"><Info size={16} className="mt-0.5 shrink-0" />{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <details className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <summary className="cursor-pointer font-bold text-slate-900">Technical extraction details</summary>
                    <div className="mt-4 space-y-5">
                      <div className="flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
                        <Activity size={15} />
                        Model status: {assessment.model_status.replace(/_/g, " ")}
                      </div>
                      {assessment.model_assistance && (
                        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
                          <h3 className="font-bold">Unverified model-generated assistance</h3>
                          <p className="mt-2">{assessment.model_assistance.summary}</p>
                          {[...assessment.model_assistance.key_details, ...assessment.model_assistance.recommendations].map((detail, index) => (
                            <p key={`${index}-${detail}`} className="mt-2">{detail}</p>
                          ))}
                        </div>
                      )}
                      {assessment.model_error && <p role="status" className="text-sm text-amber-800">{assessment.model_error}</p>}
                      <div>
                        <h3 className="font-bold text-slate-900">Processing status</h3>
                        <div className="mt-3 space-y-2">
                          {assessment.processing_summary.map((document) => (
                            <div key={document.filename} className="rounded-xl border border-slate-100 p-3">
                              <p className="text-sm font-semibold">{document.filename} · {document.status}</p>
                              <p className="mt-1 text-xs text-slate-500">{document.classification} · {document.page_count} page(s) · {document.extracted_text_chars} characters</p>
                              {document.warnings.map((warning) => <p key={warning} className="mt-1 text-xs text-red-700">{warning}</p>)}
                            </div>
                          ))}
                        </div>
                      </div>
                      <div className="grid gap-5 lg:grid-cols-2">
                        <div>
                          <h3 className="font-bold text-slate-900">Extracted medical evidence</h3>
                          <div className="mt-3 space-y-2">
                            {assessment.medical_evidence.map((item, index) => (
                              <div key={`${item.finding}-${index}`} className="border-l-2 border-emerald-500 pl-3">
                                <p className="text-sm font-semibold">{item.category}: {item.finding}</p>
                                <p className="text-xs text-slate-500">{item.source.filename} · Page {item.source.page_number} · {item.source_category}</p>
                              </div>
                            ))}
                          </div>
                        </div>
                        <div>
                          <h3 className="font-bold text-slate-900">Extracted policy wording</h3>
                          <div className="mt-3 space-y-2">
                            {assessment.policy_clauses.map((clause, index) => (
                              <div key={`${clause.source.filename}-${index}`} className="rounded-xl bg-slate-50 p-3">
                                <p className="text-xs font-bold uppercase text-slate-500">{clause.category}</p>
                                <p className="mt-1 text-sm text-slate-700">“{clause.exact_text}”</p>
                                <p className="mt-1 text-xs text-slate-500">{clause.source.filename} · Page {clause.source.page_number}</p>
                              </div>
                            ))}
                          </div>
                        </div>
                      </div>
                      <div>
                        <h3 className="font-bold text-slate-900">Diagnosis evidence checks</h3>
                        <div className="mt-3 space-y-2">
                          {assessment.findings.map((finding, index) => (
                            <div key={`${finding.finding}-${index}`} className="rounded-xl border border-slate-100 p-3">
                              <p className="font-semibold">{finding.finding} · {statusLabel(finding.status)}</p>
                              <p className="mt-1 text-sm text-slate-600">{finding.explanation}</p>
                            </div>
                          ))}
                        </div>
                      </div>
                    </div>
                  </details>
                </>
              );
            })()}
          </section>
        )}

        <p className="mt-8 text-center text-xs text-slate-400">
          PRELIMINARY DOCUMENT-ASSISTED ASSESSMENT — NOT A FINAL CLAIM DECISION
        </p>
      </main>
    </div>
  );
}
