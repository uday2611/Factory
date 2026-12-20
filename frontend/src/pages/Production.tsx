import { useState, type FormEvent } from "react";
import { ArrowLeft, ArrowRight, Clock3, Filter, Search, SlidersHorizontal } from "lucide-react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { InvestigationPanel } from "@/components/InvestigationPanel";
import { Empty, Failure, Loading, PageHeading, Pagination, Panel, StatusBadge } from "@/components/workspace";
import { stageNames } from "@/components/DigitalTwin";
import { dateTime, decimal, integer, isPage, query, shortCode, title, type Batch, type BatchDetail, type Page, type ProcessEvent } from "@/lib/api";
import { useResource } from "@/lib/useResource";

export function Production({ initialSearch, revision, openBatch }: { initialSearch: string; revision: number; openBatch: (id: number) => void }) {
  const [search, setSearch] = useState(initialSearch);
  const [outcome, setOutcome] = useState("");
  const [product, setProduct] = useState("");
  const [lot, setLot] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [applied, setApplied] = useState({ search: initialSearch, outcome: "", product_code: "", lot_code: "", released_from: "", released_to: "" });
  const [page, setPage] = useState(1);
  const batches = useResource<Page<Batch>>(`/batches${query({ ...applied, page, page_size: 15 })}`, revision, isPage);
  function filter(event: FormEvent) {
    event.preventDefault(); setPage(1);
    setApplied({ search: search.trim(), outcome, product_code: product.trim(), lot_code: lot.trim(), released_from: from ? `${from}T00:00:00Z` : "", released_to: to ? `${to}T23:59:59.999Z` : "" });
  }
  function clear() {
    setSearch(""); setOutcome(""); setProduct(""); setLot(""); setFrom(""); setTo(""); setPage(1);
    setApplied({ search: "", outcome: "", product_code: "", lot_code: "", released_from: "", released_to: "" });
  }
  return <>
    <PageHeading title="Production explorer" detail="Search production batches, trace every manufacturing stage and inspect quality outcomes." />
    <Panel title="Production batches" detail="Filter persisted manufacturing records" action={<SlidersHorizontal size={19} className="text-slate-400" />}>
      <form onSubmit={filter} className="filters" aria-label="Batch filters">
        <label className="filter-search">Search batches<div className="input-icon"><Search size={17} /><input value={search} onChange={event => setSearch(event.target.value)} maxLength={100} placeholder="Batch, product or lot code" /></div></label>
        <label>Inspection result<select value={outcome} onChange={event => setOutcome(event.target.value)}><option value="">All outcomes</option><option value="pass">Passed</option><option value="fail">Failed</option><option value="inconclusive">Inconclusive</option><option value="uninspected">Uninspected</option></select></label>
        <label>Product code<input value={product} maxLength={100} onChange={event => setProduct(event.target.value)} placeholder="Any product" /></label>
        <label>Material lot<input value={lot} maxLength={100} onChange={event => setLot(event.target.value)} placeholder="Any lot" /></label>
        <label>Released from<input type="date" value={from} max={to || undefined} onChange={event => setFrom(event.target.value)} /></label>
        <label>Released to<input type="date" value={to} min={from || undefined} onChange={event => setTo(event.target.value)} /></label>
        <div className="filter-actions"><Button type="submit"><Filter size={15} /> Apply filters</Button><Button variant="outline" onClick={clear}>Clear</Button></div>
      </form>
      {batches.result.status === "loading" ? <Loading /> : batches.result.status === "error" ? <Failure message={batches.result.message} retry={batches.retry} /> : <>
        {batches.result.data.items.length ? <div className="table-scroll"><table><thead><tr><th>Batch ID</th><th>Product</th><th>Material lot</th><th>Quantity</th><th>Released (UTC)</th><th>Inspection</th><th><span className="sr-only">Open</span></th></tr></thead><tbody>{batches.result.data.items.map(row => <tr key={row.id}><td><button className="text-link mono" title={row.batch_code} onClick={() => openBatch(row.id)}>{shortCode(row.batch_code)}</button><small className="block text-slate-500">#{row.id}</small></td><td>{row.product_code}</td><td className="mono" title={row.lot_code ?? ""}>{shortCode(row.lot_code)}</td><td>{integer(row.quantity)} {row.unit}</td><td>{dateTime(row.released_at)}</td><td><StatusBadge status={row.inspection_outcome} /></td><td><button className="icon-button" onClick={() => openBatch(row.id)} aria-label={`Open batch ${row.id}`}><ArrowRight size={17} /></button></td></tr>)}</tbody></table></div> : <Empty heading="No matching batches" description="Change the filters or import manufacturing records." action={<Button variant="outline" onClick={clear}>Clear filters</Button>} />}
        <Pagination page={page} pages={batches.result.data.total_pages} total={batches.result.data.total} onChange={setPage} />
      </>}
    </Panel>
  </>;
}

function Timeline({ events, active, select }: { events: ProcessEvent[]; active: number | null; select: (id: number) => void }) {
  return <div className="timeline">{events.map(event => <button key={event.id} className={`timeline-event ${active === event.id ? "active" : ""}`} onClick={() => select(event.id)} aria-pressed={active === event.id}><span className="timeline-dot"><Clock3 size={16} /></span><span><strong>{stageNames[event.stage_id ?? 0] ?? title(event.operation)}</strong><small>{event.machine_code} · {dateTime(event.started_at)}</small><small>{event.ended_at ? `Completed ${dateTime(event.ended_at)}` : "Completion unavailable"} · Source #{event.source_record_id}</small></span><ArrowRight size={16} className="ml-auto shrink-0" /></button>)}</div>;
}

function TelemetryChart({ event }: { event: ProcessEvent }) {
  const parameters = [...new Set(event.measurements.map(row => row.parameter))];
  const [selection, setSelection] = useState(parameters[0] ?? "");
  const parameter = parameters.includes(selection) ? selection : parameters[0];
  const rows = event.measurements.filter(item => item.parameter === parameter).sort((a, b) => (a.observed_at ?? "").localeCompare(b.observed_at ?? ""));
  const unit = rows[0]?.unit ?? "";
  return <Panel title="Process telemetry" detail={`${stageNames[event.stage_id ?? 0] ?? title(event.operation)} · ${event.machine_code}`}>
    {!parameters.length ? <Empty heading="No scalar sensor measurements" description="Inspect material or quality records for this stage." /> : <div className="telemetry-chart"><label className="chart-selector">Parameter<select value={parameter} onChange={e => setSelection(e.target.value)}>{parameters.map(item => <option key={item} value={item}>{title(item)}</option>)}</select></label><div role="img" aria-label={`${title(parameter)} time series in ${unit}`}><ResponsiveContainer width="100%" height={250}><LineChart data={rows} margin={{ top: 15, right: 18, left: 6, bottom: 5 }}><CartesianGrid strokeDasharray="3 5" vertical={false} /><XAxis dataKey="observed_at" tickFormatter={value => String(value).slice(11, 19)} tick={{ fontSize: 10 }} minTickGap={16} /><YAxis domain={["auto", "auto"]} tick={{ fontSize: 11 }} width={55} unit={` ${unit}`} /><Tooltip labelFormatter={value => dateTime(String(value))} formatter={value => [typeof value === "number" ? `${decimal(value)} ${unit}` : "—", title(parameter)]} /><Line type="linear" dataKey="value" stroke="#0284c7" strokeWidth={2.5} dot={{ r: 3 }} isAnimationActive={false} /></LineChart></ResponsiveContainer></div><details className="chart-data"><summary>View recorded readings ({rows.length})</summary><div className="table-scroll"><table><thead><tr><th>Observed</th><th>Value</th><th>Source</th></tr></thead><tbody>{rows.map(row => <tr key={row.id}><td>{dateTime(row.observed_at)}</td><td>{decimal(row.value)} {row.unit}</td><td>#{row.source_record_id}</td></tr>)}</tbody></table></div></details></div>}
  </Panel>;
}

export function BatchView({ batchId, revision, back, onCreated }: { batchId: string; revision: number; back: () => void; onCreated: () => void }) {
  const detail = useResource<BatchDetail>(`/batches/${encodeURIComponent(batchId)}`, revision);
  const [selected, setSelected] = useState<number | null>(null);
  if (detail.result.status === "loading") return <><PageHeading title="Batch details" detail="Loading production history" /><Loading /></>;
  if (detail.result.status === "error") return <><PageHeading title="Batch details" detail="Production explorer"><Button variant="outline" onClick={back}><ArrowLeft size={16} /> Back to batches</Button></PageHeading><Failure message={detail.result.message} retry={detail.retry} /></>;
  const batch = detail.result.data;
  const event = batch.process_events.find(row => row.id === selected) ?? batch.process_events.find(row => row.measurements.length > 0) ?? batch.process_events[0];
  return <>
    <PageHeading title={`Batch #${batch.id}`} detail={batch.batch_code}><Button variant="outline" onClick={back}><ArrowLeft size={16} /> Back to batches</Button><StatusBadge status={batch.inspection_outcome} /></PageHeading>
    <div className="batch-summary"><div><span>Product</span><strong>{batch.product_code}</strong></div><div><span>Quantity</span><strong>{integer(batch.quantity)} {batch.unit}</strong></div><div><span>Material lot</span><strong className="mono" title={batch.lot_code ?? ""}>{shortCode(batch.lot_code)}</strong></div><div><span>Released</span><strong>{dateTime(batch.released_at)}</strong></div><div><span>Completed</span><strong>{dateTime(batch.completed_at)}</strong></div></div>
    <div className="two-panel"><Panel title="Production timeline" detail="Chronological process events · select a stage">{batch.process_events.length ? <Timeline events={batch.process_events} active={event?.id ?? null} select={setSelected} /> : <Empty heading="No process events recorded" />}</Panel>{event ? <TelemetryChart key={event.id} event={event} /> : <Panel title="Process telemetry"><Empty /></Panel>}</div>
    {batch.material_lot && <Panel title="Incoming material" detail={batch.material_lot.material_code}><div className="telemetry-grid p-4"><div className="telemetry-tile"><span>Sulfur</span><strong>{decimal(batch.material_lot.sulfur_pct)} %</strong></div><div className="telemetry-tile"><span>Carbon</span><strong>{decimal(batch.material_lot.carbon_pct)} %</strong></div><div className="telemetry-tile"><span>Hardness</span><strong>{decimal(batch.material_lot.hardness_hb)} HB</strong></div></div></Panel>}
    <Panel title="Inspection results" detail="Recorded final quality observations">{batch.inspections.length ? <div className="table-scroll"><table><thead><tr><th>Inspection</th><th>Outcome</th><th>Inspected</th><th>Defective</th><th>Hardness (HV)</th><th>Max dimension error (mm)</th><th>Timestamp</th></tr></thead><tbody>{batch.inspections.map(item => <tr key={item.id}><td className="mono" title={item.inspection_code}>{shortCode(item.inspection_code)}</td><td><StatusBadge status={item.outcome} /></td><td>{integer(item.inspected_units)}</td><td>{integer(item.defective_units)}</td><td>{decimal(item.average_hardness_hv)}</td><td>{decimal(item.max_dimension_error_mm)}</td><td>{dateTime(item.inspected_at)}</td></tr>)}</tbody></table></div> : <Empty heading="No inspection results recorded" />}</Panel>
    <InvestigationPanel key={batch.id} batch={batch} revision={revision} onCreated={onCreated} />
  </>;
}
