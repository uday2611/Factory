import { lazy, Suspense, useState } from "react";
import { ArrowRight, ClipboardCheck, Crosshair, FileSearch } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, Failure, Loading, PageHeading, Panel, Pagination, StatusBadge } from "@/components/workspace";
import { SourceInspector } from "@/components/SourceInspector";
import { dateTime, integer, isPage, query, request, shortCode, title, type BatchDetail, type Candidate, type Incident, type Investigation, type Lineage, type Page, type Review } from "@/lib/api";
import { useResource } from "@/lib/useResource";

const LineageGraph = lazy(() => import("@/components/LineageGraph"));

export function IncidentPicker({ savedOnly = false, select }: { savedOnly?: boolean; select: (incident: Incident) => void }) {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [applied, setApplied] = useState("");
  const incidents = useResource<Page<Incident>>(`/incidents${query({ page, page_size: 15, search: applied, investigated: savedOnly ? true : undefined })}`, 0, isPage);
  return <Panel title={savedOnly ? "Select a saved investigation" : "Select an observed defect"} detail="Choose a recorded incident to begin or resume review.">
    <form className="flex gap-2 flex-wrap p-4" onSubmit={e => { e.preventDefault(); setPage(1); setApplied(search.trim()); }}><input aria-label="Search incidents" placeholder="Batch or defect code" maxLength={100} value={search} onChange={e => setSearch(e.target.value)} /><Button type="submit">Search</Button></form>
    {incidents.result.status === "loading" ? <Loading /> : incidents.result.status === "error" ? <Failure message={incidents.result.message} retry={incidents.retry} /> : <>
      {incidents.result.data.items.length ? <div className="table-scroll"><table><thead><tr><th>Defective batch</th><th>Affected units</th><th>Inspection</th><th>Investigation</th><th>Action</th></tr></thead><tbody>{incidents.result.data.items.map(row => <tr key={row.defect_id}><td className="mono" title={row.batch_code}>{shortCode(row.batch_code)} · #{row.batch_id}</td><td>{integer(row.affected_units)}</td><td>{dateTime(row.inspected_at)}</td><td>{row.latest_investigation_id ? `#${row.latest_investigation_id}` : "Pending"}</td><td><Button variant="outline" onClick={() => select(row)}>{row.latest_investigation_id ? "Open workspace" : "Investigate"} <ArrowRight size={14} /></Button></td></tr>)}</tbody></table></div> : <Empty heading="No matching incidents" />}
      <Pagination page={page} pages={incidents.result.data.total_pages} total={incidents.result.data.total} onChange={setPage} />
    </>}
  </Panel>;
}

function ReviewEditor({ review, onSaved }: { review: Review; onSaved: () => void }) {
  const [status, setStatus] = useState(review.status);
  const [note, setNote] = useState(review.note);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    setSaving(true); setError("");
    try { await request<Review>(`/investigations/${review.investigation_id}/review`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status, note }) }); onSaved(); }
    catch (err) { setError(err instanceof Error ? err.message : "Review update failed"); }
    finally { setSaving(false); }
  }
  return <div className="review-form"><span className={`badge ${review.status === "reviewed" ? "good" : "warn"}`}><ClipboardCheck size={14} /> {title(review.status)}</span><label>Human review status<select value={status} onChange={e => setStatus(e.target.value as Review["status"])}><option value="pending">Pending</option><option value="in_review">In review</option><option value="reviewed">Reviewed</option></select></label><label>Review note<textarea value={note} maxLength={2000} onChange={e => setNote(e.target.value)} rows={3} placeholder="Record verification findings or next actions" /></label><Button disabled={saving} onClick={() => void save()}>{saving ? "Saving…" : "Save review"}</Button>{error && <p role="alert" className="text-red-700">{error}</p>}<p className="text-xs text-slate-500">Last updated {dateTime(review.updated_at)}. Review status reflects a human workflow.</p></div>;
}

function CandidateReview({ candidate, inspect }: { candidate: Candidate; inspect: (ids: number[]) => void }) {
  return <details className="candidate" open={candidate.rank === 1}>
    <summary><span className="candidate-rank">{candidate.rank}</span><span><strong>{candidate.name}</strong><small>{candidate.stage_name}</small></span><span className={`badge ${candidate.actionable ? "warn" : "neutral"}`}>{candidate.score.toFixed(3)} support</span></summary>
    <div className="candidate-details"><p>{candidate.explanation}</p><h4>Individual score contributions</h4><div className="table-scroll"><table><thead><tr><th>Component</th><th>Value</th><th>Weight</th><th>Contribution</th></tr></thead><tbody>{candidate.score_contributions.map(row => <tr key={row.component}><td>{title(row.component)}<small>{row.explanation}</small></td><td>{row.value.toFixed(3)}</td><td>{row.weight.toFixed(2)}</td><td>{row.weighted_contribution.toFixed(3)}</td></tr>)}</tbody></table></div>
      {([{ name: "Supporting evidence", items: candidate.supporting_evidence }, { name: "Conflicting evidence", items: candidate.conflicting_evidence }] as const).map(group => <div key={group.name}><h4>{group.name}</h4>{group.items.length ? group.items.map((item, index) => <div className="evidence-row" key={index}><p><strong>{title(item.kind)}</strong> · {item.summary}</p><button className="text-link" disabled={!item.source_record_ids.length} onClick={() => inspect(item.source_record_ids)}>Inspect {item.source_record_ids.length} source records <FileSearch size={14} /></button></div>) : <p>No records returned.</p>}</div>)}
      <h4>Uncertainty · {candidate.uncertainty.level}</h4><p>{candidate.uncertainty.reasons.join(" ")}</p><h4>Human verification</h4><p>{candidate.verification_procedure}</p>
    </div>
  </details>;
}

function SavedWorkspace({ id, openBatch, openImpact }: { id: number; openBatch: (id: number) => void; openImpact: (id: number) => void }) {
  const audit = useResource<Investigation>(`/investigations/${id}`);
  const data = audit.result.status === "ready" ? audit.result.data : null;
  const batch = useResource<BatchDetail>(data ? `/batches/${data.batch_id}` : null);
  const graph = useResource<{ graph: Lineage }>(`/investigations/${id}/graph`);
  const review = useResource<Review>(`/investigations/${id}/review`);
  const [sources, setSources] = useState<number[]>([]);
  if (audit.result.status === "loading") return <Loading label="Loading saved investigation…" />;
  if (audit.result.status === "error") return <Failure message={audit.result.message} retry={audit.retry} />;
  const investigation = audit.result.data;
  const record = batch.result.status === "ready" ? batch.result.data : null;
  const inspection = record?.inspections.find(item => item.id === investigation.inspection_id);
  return <>
    <PageHeading title={`Investigation #${id}`} detail={`Batch ${investigation.batch_code}`}><Button variant="outline" onClick={() => openBatch(investigation.batch_id)}>Batch details</Button><a className="download-link" href={`#/tools?id=${id}`}>What-if, copilot & reports</a><Button onClick={() => openImpact(id)}><Crosshair size={17} /> Impact analysis</Button></PageHeading>
    <div className="two-panel"><Panel title="Incident summary" detail={`Observed quality defect #${investigation.defect_id ?? "—"}`} action={<StatusBadge status="fail" />}>
      {batch.result.status === "loading" ? <Loading /> : batch.result.status === "error" ? <Failure message={batch.result.message} retry={batch.retry} /> : <div className="batch-summary p-4"><div><span>Selected batch</span><strong>#{investigation.batch_id}</strong></div><div><span>Product</span><strong>{record?.product_code}</strong></div><div><span>Quantity</span><strong>{integer(record?.quantity)} {record?.unit}</strong></div><div><span>Defective units at cutoff</span><strong>{integer(inspection?.defective_units)}</strong></div><div><span>Inspection cutoff</span><strong>{dateTime(investigation.cutoff_at)}</strong></div><div><span>Decision</span><strong>{title(investigation.decision)}</strong></div></div>}
      <p className="panel-footnote">{investigation.score_kind} · Method {investigation.method_version} · Model {investigation.model_context.model_version.slice(0, 12)} · Audit {investigation.fingerprint.slice(0, 16)}</p>
    </Panel><Panel title="Human review" detail="Record the review status and verification notes">{review.result.status === "loading" ? <Loading /> : review.result.status === "error" ? <Failure message={review.result.message} retry={review.retry} /> : <ReviewEditor key={review.result.data.updated_at ?? "initial"} review={review.result.data} onSaved={review.retry} />}</Panel></div>
    <Panel title="Focused production lineage" detail="Select a node, zoom, pan or filter to inspect its original observed records">{graph.result.status === "loading" ? <Loading /> : graph.result.status === "error" ? <Failure message={graph.result.message} retry={graph.retry} /> : <Suspense fallback={<Loading />}><LineageGraph graph={graph.result.data.graph} /></Suspense>}</Panel>
    <Panel title="Ranked candidate root causes" detail="Relative evidence support · requires human verification" action={<span className="badge blue">{investigation.candidates.length} candidates</span>}><div className="investigation-content">{investigation.decision === "insufficient_evidence" && <Empty heading="Insufficient evidence" description="No actionable hypothesis was established. Review the available original observations." />}{investigation.candidates.map(candidate => <CandidateReview key={candidate.rank} candidate={candidate} inspect={setSources} />)}</div></Panel>
    <Panel title="Original record inspection" detail="Select supporting or conflicting evidence above to inspect its persisted source payload">{sources.length ? <SourceInspector key={sources.join(",")} ids={sources} /> : <Empty heading="Select candidate evidence" />}</Panel>
    <Panel title="Related production events" detail="Process events in the focused saved graph">{graph.result.status === "ready" ? <div className="table-scroll"><table><thead><tr><th>Process event</th><th>Source records</th><th>Record inspection</th></tr></thead><tbody>{graph.result.data.graph.elements.nodes.filter(node => node.data.type === "process_event").map(({ data: node }) => <tr key={node.id}><td>{node.label}</td><td>{node.source_record_ids.join(", ") || "—"}</td><td><button className="text-link" onClick={() => setSources(node.source_record_ids)}>Inspect original</button></td></tr>)}</tbody></table></div> : <p className="panel-footnote">Saved graph records unavailable.</p>}</Panel>
    <Panel title="Investigation limitations"><ul className="list-disc pl-8 p-4 text-sm text-slate-600 space-y-2">{investigation.limitations.map(item => <li key={item}>{item}</li>)}</ul></Panel>
  </>;
}

function NewInvestigation({ batchId, onOpen }: { batchId: string; onOpen: (id: number) => void }) {
  const batch = useResource<BatchDetail>(`/batches/${encodeURIComponent(batchId)}`);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run() {
    setBusy(true); setError("");
    try { const data = await request<Investigation>("/investigations", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ batch_id: batchId }), signal: AbortSignal.timeout(180_000) }); onOpen(data.id); }
    catch (err) { setError(err instanceof Error ? err.message : "Investigation failed"); }
    finally { setBusy(false); }
  }
  return <Panel title={`Investigate batch ${batchId}`} detail="Create the audited snapshot using the current model and recorded observations">{batch.result.status === "loading" ? <Loading /> : batch.result.status === "error" ? <Failure message={batch.result.message} retry={batch.retry} /> : <div className="p-4 space-y-3"><p>{batch.result.data.batch_code} · {batch.result.data.product_code}</p><StatusBadge status={batch.result.data.inspection_outcome} /><div><Button disabled={busy || !batch.result.data.inspections.some(item => item.outcome === "fail" || (item.defective_units ?? 0) > 0)} onClick={() => void run()}>{busy ? "Investigating…" : "Run investigation"}</Button></div>{busy && <Loading label="Analyzing upstream evidence…" />}{error && <Failure message={error} />}</div>}</Panel>;
}

export function InvestigationWorkspace({ id, batchId, select, onOpen, openBatch, openImpact }: { id: number | null; batchId: string | null; select: (incident: Incident) => void; onOpen: (id: number) => void; openBatch: (id: number) => void; openImpact: (id: number) => void }) {
  return id ? <SavedWorkspace key={id} id={id} openBatch={openBatch} openImpact={openImpact} /> : <><PageHeading title="Investigation workspace" detail="Trace observed defects, review source-backed hypotheses and record human verification." />{batchId ? <NewInvestigation key={batchId} batchId={batchId} onOpen={onOpen} /> : <IncidentPicker select={select} />}</>;
}

