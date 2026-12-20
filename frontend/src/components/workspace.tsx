import type { ReactNode } from "react";
import { AlertCircle, ArrowRight, CheckCircle2, CircleHelp, Database, LoaderCircle, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { dateTime, type Incident, type OperationStatus, integer, shortCode } from "@/lib/api";

export function Panel({ title, detail, action, children, className = "" }: { title: string; detail?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return <Card className={`panel ${className}`}>
    <div className="panel-heading"><div><h2>{title}</h2>{detail && <p>{detail}</p>}</div>{action}</div>
    {children}
  </Card>;
}

export function StatusBadge({ status }: { status: OperationStatus | "pass" | "fail" | "inconclusive" | null }) {
  const label = status === "normal" ? "Normal" : status === "anomaly" ? "Anomaly" : status === "quality_alert" ? "Quality alert" : status === "pass" ? "Passed" : status === "fail" ? "Failed" : status === "inconclusive" ? "Inconclusive" : "No assessment";
  const color = status === "normal" || status === "pass" ? "good" : status === "anomaly" || status === "fail" ? "bad" : status === "quality_alert" || status === "inconclusive" ? "warn" : "neutral";
  return <span className={`badge ${color}`}><span className="status-dot" />{label}</span>;
}

export function Loading({ label = "Loading factory records…" }: { label?: string }) {
  return <div role="status" className="state"><LoaderCircle className="animate-spin text-blue-600" size={26} /><p>{label}</p></div>;
}

export function Failure({ message, retry }: { message: string; retry?: () => void }) {
  return <div role="alert" className="state error-state"><AlertCircle size={25} /><h3>Unable to load records</h3><p>{message}</p>{retry && <Button variant="outline" onClick={retry}>Try again</Button>}</div>;
}

export function Empty({ heading = "No records available", description, action }: { heading?: string; description?: string; action?: ReactNode }) {
  return <div className="state"><Database size={28} className="text-slate-400" /><h3>{heading}</h3>{description && <p>{description}</p>}{action}</div>;
}

export function PageHeading({ eyebrow, title, detail, children }: { eyebrow?: string; title: string; detail: string; children?: ReactNode }) {
  return <div className="page-heading"><div>{eyebrow && <p className="page-eyebrow">{eyebrow}</p>}<h1>{title}</h1><p>{detail}</p></div><div className="page-actions">{children}</div></div>;
}

export function IncidentTable({ incidents, openBatch }: { incidents: Incident[]; openBatch: (id: number) => void }) {
  if (!incidents.length) return <Empty heading="No incidents recorded" description="Failed quality inspections will appear here." />;
  return <>
    <div className="table-scroll incident-table-desktop"><table><thead><tr><th>Batch ID</th><th>Affected units</th><th>Inspection (UTC)</th><th>Investigation</th><th><span className="sr-only">View</span></th></tr></thead><tbody>
      {incidents.map(incident => <tr key={incident.defect_id}>
        <td><button className="text-link mono" title={incident.batch_code} onClick={() => openBatch(incident.batch_id)}>{shortCode(incident.batch_code)}</button></td>
        <td><div className="flex items-center gap-2"><TriangleAlert size={14} className="text-red-600 shrink-0" /><span>{integer(incident.affected_units)}</span></div></td>
        <td className="text-slate-500 whitespace-nowrap">{dateTime(incident.inspected_at)}</td>
        <td>{incident.latest_investigation_id ? <span className="badge blue"><CheckCircle2 size={12} /> #{incident.latest_investigation_id} · Saved</span> : <span className="badge neutral"><CircleHelp size={12} /> Pending review</span>}</td>
        <td><button className="icon-button" aria-label={`View batch ${incident.batch_id}`} onClick={() => openBatch(incident.batch_id)}><ArrowRight size={16} /></button></td>
      </tr>)}
    </tbody></table></div>
    <ul className="incident-list-mobile" aria-label="Recent incidents">
      {incidents.map(incident => <li key={incident.defect_id} className="incident-mobile-row">
        <div className="incident-mobile-top">
          <button className="text-link mono" title={incident.batch_code} onClick={() => openBatch(incident.batch_id)}>{shortCode(incident.batch_code)}</button>
          {incident.latest_investigation_id ? <span className="badge blue">#{incident.latest_investigation_id} · Saved</span> : <span className="badge neutral">Pending review</span>}
        </div>
        <div className="incident-mobile-meta">
          <span>Affected units: {integer(incident.affected_units)}</span>
          <span aria-hidden="true">·</span>
          <span>Inspection: {dateTime(incident.inspected_at)}</span>
        </div>
      </li>)}
    </ul>
  </>;
}

export function Pagination({ page, pages, total, onChange }: { page: number; pages: number; total: number; onChange: (page: number) => void }) {
  return <div className="pagination"><span>{integer(total)} records · Page {page} of {Math.max(1, pages)}</span><div className="flex gap-2"><Button variant="outline" disabled={page <= 1} onClick={() => onChange(page - 1)}>Previous</Button><Button variant="outline" disabled={page >= pages} onClick={() => onChange(page + 1)}>Next</Button></div></div>;
}
