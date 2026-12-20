import { useRef, useState } from "react";
import { CheckCircle2, Database, Download, FileUp, FileText, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, Failure, Loading, PageHeading, Panel } from "@/components/workspace";
import { apiBase, dateTime, integer, title, type DataStatus, type ImportResult, type Template } from "@/lib/api";
import { useResource } from "@/lib/useResource";

export function ImportReport({ result }: { result: ImportResult }) {
  return <Panel title="Validation results" detail={result.status === "imported" ? "Transaction committed successfully" : "Import rejected — no records inserted"} action={<span className={`badge ${result.status === "imported" ? "good" : "bad"}`}>{result.status === "imported" ? "Imported" : "Rejected"}</span>}>
    <div className="import-summary" role="status">{([["Received", result.received], ["Inserted", result.inserted], ["Duplicates", result.duplicates], ["Invalid", result.invalid]] as const).map(([name, count]) => <div key={name}><span>{name}</span><strong>{integer(count)}</strong></div>)}</div>
    {Object.entries(result.tables).length > 0 && <div className="table-scroll"><table><thead><tr><th>Observation table</th><th>Received</th><th>Inserted</th><th>Duplicates</th><th>Invalid</th></tr></thead><tbody>{Object.entries(result.tables).map(([name, counts]) => <tr key={name}><td>{title(name)}</td><td>{integer(counts.received)}</td><td>{integer(counts.inserted)}</td><td>{integer(counts.duplicates)}</td><td>{integer(counts.invalid)}</td></tr>)}</tbody></table></div>}
    {result.errors.length > 0 && <div className="table-scroll" role="alert"><table><thead><tr><th>File</th><th>Row</th><th>Field</th><th>Validation message</th></tr></thead><tbody>{result.errors.map((issue, i) => <tr key={i}><td>{issue.file}</td><td>{issue.row ?? "—"}</td><td>{issue.field ?? "—"}</td><td className="text-red-700">{issue.message}</td></tr>)}</tbody></table></div>}{result.errors_truncated && <p className="p-4 text-sm text-amber-800">The server truncated the validation report.</p>}
  </Panel>;
}

export function DataManagement({ status, busy, result, error, importFiles }: { status: DataStatus | null; busy: boolean; result: ImportResult | null; error: string; importFiles: (files?: File[]) => Promise<void> }) {
  const [files, setFiles] = useState<File[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const templates = useResource<Template[]>("/data/templates", 0, Array.isArray);
  function selectFiles(next: FileList | null) { if (next) setFiles(Array.from(next)); }
  return <>
    <PageHeading title="Data management" detail="Import synthetic manufacturing records, review validation results and monitor dataset completeness." />
    <div className="data-import-grid">
      <Panel title="Import observations" detail="Upload linked CSV or JSON files with their original table filenames"><div className="import-body">
        <button type="button" className="upload-zone" disabled={busy} onClick={() => input.current?.click()} onDragOver={event => event.preventDefault()} onDrop={event => { event.preventDefault(); if (!busy) selectFiles(event.dataTransfer.files); }}><span className="upload-icon"><FileUp size={27} /></span><strong>Choose files or drop them here</strong><span>CSV and JSON · Upload related tables together</span></button>
        <input ref={input} type="file" multiple accept=".csv,.json" className="sr-only" aria-label="Observation files" onChange={event => selectFiles(event.target.files)} disabled={busy} />
        {files.length > 0 && <ul className="file-list">{files.map((file, i) => <li key={`${file.name}-${i}`}><FileText size={17} /><span>{file.name}<small>{(file.size / 1024).toFixed(1)} KB</small></span><button className="icon-button" aria-label={`Remove ${file.name}`} disabled={busy} onClick={() => { setFiles(previous => previous.filter((_, index) => i !== index)); if (input.current) input.current.value = ""; }}><X size={16} /></button></li>)}</ul>}
        <Button disabled={!files.length || busy} onClick={() => void importFiles(files)}><FileUp size={16} /> {busy ? "Importing…" : "Validate and import"}</Button>
      </div></Panel>
      <Panel title="Demo factory" detail="Seeded NovaForge Components manufacturing records"><div className="demo-body"><span className="demo-icon"><Database size={27} /></span><h3>Load synthetic dataset</h3><p>Import the bundled factory observations into the unified database. Repeating the import is safe and reports duplicate source records.</p><Button onClick={() => void importFiles()} disabled={busy}>{busy ? "Importing…" : "Load demo factory"}</Button><span className="badge neutral">Simulation data only</span></div></Panel>
    </div>
    {busy && <Loading label="Validating and importing records in one transaction…" />}
    {error && <Failure message={error} />}
    {result && <ImportReport result={result} />}
    <Panel title="Dataset statistics" detail={status?.last_imported_at ? `Last import ${dateTime(status.last_imported_at)}` : "No import timestamp recorded"} action={status && <span className={`badge ${status.has_data ? "good" : "neutral"}`}><CheckCircle2 size={14} /> {status.has_data ? "Data available" : "Empty database"}</span>}>
      {status ? <div className="dataset-grid">{Object.entries(status.counts).map(([name, count]) => <div key={name}><span>{title(name)}</span><strong>{integer(count)}</strong></div>)}</div> : <Empty heading="Dataset status unavailable" description="Connect to the backend to view actual counts." />}
    </Panel>
    <Panel title="Download import templates" detail="CSV headers and single-record synthetic JSON samples generated using the backend observation contracts">
      {templates.result.status === "loading" ? <Loading /> : templates.result.status === "error" ? <Failure message={templates.result.message} retry={templates.retry} /> : <div className="table-scroll"><table><thead><tr><th>Observation table</th><th>Required fields</th><th>Downloads</th></tr></thead><tbody>{templates.result.data.map(item => <tr key={item.table}><td><strong>{title(item.table)}</strong><small className="block text-slate-500 mono">{item.table}</small></td><td><details><summary>{item.required.length} required · {item.fields.length} total</summary><p className="text-xs max-w-md">{item.required.join(", ")}</p></details></td><td><div className="flex gap-2"><a className="download-link" href={`${apiBase}/data/templates/${item.table}?format=csv`} download aria-label={`Download ${item.table} CSV template`}><Download size={14} /> CSV</a><a className="download-link" href={`${apiBase}/data/templates/${item.table}?format=json`} download aria-label={`Download ${item.table} JSON sample`}><Download size={14} /> JSON</a></div></td></tr>)}</tbody></table></div>}
      <p className="panel-footnote">JSON samples demonstrate valid field types. Referenced lots, batches, machines and runs must also exist in the imported dataset.</p>
    </Panel>
  </>;
}
