import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "@/App";
import { isImportResult, isOverview } from "@/lib/api";

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const healthy = () => json({ status: "ok", service: "factorytrace-ai", database: "connected" });
const emptyOverview = {
  data: { has_data: false, counts: { production_batches: 0, material_lots: 0, inspection_results: 0 }, observations: {}, last_imported_at: null, passed_inspections: 0, failed_inspections: 0, inspected_units: 0, defective_units: 0 },
  observed_at: null, anomalous_machines: 0, monitored_machines: 0, active_investigations: 0, defect_rate: null, quality_trend: [], stages: [], recent_incidents: [],
};
function mockApi(health: () => Promise<Response> | Response, overview = emptyOverview) {
  window.location.hash = "/overview";
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/health") ? health() : json(overview)));
}

describe("Factory workspace connectivity", () => {
  it("shows real healthy response and empty manufacturing records", async () => {
    mockApi(healthy);
    render(<App />);
    expect(await screen.findByText("Operational")).toBeInTheDocument();
    expect(screen.getByText("SQLite connected")).toBeInTheDocument();
    expect(await screen.findByText("No observations imported")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Factory overview" })).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith("/api/health", expect.objectContaining({ headers: { Accept: "application/json" } }));
  });
  it("distinguishes database downtime from an unreachable API", async () => {
    mockApi(() => json({ status: "degraded", service: "factorytrace-ai", database: "unavailable" }, 503));
    render(<App />);
    expect(await screen.findByText("Database unavailable")).toBeInTheDocument();
    expect(screen.getByText("API reachable")).toBeInTheDocument();
  });
  it("retries a failed health request", async () => {
    const health = vi.fn().mockRejectedValueOnce(new TypeError("Network error")).mockImplementation(healthy);
    mockApi(health);
    render(<App />);
    expect(await screen.findByText("API unreachable")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh service health" }));
    expect(await screen.findByText("Operational")).toBeInTheDocument();
  });
  it("rejects malformed health responses", async () => {
    mockApi(() => json({ status: "ok", database: "connected" }));
    render(<App />);
    expect(await screen.findByText("API unreachable")).toBeInTheDocument();
  });
  it("does not fabricate dashboard counts when the API response is invalid", async () => {
    mockApi(healthy);
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/health") ? healthy() : json({ data: {} })));
    render(<App />);
    expect(await screen.findByText("The API returned an invalid response.")).toBeInTheDocument();
    expect(screen.queryByText("Production batches")).not.toBeInTheDocument();
    expect(isOverview({ data: {} })).toBe(false);
  });
  it("shows actual imported count and routes a global batch search", async () => {
    mockApi(healthy, { ...emptyOverview, data: { ...emptyOverview.data, has_data: true, counts: { ...emptyOverview.data.counts, production_batches: 1234 } } });
    render(<App />);
    expect(await screen.findByText("1,234")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Global batch search" }), { target: { value: "BAT-synthetic" } });
    fireEvent.click(screen.getByRole("button", { name: "Search batches" }));
    await waitFor(() => expect(window.location.hash).toContain("/production?search=BAT-synthetic"));
  });
  it("recognizes actual import validation result contracts", () => {
    expect(isImportResult({ status: "rejected", received: 1, inserted: 0, duplicates: 0, invalid: 1, tables: {}, errors: [{ message: "Invalid" }] })).toBe(true);
    expect(isImportResult({ status: "imported" })).toBe(false);
  });
});
