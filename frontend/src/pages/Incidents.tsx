import { useState } from "react";
import { IncidentTable, PageHeading, Panel, Pagination, Failure, Loading } from "@/components/workspace";
import { isPage, query, type Incident, type Page } from "@/lib/api";
import { useResource } from "@/lib/useResource";

export function Incidents({ revision, openBatch }: { revision: number; openBatch: (id: number) => void }) {
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState("");
  const incidents = useResource<Page<Incident>>(`/incidents${query({ page, page_size: 15, investigated: filter })}`, revision, isPage);
  return <><PageHeading title="Incidents & investigations" detail="Review observed defects and access persisted evidence-backed investigations." /><Panel title="Recorded incidents" detail="Select a batch to review its history or run an investigation" action={<label className="flex items-center gap-2 text-sm"><span>Investigation</span><select value={filter} onChange={e => { setFilter(e.target.value); setPage(1); }}><option value="">All incidents</option><option value="true">Investigated</option><option value="false">Pending review</option></select></label>}>
    {incidents.result.status === "loading" ? <Loading /> : incidents.result.status === "error" ? <Failure message={incidents.result.message} retry={incidents.retry} /> : <><IncidentTable incidents={incidents.result.data.items} openBatch={openBatch} /><Pagination page={page} pages={incidents.result.data.total_pages} total={incidents.result.data.total} onChange={setPage} /></>}
  </Panel></>;
}
