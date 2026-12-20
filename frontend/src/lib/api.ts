export type Page<T> = { items: T[]; total: number; page: number; page_size: number; total_pages: number };
export type DataStatus = {
  has_data: boolean; counts: Record<string, number>; observations: Record<string, number>;
  last_imported_at: string | null; passed_inspections: number; failed_inspections: number;
  inspected_units: number; defective_units: number;
};
export type OperationStatus = "normal" | "anomaly" | "quality_alert" | "unknown";
export type Telemetry = { parameter: string; value: number; unit: string; observed_at: string | null; source_record_id: number };
export type RecentRun = {
  id: number; run_code: string; batch_id: number | null; batch_code: string | null;
  machine_code: string; started_at: string; ended_at: string | null; source_record_id: number;
};
export type AnomalyFlag = Telemetry & { machine_code: string; batch_id: number | null; run_id: number; rule_id: string };
export type MachineSnapshot = { id: number; name: string; machine_code: string; status: OperationStatus; latest_run: RecentRun | null };
export type StageSnapshot = {
  id: number; name: string; operation: string; status: OperationStatus; machine_count: number;
  process_event_count: number; anomalous_machines: number; machines: MachineSnapshot[];
  telemetry: Telemetry[]; telemetry_run: RecentRun | null; recent_anomalies: AnomalyFlag[]; recent_runs: RecentRun[];
};
export type Incident = {
  defect_id: number; defect_code: string; defect_type: string; affected_units: number;
  batch_id: number; batch_code: string; inspection_id: number; inspected_at: string; latest_investigation_id: number | null;
};
export type QualityDay = { date: string; inspections: number; failed_inspections: number; inspected_units: number; defective_units: number; defect_rate: number | null };
export type FactoryOverview = {
  data: DataStatus; observed_at: string | null; anomalous_machines: number; monitored_machines: number;
  active_investigations: number; defect_rate: number | null; quality_trend: QualityDay[];
  stages: StageSnapshot[]; recent_incidents: Incident[];
};
export type Batch = {
  id: number; batch_code: string; product_code: string; quantity: number; unit: string;
  lot_code: string | null; material_consumed_kg: number | null; released_at: string | null;
  completed_at: string | null; inspection_outcome: "pass" | "fail" | "inconclusive" | null;
};
export type ProcessEvent = {
  id: number; run_code: string; stage_id: number | null; operation: string; machine_code: string;
  started_at: string; ended_at: string | null; source_record_id: number; measurements: (Telemetry & { id: number })[];
};
export type Inspection = {
  id: number; inspection_code: string; inspected_at: string; outcome: "pass" | "fail" | "inconclusive";
  inspected_units: number | null; defective_units: number | null; average_hardness_hv: number | null;
  max_dimension_error_mm: number | null; source_record_id: number;
};
export type BatchDetail = Batch & {
  source_record_id: number; material_lot: { lot_code: string; material_code: string; sulfur_pct: number | null; carbon_pct: number | null; hardness_hb: number | null } | null;
  process_events: ProcessEvent[]; inspections: Inspection[];
};
export type ImportIssue = { file: string; table: string | null; row: number | null; field: string | null; code: string; message: string };
export type ImportCounts = { received: number; inserted: number; duplicates: number; invalid: number };
export type ImportResult = ImportCounts & { status: "imported" | "rejected"; tables: Record<string, ImportCounts>; errors: ImportIssue[]; errors_truncated: boolean };
export type Template = { table: string; fields: string[]; required: string[] };
export type Evidence = { kind: string; summary: string; source_record_ids: number[]; related_batch_ids: number[] };
export type Candidate = {
  rank: number; name: string; stage_name: string; score: number; actionable: boolean; explanation: string;
  verification_procedure: string; uncertainty: { level: string; reasons: string[] };
  supporting_evidence: Evidence[]; conflicting_evidence: Evidence[]; source_record_ids: number[]; related_batch_ids: number[];
  score_contributions: { component: string; value: number; weight: number; weighted_contribution: number; explanation: string }[];
};
export type Investigation = {
  id: number; batch_id: number; batch_code: string; cutoff_at: string; fingerprint: string;
  score_kind: string; candidates: Candidate[]; limitations: string[]; decision: string;
  inspection_id: number; defect_id: number | null; method_version: string;
  model_context: { model_version: string; eligible_at_cutoff: boolean; defect_risk: number | null };
};
export type GraphNode = { data: { id: string; type: string; label: string; record_id: number; source_record_ids: number[]; attributes: Record<string, unknown> } };
export type GraphEdge = { data: { id: string; source: string; target: string; relationship: string; source_record_ids: number[] } };
export type Lineage = { elements: { nodes: GraphNode[]; edges: GraphEdge[] }; node_count: number; edge_count: number; truncated: boolean; as_of: string | null; warnings: string[] };
export type OriginalRecord = { id: number; source_system: string; record_type: string; external_id: string; imported_at: string; canonical_hash: string | null; payload: Record<string, unknown> };
export type Review = { investigation_id: number; status: "pending" | "in_review" | "reviewed"; note: string; updated_at: string | null };
export type Priority = "higher_inspection_priority" | "further_investigation_required" | "lower_observed_risk";
export type ImpactMatch = { kind: string; resource_node_id: string; resource_label: string; relevant_to_candidate: boolean; focus_event_id: string | null; related_event_id: string | null; gap_minutes: number | null; source_record_ids: number[] };
export type ImpactBatch = { batch_id: number; batch_code: string; quantity: number; unit: string; inspection_outcome: Batch["inspection_outcome"]; priority: Priority; reasons: string[]; matches: ImpactMatch[]; anomalies: GraphNode["data"][]; source_record_ids: number[]; simulated_exposure_usd: number };
export type Impact = Page<ImpactBatch> & { investigation_id: number; impact_fingerprint: string; cutoff_at: string; window_minutes: number; assumed_cost_per_unit_usd: number; priority_counts: Record<Priority, number>; simulated_exposure_usd: number; exposure_units: Record<string, number>; shared_resources: { kind: string; label: string; resource_node_id: string; batch_count: number }[]; assumptions: string[] };

export const apiBase = (import.meta.env.VITE_API_BASE_URL || "/api").replace(/\/+$/, "");

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isPage(value: unknown): value is Page<unknown> {
  return isRecord(value) && Array.isArray(value.items) && typeof value.total === "number" && typeof value.total_pages === "number";
}

export function isOverview(value: unknown): value is FactoryOverview {
  return isRecord(value) && isRecord(value.data) && isRecord(value.data.counts) &&
    Array.isArray(value.stages) && Array.isArray(value.quality_trend) && Array.isArray(value.recent_incidents) &&
    typeof value.anomalous_machines === "number" && typeof value.active_investigations === "number";
}

export function isImportResult(value: unknown): value is ImportResult {
  return isRecord(value) && (value.status === "imported" || value.status === "rejected") &&
    typeof value.received === "number" && typeof value.inserted === "number" && typeof value.duplicates === "number" &&
    typeof value.invalid === "number" && isRecord(value.tables) && Array.isArray(value.errors);
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function request<T>(path: string, options: RequestInit = {}, validate?: (value: unknown) => boolean): Promise<T> {
  const response = await fetch(`${apiBase}${path}`, { ...options, cache: "no-store", headers: { Accept: "application/json", ...options.headers } });
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(response.status, isRecord(data) && typeof data.detail === "string" ? data.detail : `Request failed (HTTP ${response.status})`);
  }
  if (validate ? !validate(data) : !isRecord(data)) throw new Error("The API returned an invalid response.");
  return data as T;
}

export async function importData(files?: File[]): Promise<ImportResult> {
  const body = files ? new FormData() : undefined;
  files?.forEach(file => body?.append("files", file));
  const response = await fetch(`${apiBase}${files ? "/data/import" : "/demo/load"}`, { method: "POST", body, headers: { Accept: "application/json" }, signal: AbortSignal.timeout(180_000) });
  const data: unknown = await response.json().catch(() => null);
  if (isImportResult(data)) return data;
  throw new ApiError(response.status, isRecord(data) && typeof data.detail === "string" ? data.detail : `Import failed (HTTP ${response.status})`);
}

export function query(params: Record<string, string | number | boolean | null | undefined>) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => { if (value !== null && value !== undefined && value !== "") search.set(key, String(value)); });
  return search.size ? `?${search}` : "";
}

export const integer = (value: number | null | undefined) => value == null ? "—" : new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value);
export const decimal = (value: number | null | undefined) => value == null ? "—" : new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(value);
export const percent = (value: number | null | undefined) => value == null ? "—" : `${(value * 100).toFixed(2)}%`;
export const dateTime = (value: string | null | undefined) => value ? new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }).format(new Date(value)) + " UTC" : "—";
export const title = (value: string) => value.replaceAll("_", " ").replace(/^./, char => char.toUpperCase());
export const shortCode = (code: string | null) => code && code.length > 21 ? `${code.slice(0, 13)}…${code.slice(-5)}` : code ?? "—";
