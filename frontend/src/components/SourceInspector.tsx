import { useId, useState } from "react";
import { dateTime, title, type OriginalRecord } from "@/lib/api";
import { useResource } from "@/lib/useResource";
import { Failure, Loading } from "./workspace";

export function SourceInspector({ ids }: { ids: number[] }) {
  const control = useId();
  const [chosen, setChosen] = useState<number | null>(null);
  const selected = chosen !== null && ids.includes(chosen) ? chosen : ids[0];
  const source = useResource<OriginalRecord>(selected ? `/source-records/${selected}` : null);
  if (!ids.length) return <p className="text-sm text-slate-500">No original source record is attached to this node.</p>;
  return <div className="source-inspector">
    <label htmlFor={control}>Original source record</label>
    <select id={control} value={selected} onChange={e => setChosen(Number(e.target.value))}>{ids.map(id => <option key={id} value={id}>Record #{id}</option>)}</select>
    {source.result.status === "loading" ? <Loading label="Loading original record…" /> : source.result.status === "error" ? <Failure message={source.result.message} retry={source.retry} /> : <>
      <p className="text-sm font-semibold">{title(source.result.data.record_type)} · {source.result.data.source_system}</p>
      <p className="mono break-all text-slate-500">{source.result.data.external_id} · Imported {dateTime(source.result.data.imported_at)}</p>
      <pre className="source-json" tabIndex={0}>{JSON.stringify(source.result.data.payload, null, 2)}</pre>
    </>}
  </div>;
}
