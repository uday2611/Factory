import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Empty, Failure, Loading, PageHeading, Pagination, Panel, StatusBadge } from "@/components/workspace";
import { SourceInspector } from "@/components/SourceInspector";
import { dateTime, decimal, integer, query, shortCode, title, type Impact, type Incident, type Priority } from "@/lib/api";
import { useResource } from "@/lib/useResource";
import { IncidentPicker } from "./InvestigationWorkspace";

const priorities: { key: Priority; label: string; tone: string }[] = [
  { key: "higher_inspection_priority", label: "Higher inspection priority", tone: "bad" },
  { key: "further_investigation_required", label: "Further investigation required", tone: "warn" },
  { key: "lower_observed_risk", label: "Lower observed risk", tone: "good" },
];
const money = (value: number) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(value);

function ImpactReport({ id, openWorkspace, openBatch }: { id: number; openWorkspace: (id: number) => void; openBatch: (id: number) => void }) {
  const [window, setWindow] = useState("60");
  const [cost, setCost] = useState("5");
  const [applied, setApplied] = useState({ window_minutes: 60, cost_per_unit: 5 });
  const [page, setPage] = useState(1);
  const [sourceIds, setSourceIds] = useState<number[]>([]);
  const report = useResource<Impact>(`/investigations/${id}/impact${query({ ...applied, page, page_size: 15 })}`);
  return <>
    <PageHeading title="Impact analysis" detail={`Cross-batch inspection priorities for investigation #${id}`}><Button variant="outline" onClick={() => openWorkspace(id)}>Return to investigation</Button></PageHeading>
    <Panel title="Analysis assumptions" detail="Adjust the production-window gap and hypothetical inspection cost"><form className="filters" onSubmit={e => { e.preventDefault(); setPage(1); setApplied({ window_minutes: Number(window), cost_per_unit: Number(cost) }); }}><label>Production window (minutes)<input type="number" min={0} max={10080} required value={window} onChange={e => setWindow(e.target.value)} /></label><label>Assumed inspection cost per unit (USD)<input type="number" min={0} max={100000} step="0.01" required value={cost} onChange={e => setCost(e.target.value)} /></label><div className="flex items-end"><Button type="submit">Calculate impact</Button></div></form></Panel>
    {report.result.status === "loading" ? <Loading label="Analyzing related production records…" /> : report.result.status === "error" ? <Failure message={report.result.message} retry={report.retry} /> : (() => {
      const data = report.result.data;
      return <>
        <div className="metric-grid">{priorities.map(priority => <div className="metric-card" key={priority.key}><span className={`badge ${priority.tone}`}>{priority.label}</span><strong className="metric-value">{integer(data.priority_counts[priority.key])}</strong><span className="metric-caption">Related batches</span></div>)}<div className="metric-card"><span className="badge blue">Simulated financial exposure</span><strong className="metric-value">{money(data.simulated_exposure_usd)}</strong><span className="metric-caption">Hypothetical inspection budget</span></div></div>
        <div className="info-callout"><div><strong>{integer(data.total)} potentially affected batches · cutoff {dateTime(data.cutoff_at)}</strong><p>Inspection priority reflects observed links and evidence. An associated batch may have passed inspection or may lack an inspection result.</p><p className="mono">Analysis fingerprint {data.impact_fingerprint.slice(0, 20)}</p></div></div>
        <Panel title="Potentially affected batches" detail="Sorted by inspection priority and stable batch ID">{data.items.length ? <div className="table-scroll"><table><thead><tr><th>Batch</th><th>Priority</th><th>Observed inspection</th><th>Shared resources / flags</th><th>Simulated exposure</th></tr></thead><tbody>{data.items.map(row => { const priority = priorities.find(item => item.key === row.priority)!; return <tr key={row.batch_id}><td><button className="text-link mono" onClick={() => openBatch(row.batch_id)} title={row.batch_code}>{shortCode(row.batch_code)} · #{row.batch_id}</button><small className="block">{decimal(row.quantity)} {row.unit}</small></td><td><span className={`badge ${priority.tone}`}>{priority.label}</span></td><td>{row.inspection_outcome ? <StatusBadge status={row.inspection_outcome} /> : <span className="badge neutral">Unavailable at cutoff</span>}</td><td><details><summary>{row.matches.length} links · {row.anomalies.length} range flags</summary><ul className="list-disc pl-4 space-y-1 my-2">{row.reasons.map((reason, i) => <li key={i}>{reason}</li>)}</ul>{row.anomalies.map(flag => <p key={flag.id} className="text-red-700">{flag.label}</p>)}<button className="text-link" onClick={() => setSourceIds(row.source_record_ids)}>Inspect original records</button></details></td><td>{money(row.simulated_exposure_usd)}</td></tr>; })}</tbody></table></div> : <Empty heading="No connected batches at the investigation cutoff" description="Available evidence does not identify any shared production resources." />}<Pagination page={page} pages={data.total_pages} total={data.total} onChange={setPage} /></Panel>
        <Panel title="Original impact evidence">{sourceIds.length ? <SourceInspector key={sourceIds.join(",")} ids={sourceIds} /> : <Empty heading="Select a related batch's evidence" />}</Panel>
        <Panel title="Shared production resources" detail="Counts across all matched batches, including other pages">{data.shared_resources.length ? <div className="table-scroll"><table><thead><tr><th>Resource</th><th>Relationship</th><th>Associated batches</th></tr></thead><tbody>{data.shared_resources.map(row => <tr key={`${row.kind}:${row.resource_node_id}`}><td>{row.label}</td><td>{title(row.kind)}</td><td>{integer(row.batch_count)}</td></tr>)}</tbody></table></div> : <Empty heading="No shared resources" />}</Panel>
        <Panel title="Explicit financial and evidence assumptions" detail={`Assumed ${money(data.assumed_cost_per_unit_usd)} / production unit; window ${data.window_minutes} minutes`}><div className="p-4 space-y-2 text-sm text-slate-600"><p>Units included in hypothetical budget: {Object.entries(data.exposure_units).map(([unit, count]) => `${decimal(count)} ${unit}`).join(", ") || "0"}</p><ul className="list-disc pl-5 space-y-2">{data.assumptions.map(item => <li key={item}>{item}</li>)}</ul></div></Panel>
      </>;
    })()}
  </>;
}

export function ImpactAnalysis({ id, select, openWorkspace, openBatch }: { id: number | null; select: (incident: Incident) => void; openWorkspace: (id: number) => void; openBatch: (id: number) => void }) {
  return id ? <ImpactReport key={id} id={id} openWorkspace={openWorkspace} openBatch={openBatch} /> : <><PageHeading title="Impact analysis" detail="Identify potentially affected batches through shared production resources and observed evidence." /><IncidentPicker savedOnly select={select} /></>;
}
