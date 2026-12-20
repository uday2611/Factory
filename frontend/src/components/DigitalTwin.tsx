import { ArrowRight, Box, Flame, Snowflake, Cog, Wrench, ScanLine, Activity, type LucideIcon } from "lucide-react";
import { Empty, Panel, StatusBadge } from "./workspace";
import { dateTime, decimal, integer, shortCode, title, type StageSnapshot } from "@/lib/api";

const stageIcons: Record<number, LucideIcon> = { 1: Box, 2: Flame, 3: Snowflake, 4: Cog, 5: Wrench, 6: ScanLine };
export const stageNames: Record<number, string> = { 1: "Raw materials", 2: "Furnace", 3: "Cooling", 4: "CNC machining", 5: "Assembly", 6: "Quality inspection" };

export function StageFlow({ stages, selected, select }: { stages: StageSnapshot[]; selected?: number; select: (id: number) => void }) {
  return <div className="stage-flow" aria-label="Manufacturing process stages">
    {stages.map(stage => {
      const Icon = stageIcons[stage.id] ?? Activity;
      const number = String(stage.id).padStart(2, "0");
      return <div className="stage-flow-item" key={stage.id}>
        <button type="button" className={`stage-tile ${stage.status} ${selected === stage.id ? "selected" : ""}`} aria-pressed={selected === stage.id} onClick={() => select(stage.id)}>
          <div className="stage-tile-top">
            <span className="stage-icon"><Icon size={16} strokeWidth={1.8} /></span>
            <span className="stage-number">{number}</span>
          </div>
          <strong>{stageNames[stage.id] ?? stage.name}</strong>
          <span className="stage-count">{integer(stage.machine_count)} machines</span>
          <StatusBadge status={stage.status} />
        </button>
      </div>;
    })}
  </div>;
}

export function StageDetail({ stage, openBatch }: { stage: StageSnapshot; openBatch: (id: number) => void }) {
  return <div className="space-y-5">
    <Panel title={stage.name} detail={stage.telemetry_run ? `Latest recorded run · ${dateTime(stage.telemetry_run.started_at)}` : "No production records for this stage yet"} action={<StatusBadge status={stage.status} />}>
      <div className="stage-detail-content"><div className="telemetry-heading"><Activity size={17} /> Latest simulated telemetry</div>
        {stage.telemetry.length ? <div className="telemetry-grid">{stage.telemetry.map(item => <div className="telemetry-tile" key={item.parameter}><span>{title(item.parameter)}</span><strong>{decimal(item.value)} <small>{item.unit}</small></strong><small>Source #{item.source_record_id}</small></div>)}</div> : <Empty heading="No telemetry recorded" description="Load observations to view recorded measurements." />}
        {stage.telemetry_run?.batch_id && <button className="text-link mt-3" onClick={() => openBatch(stage.telemetry_run!.batch_id!)}>View telemetry batch {shortCode(stage.telemetry_run.batch_code)} <ArrowRight size={14} /></button>}
      </div>
    </Panel>
    <div className="two-panel">
      <Panel title="Associated machines" detail={`${integer(stage.machine_count)} machines assigned to this stage`}>
        {stage.machines.length ? <div className="table-scroll"><table><thead><tr><th>Machine</th><th>Latest run status</th></tr></thead><tbody>{stage.machines.map(machine => <tr key={machine.id}><td><strong>{machine.name}</strong><small className="block text-slate-500 mono">{machine.machine_code}</small></td><td><StatusBadge status={machine.status} /></td></tr>)}</tbody></table></div> : <Empty heading="No machines assigned" />}
      </Panel>
      <Panel title="Recent anomalies" detail="Threshold flags from the five latest runs per machine">
        {stage.recent_anomalies.length ? <div className="anomaly-list">{stage.recent_anomalies.map((flag, i) => <div key={`${flag.run_id}-${flag.source_record_id}-${flag.parameter}-${i}`} className="anomaly-row"><span className="anomaly-icon"><Activity size={17} /></span><div><strong>{title(flag.rule_id)}</strong><p>{flag.machine_code} · {decimal(flag.value)} {flag.unit}</p><small>{dateTime(flag.observed_at)} · Source #{flag.source_record_id}</small></div>{flag.batch_id && <button className="icon-button" aria-label={`Inspect anomalous batch ${flag.batch_id}`} onClick={() => openBatch(flag.batch_id!)}><ArrowRight size={16} /></button>}</div>)}</div> : <Empty heading="No recent threshold flags" description="The current sample contains no recorded range breaches." />}
      </Panel>
    </div>
    <Panel title="Recent production records" detail={`${integer(stage.process_event_count)} recorded process events in total`}>
      {stage.recent_runs.length ? <div className="table-scroll"><table><thead><tr><th>Run</th><th>Batch</th><th>Machine</th><th>Started (UTC)</th><th>Completed (UTC)</th></tr></thead><tbody>{stage.recent_runs.map(run => <tr key={run.id}><td className="mono" title={run.run_code}>{shortCode(run.run_code)}</td><td>{run.batch_id ? <button className="text-link mono" title={run.batch_code ?? ""} onClick={() => openBatch(run.batch_id!)}>{shortCode(run.batch_code)}</button> : "—"}</td><td>{run.machine_code}</td><td>{dateTime(run.started_at)}</td><td>{dateTime(run.ended_at)}</td></tr>)}</tbody></table></div> : <Empty heading="No production runs recorded" />}
    </Panel>
  </div>;
}
