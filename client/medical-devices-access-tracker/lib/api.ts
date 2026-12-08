export type Decision = {
  link_id: string; device_name: string | null; manufacturer: string | null;
  licence_no: number | null; matched_licence_no: number | null;
  rds_device_class: number | null; mdall_risk_class: number | null;
  submission_kind: string; date_filed: string | null; date_decision: string | null;
  decision: string | null; regulatory_elapsed_days: number | null;
  match_status: string; timeline_status: string; detail_status: string;
};

export type Filters = { q: string; risk_class: string; submission: string; quality: string; start_date: string; end_date: string };
export const initialFilters: Filters = { q: "", risk_class: "", submission: "all", quality: "all", start_date: "", end_date: "" };

export function queryString(filters: Filters) {
  return new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== "" && value !== "all")).toString();
}

export type DashboardData = {
  latest_run: { run_id: string; finished_at: string; started_at: string };
  source_totals: { licences: number; devices: number; manufacturers: number; decisions: number; class_disagreements: number };
  summary: { decisions: number; matched_decisions: number; matched_licences: number; timed_decisions: number; median_days: number | null; review_decisions: number; class_disagreements: number; first_decision: string | null; last_decision: string | null };
  annual: { year: number; decisions: number; new: number; amendment: number; other: number; median_days: number | null; timed_decisions: number }[];
  classes: { risk_class: number | null; decisions: number; timed_decisions: number; median_days: number | null }[];
  statuses: { match_status: string; decisions: number }[];
  conflicts: { link_id: string; variant_count: number; product_names: string[]; manufacturers: string[] }[];
  items: Decision[]; total: number; page: number; page_size: number;
};

export type DetailData = {
  decision: Decision & {
    licence_name: string | null; licence_status: string | null; application_number: string | null;
    control_number: string | null; type_submission: string | null; application_type: string | null;
    source_url: string; detail_source_url: string | null; detail_fetched_at: string | null;
    observed_in_latest_run: boolean; field_sources: Record<string, string>;
    validation_issues: Record<string, unknown>; detail_identity_issues: Record<string, unknown> | null;
  };
  history: (Pick<Decision, "link_id" | "device_name" | "date_filed" | "date_decision" | "decision" | "submission_kind" | "regulatory_elapsed_days"> & { observed_in_latest_run: boolean })[];
  candidates: { candidate_licence_no: number; licence_name: string | null; review_status: string; evidence: Record<string, unknown> }[];
};

export const number = (value: number | null | undefined) => value == null ? "—" : value.toLocaleString("en-CA", { maximumFractionDigits: 1 });
export const date = (value: string | null | undefined) => value ? new Date(value.length === 10 ? value + "T12:00:00" : value).toLocaleDateString("en-CA", { month: "short", day: "numeric", year: "numeric" }) : "Unavailable";
export const classLabel = (value: number | null) => value === 2 ? "II" : value === 3 ? "III" : value === 4 ? "IV" : "Unknown";
export const label = (value: string) => ({
  matched_exact_licence: "Exact licence match", licence_not_in_mdall: "Licence absent from MDALL",
  missing_licence_number: "Missing licence number", detail_identity_mismatch: "Detail identity mismatch",
  invalid_licence_number: "Invalid licence number", conflicting_source_id: "Conflicting source ID",
  source_type_changed: "Source type changed", available: "Available", accepted: "Validated",
  new: "New application", amendment: "Amendment", other: "Other", not_requested: "Not requested",
} as Record<string, string>)[value] ?? value.replaceAll("_", " ");

export async function fetchJSON<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal, cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : null;
    throw new Error(detail ?? (response.status === 422 ? "Check the filters and date range, then try again." : "Unable to reach the research API. Start the Python server on port 8000, then retry."));
  }
  return response.json();
}
