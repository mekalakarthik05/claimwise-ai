import axios from "axios";

const configuredApiBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim();
export const API_CONFIGURATION_ERROR =
  import.meta.env.PROD && !configuredApiBaseUrl
    ? "Set VITE_API_BASE_URL before building the production frontend."
    : "";
const API_BASE_URL = (
  configuredApiBaseUrl ||
  (import.meta.env.DEV
    ? "http://localhost:8000"
    : "https://claimwise-ai-production.up.railway.app/")
).replace(/\/+$/, "");

export const api = axios.create({ baseURL: API_BASE_URL });

export function getApiErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const responseData: unknown = error.response?.data;
    if (responseData && typeof responseData === "object" && "detail" in responseData) {
      const detail = responseData.detail;
      if (typeof detail === "string") return detail;
    }
    if (!error.response) return "Cannot reach the assessment service. Check the backend connection and try again.";
  }
  return error instanceof Error ? error.message : "Assessment processing failed.";
}
