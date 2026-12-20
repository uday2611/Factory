import { lazy, Suspense, useState } from "react";
import { Button } from "@/components/ui/button";
import { Empty, Failure, Loading, Panel } from "@/components/workspace";
import { dateTime, isPage, query, request, title, type Incident, type Investigation, type Lineage, type Page, type BatchDetail } from "@/lib/api";
import { useResource } from "@/lib/useResource";

const LineageGraph = lazy(() => import("./LineageGraph"));

export function InvestigationPanel({ batch, revision, onCreated }: { batch: BatchDetail; revision: number; onCreated: () => void }) {
  const [created, setCreated] = useState<Investigation | null>(null);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState("");
  const [showGraph, setShowGraph] = useState(false);
  const [showLineage, setShowLineage] = useState(false);
  const defect = batch.inspections.some(row => row.outcome === "fail" || (row.defective_units ?? 0) > 0);
  const incidents = useResource<Page<Incident>>(defect ? `/incidents${query({ search: batch.batch_code, page_size: 50 })}` : null, revision, isPage);
  const latest = incidents.result.status === "ready" ? incidents.result.data.items.find(row => row.batch_id === batch.id && row.latest_investigation_id)?.latest_investigation_id : null;
  const existing = useResource<Investigation>(latest && !created ? `/investigations/${latest}` : null, revision);
  const investigation = created ?? (latest && existing.result.status === "ready" ? existing.result.data : null);
  const graph = useResource<{ graph: Lineage }>(showGraph && investigation ? `/investigations/${investigation.id}/graph` : null);
  const lineage = useResource<Lineage>(showLineage ? `/lineage/${batch.id}?direction=both&related_limit=4&max_nodes=120` : null, revision);

  async function investigate() {
    setCreating(true); setCreateError("");
    try {
      const result = await request<Investigation>("/investigations", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ batch_id: batch.id }), signal: AbortSignal.timeout(180_000) });
      setCreated(result); onCreated();
    } catch (error) { setCreateError(error instanceof Error ? error.message : "Investigation failed."); }
    finally { setCreating(false); }
  }
  return <>
    <Panel title="Production lineage" detail="Directed relationships behind the selected batch" action={<Button variant="outline" onClick={() => setShowLineage(value => !value)}>{showLineage ? "Hide lineage" : "Explore lineage"}</Button>}>
      {showLineage && (lineage.result.status === "loading" ? <Loading label="Reconstructing production lineage…" /> : lineage.result.status === "error" ? <Failure message={lineage.result.message} retry={lineage.retry} /> : <Suspense fallback={<Loading />}><LineageGraph graph={lineage.result.data} /></Suspense>)}
    </Panel>
    {defect && <Panel title="Root-cause investigation" detail="Ranked evidence from the recorded upstream production history" action={<Button disabled={creating} onClick={investigate}>{creating ? "Investigating…" : investigation ? "Re-run investigation" : "Run investigation"}</Button>}>
      {createError && <Failure message={createError} />}
      {creating && <Loading label="Ranking evidence and saving the investigation…" />}
      {!investigation && !creating && !createError && (incidents.result.status === "loading" || latest && existing.result.status === "loading" ? <Loading /> : incidents.result.status === "error" ? <Failure message={incidents.result.message} retry={incidents.retry} /> : latest && existing.result.status === "error" ? <Failure message={existing.result.message} retry={existing.retry} /> : <Empty heading="Investigation awaiting review" description="Run the backend analysis for this observed defective batch." />)}
      {investigation && <div className="investigation-content"><div className="info-callout"><div><strong>Investigation #{investigation.id} · {title(investigation.decision)}</strong><p>Cutoff {dateTime(investigation.cutoff_at)} · {investigation.score_kind}. Observational evidence requires human verification.</p><a className="text-link mt-2" href={`#/investigation?id=${investigation.id}`}>Open investigation workspace →</a></div><Button variant="outline" onClick={() => setShowGraph(value => !value)}>{showGraph ? "Hide graph" : "View saved graph"}</Button></div>
        {!investigation.candidates.length && <Empty heading="Insufficient evidence" description="The ranker found no supported hypotheses." />}
        {investigation.candidates.map(candidate => <details className="candidate" key={candidate.rank}><summary><span className="candidate-rank">{candidate.rank}</span><span><strong>{candidate.name}</strong><small>{candidate.stage_name}</small></span><span className={`badge ${candidate.actionable ? "warn" : "neutral"}`}>{candidate.score.toFixed(3)} support</span></summary><div className="candidate-details"><p>{candidate.explanation}</p><h4>Score contributions</h4><div className="table-scroll"><table><thead><tr><th>Component</th><th>Value</th><th>Weighted contribution</th></tr></thead><tbody>{candidate.score_contributions.map(row => <tr key={row.component}><td title={row.explanation}>{title(row.component)}</td><td>{row.value.toFixed(3)}</td><td>{row.weighted_contribution.toFixed(3)}</td></tr>)}</tbody></table></div><h4>Supporting evidence</h4><ul>{candidate.supporting_evidence.map((evidence, i) => <li key={i}>{evidence.summary} <small>Source IDs ({evidence.source_record_ids.length})</small></li>)}</ul><h4>Conflicting evidence</h4><ul>{candidate.conflicting_evidence.length ? candidate.conflicting_evidence.map((evidence, i) => <li key={i}>{evidence.summary}</li>) : <li>No conflicting records returned.</li>}</ul><h4>Uncertainty · {candidate.uncertainty.level}</h4><p>{candidate.uncertainty.reasons.join(" ")}</p><h4>Human verification</h4><p>{candidate.verification_procedure}</p><details><summary>Original source record IDs ({candidate.source_record_ids.length}) and related batch IDs ({candidate.related_batch_ids.length})</summary><p className="break-words mono text-xs">{candidate.source_record_ids.join(", ")}</p><p className="break-words mono text-xs">{candidate.related_batch_ids.join(", ")}</p></details></div></details>)}
        {showGraph && (graph.result.status === "loading" ? <Loading /> : graph.result.status === "error" ? <Failure message={graph.result.message} retry={graph.retry} /> : <Suspense fallback={<Loading />}><LineageGraph graph={graph.result.data.graph} /></Suspense>)}
      </div>}
    </Panel>}
  </>;
}
