import { ArrowRight, CheckCircle2, RefreshCw } from "lucide-react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { StageFlow, stageNames } from "@/components/DigitalTwin";
import { Empty, IncidentTable, PageHeading, Panel } from "@/components/workspace";
import { dateTime, integer, percent, type FactoryOverview } from "@/lib/api";

export function Overview({ data, refresh, loadDemo, busy, openStage, openBatch, openIncidents }: {
  data: FactoryOverview; refresh: () => void; loadDemo: () => void; busy: boolean;
  openStage: (id: number) => void; openBatch: (id: number) => void; openIncidents: () => void;
}) {
  const total = data.data.counts.production_batches;
  const otherInspections = Math.max(0, (data.data.counts.inspection_results ?? 0) - data.data.passed_inspections - data.data.failed_inspections);
  const trend = data.quality_trend.map(day => ({ ...day, rate: day.defect_rate === null ? null : day.defect_rate * 100 }));
  const flaggedStages = data.stages.filter(stage => stage.status === "anomaly" || stage.status === "quality_alert");
  const cards = [
    { label: "Defect rate", value: data.defect_rate === null ? "—" : (data.defect_rate * 100).toFixed(2), unit: "%", info: `${integer(data.data.defective_units)} / ${integer(data.data.inspected_units)} units`, primary: true },
    { label: "Production batches", value: integer(total), unit: "", info: `${integer(data.data.counts.material_lots)} material lots`, primary: false },
    { label: "Machines with anomalies", value: integer(data.anomalous_machines), unit: "", info: `${integer(data.monitored_machines)} assessed · latest run`, primary: false },
    { label: "Active investigations", value: integer(data.active_investigations), unit: "", info: "Saved investigation records", primary: false },
  ];

  return <>
    <PageHeading
      eyebrow="NOVAFORGE COMPONENTS"
      title="Factory overview"
      detail="Production quality, stage health and recent incidents."
    >
      <Button variant="outline" onClick={refresh}><RefreshCw size={15} /> Refresh</Button>
    </PageHeading>

    {!data.data.has_data && <div className="info-callout"><div><strong>Start with the demo factory</strong><p>Import the bundled synthetic records to populate the digital twin and production explorer.</p></div><Button onClick={loadDemo} disabled={busy}>{busy ? "Importing…" : "Load demo factory"}</Button></div>}

    <section className="metrics-section" aria-label="Operational metrics">
      <div className="metrics-section-head">
        <span className="section-eyebrow">OPERATIONAL METRICS</span>
        <span className="metrics-timestamp">{data.observed_at ? `Latest inspection · ${dateTime(data.observed_at)}` : "Awaiting imported observations"}</span>
      </div>
      <div className="metric-strip">
        {cards.map(({ label, value, unit, info, primary }) => (
          <div key={label} className={`metric-card ${primary ? "metric-card-primary" : ""}`}>
            <span className="metric-label">{label}</span>
            <div className="metric-value-row">
              <strong className="metric-value">{value}</strong>
              {unit && <span className="metric-unit">{unit}</span>}
            </div>
            <span className="metric-caption">{info}</span>
          </div>
        ))}
      </div>
      <p className="metrics-note">Not reported: OEE, unit output, utilization and downtime.</p>
    </section>

    <div className="overview-chart-grid">
      <Panel
        title="Production quality trend"
        detail="Defective share of inspected units · last 14 recorded calendar days (UTC)"
        action={<span className="badge neutral">Daily · UTC</span>}
        className="overview-trend-panel"
      >
        {trend.length ? <>
          <div className="chart-wrap" role="img" aria-label="Daily observed unit defect rate over the last 14 days">
            <ResponsiveContainer width="100%" height={205}>
              <AreaChart data={trend} margin={{ left: 0, right: 16, top: 10, bottom: 0 }}>
                <defs>
                  <linearGradient id="qualityFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#1468bd" stopOpacity={0.18} />
                    <stop offset="100%" stopColor="#1468bd" stopOpacity={0.01} />
                  </linearGradient>
                </defs>
                <CartesianGrid vertical={false} stroke="#e8edf3" />
                <XAxis dataKey="date" tickFormatter={date => date.slice(5)} tick={{ fill: "#64748b", fontSize: 10.5 }} tickLine={false} axisLine={{ stroke: "#dce4ec" }} minTickGap={22} />
                <YAxis tickFormatter={value => `${value}%`} tick={{ fill: "#64748b", fontSize: 10.5 }} tickLine={false} axisLine={false} width={42} />
                <Tooltip formatter={(value, name) => [typeof value === "number" ? `${value.toFixed(3)}%` : "No inspections", name]} labelFormatter={date => String(date)} />
                <Area type="monotone" dataKey="rate" name="Defect rate" stroke="#1468bd" strokeWidth={2} fill="url(#qualityFill)" dot={{ r: 2.5, fill: "#1468bd" }} activeDot={{ r: 5 }} connectNulls={false} isAnimationActive={false} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
          <details className="chart-data">
            <summary>View daily quality data</summary>
            <div className="table-scroll">
              <table>
                <thead><tr><th>Date</th><th>Units inspected</th><th>Defective</th><th>Rate</th></tr></thead>
                <tbody>{data.quality_trend.map(day => <tr key={day.date}><td>{day.date}</td><td>{integer(day.inspected_units)}</td><td>{integer(day.defective_units)}</td><td>{percent(day.defect_rate)}</td></tr>)}</tbody>
              </table>
            </div>
          </details>
        </> : <Empty heading="No quality trend yet" description="Import inspection results to plot observed quality." />}
        <div className="inspection-outcomes-strip">
          <span className="section-eyebrow">INSPECTION OUTCOMES</span>
          <div className="inspection-outcomes-row">
            <div><span>Passed</span><strong>{integer(data.data.passed_inspections)}</strong></div>
            <div><span>Failed</span><strong>{integer(data.data.failed_inspections)}</strong></div>
            <div><span>Other</span><strong>{integer(otherInspections)}</strong></div>
          </div>
        </div>
      </Panel>

      <Panel
        title="Needs attention"
        detail="Flagged stages in the recorded simulation"
        className="overview-attention-panel"
      >
        <div className="attention-body">
          {flaggedStages.length ? (
            <ul className="attention-list" aria-label="Flagged production stages">
              {flaggedStages.map(stage => {
                const isAnomaly = stage.status === "anomaly";
                const stageNumber = String(stage.id).padStart(2, "0");
                return (
                  <li key={stage.id}>
                    <button type="button" className="attention-item" onClick={() => openStage(stage.id)}>
                      <span className={`attention-marker ${isAnomaly ? "bad" : "warn"}`} aria-hidden="true">
                        <span className="attention-marker-dot" />
                      </span>
                      <span className="attention-item-text">
                        <strong>{stageNames[stage.id] ?? stage.name}</strong>
                        <span className={`attention-status ${isAnomaly ? "bad" : "warn"}`}>
                          Stage {stageNumber} · {isAnomaly ? "Anomaly" : "Quality alert"}
                        </span>
                        <small>{isAnomaly ? "Review the recorded stage telemetry." : "Review the recorded inspection."}</small>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <div className="attention-empty">
              <CheckCircle2 size={20} className="text-emerald-600 shrink-0" />
              <div>
                <strong>No flagged stages</strong>
                <p>{data.data.has_data ? "All assessed stages are currently within recorded limits." : "Import observations to assess stage status."}</p>
              </div>
            </div>
          )}
          <div className="attention-evidence">
            <span className="section-eyebrow">EVIDENCE</span>
            <p>These flags don&apos;t establish a root cause.</p>
          </div>
        </div>
      </Panel>
    </div>

    <Panel
      title="Manufacturing digital twin"
      detail="Recorded status across the six production stages."
      action={<span className="badge blue">{integer(data.stages.length)} production stages</span>}
    >
      <div className="flow-content"><StageFlow stages={data.stages} select={openStage} /></div>
    </Panel>

    <Panel
      title="Recent incidents"
      detail="Most recent observed production defects"
      action={<button className="text-link" onClick={openIncidents}>All incidents <ArrowRight size={14} /></button>}
    >
      <IncidentTable incidents={data.recent_incidents} openBatch={openBatch} />
    </Panel>
  </>;
}

