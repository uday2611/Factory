export type HealthResponse =
  | { status: "ok"; service: "factorytrace-ai"; database: "connected" }
  | { status: "degraded"; service: "factorytrace-ai"; database: "unavailable" };

function isHealthResponse(value: unknown): value is HealthResponse {
  if (typeof value !== "object" || value === null) return false;
  if (!("status" in value) || !("service" in value) || !("database" in value)) return false;
  return value.service === "factorytrace-ai" &&
    ((value.status === "ok" && value.database === "connected") ||
      (value.status === "degraded" && value.database === "unavailable"));
}

export async function fetchHealth(signal: AbortSignal): Promise<HealthResponse> {
  const baseUrl = (import.meta.env.VITE_API_BASE_URL || "/api").replace(/\/+$/, "");
  const response = await fetch(`${baseUrl}/health`, {
    signal,
    cache: "no-store",
    headers: { Accept: "application/json" },
  });
  if (response.status !== 200 && response.status !== 503) {
    throw new Error("Unexpected health response");
  }
  const data: unknown = await response.json();
  if (!isHealthResponse(data) ||
      (response.status === 200 ? data.status !== "ok" : data.status !== "degraded")) {
    throw new Error("Invalid health response");
  }
  return data;
}
