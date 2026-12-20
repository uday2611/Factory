import { useEffect, useId, useRef, useState } from "react";
import cytoscape, { type Core } from "cytoscape";
import { Button } from "@/components/ui/button";
import { type Lineage, title } from "@/lib/api";
import { SourceInspector } from "./SourceInspector";

export default function LineageGraph({ graph }: { graph: Lineage }) {
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<Core | null>(null);
  const nodeSelectorId = useId();
  const [selected, setSelected] = useState("");
  const [filter, setFilter] = useState("all");
  useEffect(() => {
    if (!container.current) return;
    const cy = cytoscape({
      container: container.current,
      elements: [...graph.elements.nodes, ...graph.elements.edges],
      layout: { name: "cose", animate: false, idealEdgeLength: 75, nodeRepulsion: 8500, padding: 28 },
      minZoom: 0.15, maxZoom: 4, wheelSensitivity: 0.18,
      style: [
        { selector: "node", style: { "background-color": "#64748b", label: "data(label)", "font-size": 10, "min-zoomed-font-size": 6, "text-wrap": "ellipsis", "text-max-width": "90px", color: "#334155", "text-valign": "bottom", "text-margin-y": 4, width: 22, height: 22 } },
        { selector: 'node[type = "production_batch"]', style: { "background-color": "#2563eb", shape: "round-rectangle", width: 32, height: 28 } },
        { selector: 'node[type = "process_event"]', style: { "background-color": "#0891b2" } },
        { selector: 'node[type = "sensor_anomaly"]', style: { "background-color": "#dc2626", shape: "diamond" } },
        { selector: 'node[type = "quality_inspection"]', style: { "background-color": "#ea580c", shape: "round-rectangle" } },
        { selector: "edge", style: { width: 1.1, "line-color": "#94a3b8", "target-arrow-color": "#94a3b8", "target-arrow-shape": "triangle", "curve-style": "bezier" } },
        { selector: ":selected", style: { "border-width": 3, "border-color": "#0369a1" } },
        { selector: ".filtered-out", style: { display: "none" } },
      ],
    });
    instance.current = cy;
    cy.on("tap", "node", event => setSelected(event.target.id()));
    const observer = new ResizeObserver(() => { cy.resize(); });
    observer.observe(container.current);
    return () => { observer.disconnect(); cy.destroy(); instance.current = null; };
  }, [graph]);
  useEffect(() => {
    const cy = instance.current;
    if (!cy) return;
    cy.elements().removeClass("filtered-out");
    if (filter !== "all") {
      const matching = cy.nodes().filter(node => node.data("type") === filter);
      const retained = matching.union(matching.neighborhood());
      cy.elements().not(retained).addClass("filtered-out");
    }
  }, [filter, graph]);
  const node = graph.elements.nodes.find(item => item.data.id === selected)?.data;
  function choose(id: string) {
    setSelected(id);
    const cy = instance.current;
    if (!cy || !id) return;
    cy.elements().unselect();
    const match = cy.getElementById(id);
    match.select();
    cy.zoom(Math.max(cy.zoom(), 1));
    cy.center(match);
  }
  return <div className="graph-view">
    <div className="graph-toolbar flex-wrap"><span>{graph.node_count} nodes · {graph.edge_count} relationships{graph.truncated && " · Bounded trace"}</span><label>Filter graph<select value={filter} onChange={e => { setFilter(e.target.value); setSelected(""); }}><option value="all">All node types</option>{[...new Set(graph.elements.nodes.map(node => node.data.type))].sort().map(type => <option key={type} value={type}>{title(type)} + neighbors</option>)}</select></label><div className="flex gap-2 flex-wrap"><Button variant="outline" aria-label="Zoom in graph" onClick={() => { const cy = instance.current; if (cy) cy.zoom(Math.min(cy.maxZoom(), cy.zoom() * 1.25)); }}>+</Button><Button variant="outline" aria-label="Zoom out graph" onClick={() => { const cy = instance.current; if (cy) cy.zoom(Math.max(cy.minZoom(), cy.zoom() / 1.25)); }}>−</Button>{[["left", -65, 0], ["right", 65, 0], ["up", 0, -65], ["down", 0, 65]].map(([direction, x, y]) => <Button key={direction} variant="outline" aria-label={`Pan graph ${direction}`} onClick={() => instance.current?.panBy({ x: Number(x), y: Number(y) })}>{direction === "left" ? "←" : direction === "right" ? "→" : direction === "up" ? "↑" : "↓"}</Button>)}<Button variant="outline" onClick={() => instance.current?.fit(instance.current.elements(":visible"), 28)}>Fit graph</Button></div></div>
    <div className="twin-legend"><span><i className="legend-dot bg-blue-600" /> Batch</span><span><i className="legend-dot bg-cyan-600" /> Process event</span><span><i className="legend-dot red" /> Sensor anomaly</span><span><i className="legend-dot orange" /> Inspection</span><span><i className="legend-dot grey" /> Other record</span></div>
    <div className="graph-canvas" ref={container} aria-hidden="true" />
    <div className="graph-node-info"><label htmlFor={nodeSelectorId}>Inspect graph node</label><select id={nodeSelectorId} value={selected} onChange={event => { setFilter("all"); choose(event.target.value); }}><option value="">Select a node</option>{graph.elements.nodes.map(({ data }) => <option key={data.id} value={data.id}>{title(data.type)} — {data.label}</option>)}</select>{node && <><p>{node.label} · Source record IDs: {node.source_record_ids.join(", ") || "None recorded"}</p><SourceInspector key={node.id} ids={node.source_record_ids} /></>}</div>
    {graph.warnings.map(warning => <p key={warning} className="text-sm text-amber-800 px-4 pb-2">{warning}</p>)}
  </div>;
}
