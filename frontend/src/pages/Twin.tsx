import { Activity, RefreshCw } from "lucide-react";
import { StageDetail, StageFlow } from "@/components/DigitalTwin";
import { PageHeading, Panel } from "@/components/workspace";
import { Button } from "@/components/ui/button";
import { type FactoryOverview } from "@/lib/api";

export function Twin({ data, selected, select, openBatch, refresh }: { data: FactoryOverview; selected: number; select: (id: number) => void; openBatch: (id: number) => void; refresh: () => void }) {
  const stage = data.stages.find(item => item.id === selected) ?? data.stages[0];
  return <>
    <PageHeading title="Manufacturing digital twin" detail="Inspect the recorded production flow and operational conditions of each stage."><Button variant="outline" onClick={refresh}><RefreshCw size={16} /> Refresh</Button></PageHeading>
    <Panel title="Production line" detail="Latest recorded status per assigned machine" action={<span className="badge blue"><Activity size={13} /> Simulated observations</span>}><div className="flow-content"><StageFlow stages={data.stages} selected={stage?.id} select={select} /></div><div className="twin-legend"><span><i className="legend-dot green" /> Normal range</span><span><i className="legend-dot red" /> Threshold anomaly</span><span><i className="legend-dot orange" /> Quality alert</span><span><i className="legend-dot grey" /> No assessment</span></div></Panel>
    {stage && <StageDetail stage={stage} openBatch={openBatch} />}
  </>;
}
