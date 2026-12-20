"""Directed relationship traversal and shared-resource matching."""

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise, product

import networkx as nx

from app.lineage.graph import node_evidence
from app.lineage.schemas import RelatedBatch, ResourceMatch


def neighbors(
    graph: nx.MultiDiGraph, key: str, relationship: str, *, incoming: bool = False
) -> list[str]:
    edges = graph.in_edges(key, data=True) if incoming else graph.out_edges(key, data=True)
    return sorted(
        {
            source if incoming else target
            for source, target, edge in edges
            if edge["relationship"] == relationship
        }
    )


def edge_evidence(
    graph: nx.MultiDiGraph, source: str, target: str, relationships: set[str]
) -> set[int]:
    return {
        source_id
        for edge in graph.get_edge_data(source, target, default={}).values()
        if edge["relationship"] in relationships
        for source_id in edge["source_record_ids"]
    }


@dataclass
class Upstream:
    nodes: set[str] = field(default_factory=set)
    batches: set[str] = field(default_factory=set)
    runs: set[str] = field(default_factory=set)


def upstream_trace(graph: nx.MultiDiGraph, focus: str) -> Upstream:
    """Follow only actual upstream transformations and batch event evidence."""
    trace = Upstream()
    pending = deque([focus])
    while pending:
        batch = pending.popleft()
        if batch in trace.batches:
            continue
        trace.batches.add(batch)
        trace.nodes.add(batch)
        trace.nodes.update(neighbors(graph, batch, "SUPPLIED_TO", incoming=True))
        trace.nodes.update(neighbors(graph, batch, "INSPECTED_BY"))
        run_ids = [
            key
            for key in neighbors(graph, batch, "RECORDED_EVENT")
            if graph.nodes[key]["type"] == "process_event"
        ]
        run_ids += neighbors(graph, batch, "PRODUCED", incoming=True)
        for run in sorted(set(run_ids)):
            if run in trace.runs:
                continue
            trace.runs.add(run)
            trace.nodes.add(run)
            trace.nodes.update(neighbors(graph, run, "SUPPLIED_TO", incoming=True))
            trace.nodes.update(neighbors(graph, run, "PASSED_THROUGH"))
            trace.nodes.update(neighbors(graph, run, "RECORDED_EVENT"))
            trace.nodes.update(neighbors(graph, run, "INSPECTED_BY"))
            pending.extend(neighbors(graph, run, "CONSUMED_BY", incoming=True))
            for machine in neighbors(graph, run, "PROCESSED_BY"):
                trace.nodes.add(machine)
                prior_services = [
                    key
                    for key in neighbors(graph, machine, "RECORDED_EVENT")
                    if graph.nodes[key]["type"] == "maintenance_event"
                    and graph.nodes[key]["ended_at"] <= graph.nodes[run]["occurred_at"]
                ]
                if prior_services:
                    latest = max(
                        prior_services,
                        key=lambda key: (
                            graph.nodes[key]["ended_at"],
                            graph.nodes[key]["record_id"],
                        ),
                    )
                    trace.nodes.add(latest)
    return trace


@dataclass
class ResourceUse:
    evidence: set[int] = field(default_factory=set)
    nodes: set[str] = field(default_factory=set)

    def merge(self, evidence: set[int], nodes: set[str]) -> None:
        self.evidence.update(evidence)
        self.nodes.update(nodes)


@dataclass
class Resources:
    runs: dict[str, ResourceUse] = field(default_factory=lambda: defaultdict(ResourceUse))
    lots: dict[str, ResourceUse] = field(default_factory=lambda: defaultdict(ResourceUse))
    machines: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    stages: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))


def batch_runs(graph: nx.MultiDiGraph, batch: str) -> dict[str, set[int]]:
    result: dict[str, set[int]] = defaultdict(set)
    for run in neighbors(graph, batch, "RECORDED_EVENT") + neighbors(graph, batch, "CONSUMED_BY"):
        if graph.nodes[run]["type"] == "process_event":
            result[run].update(edge_evidence(graph, batch, run, {"RECORDED_EVENT", "CONSUMED_BY"}))
    for run in neighbors(graph, batch, "PRODUCED", incoming=True):
        result[run].update(edge_evidence(graph, run, batch, {"PRODUCED"}))
    return result


def collect_resources(
    graph: nx.MultiDiGraph,
    batches: set[str],
    allowed_runs: set[str] | None = None,
) -> Resources:
    resources = Resources()
    for batch in sorted(batches):
        for lot in neighbors(graph, batch, "SUPPLIED_TO", incoming=True):
            resources.lots[lot].merge(
                edge_evidence(graph, lot, batch, {"SUPPLIED_TO"}),
                {lot, batch},
            )
        for run, evidence in batch_runs(graph, batch).items():
            if allowed_runs is None or run in allowed_runs:
                resources.runs[run].merge(evidence, {batch, run})
    for run, use in resources.runs.items():
        for lot in neighbors(graph, run, "SUPPLIED_TO", incoming=True):
            resources.lots[lot].merge(
                use.evidence | edge_evidence(graph, lot, run, {"SUPPLIED_TO"}),
                use.nodes | {lot},
            )
        for machine in neighbors(graph, run, "PROCESSED_BY"):
            resources.machines[machine].append(run)
        for stage in neighbors(graph, run, "PASSED_THROUGH"):
            resources.stages[stage].append(run)
    return resources


def interval_gap(graph: nx.MultiDiGraph, first: str, second: str, cutoff: datetime) -> float:
    left, right = graph.nodes[first], graph.nodes[second]
    gap = max(
        0.0,
        (left["occurred_at"] - (right["ended_at"] or cutoff)).total_seconds(),
        (right["occurred_at"] - (left["ended_at"] or cutoff)).total_seconds(),
    )
    return gap / 60


def closest_pair(
    graph: nx.MultiDiGraph,
    focus_runs: list[str],
    candidate_runs: list[str],
    cutoff: datetime,
) -> tuple[str, str, float]:
    first, second = min(
        product(focus_runs, candidate_runs),
        key=lambda pair: (
            interval_gap(graph, pair[0], pair[1], cutoff),
            abs(
                (
                    graph.nodes[pair[0]]["occurred_at"] - graph.nodes[pair[1]]["occurred_at"]
                ).total_seconds()
            ),
            pair,
        ),
    )
    return first, second, interval_gap(graph, first, second, cutoff)


def event_match(
    graph: nx.MultiDiGraph,
    kind,
    resource: str,
    focus: Resources,
    candidate: Resources,
    first: str,
    second: str,
    gap: float,
    relationship: str,
) -> ResourceMatch:
    left, right = focus.runs[first], candidate.runs[second]
    nodes = left.nodes | right.nodes | {resource}
    sources = left.evidence | right.evidence | set(node_evidence(graph, *nodes))
    if relationship:
        sources.update(edge_evidence(graph, first, resource, {relationship}))
        sources.update(edge_evidence(graph, second, resource, {relationship}))
    return ResourceMatch(
        kind=kind,
        resource_node_id=resource,
        focus_event_id=first,
        related_event_id=second,
        gap_minutes=round(gap, 3),
        context_node_ids=sorted(nodes),
        source_record_ids=sorted(sources),
    )


def downstream_paths(graph: nx.MultiDiGraph, focus: str) -> dict[str, list[str]]:
    """Trace explicit consumed/produced links, never treating shared resources as flow."""
    flow = nx.DiGraph()
    flow.add_node(focus)
    flow.add_edges_from(
        (source, target)
        for source, target, edge in graph.edges(data=True)
        if edge["relationship"] in {"CONSUMED_BY", "PRODUCED"}
    )
    return {
        key: path
        for key, path in nx.single_source_shortest_path(flow, focus).items()
        if key != focus and graph.nodes[key]["type"] == "production_batch"
    }


def related_batches(
    graph: nx.MultiDiGraph,
    focus: str,
    trace: Upstream,
    cutoff: datetime | None,
    window_minutes: int,
) -> list[RelatedBatch]:
    if cutoff is None:
        return []
    # Explicit consumption after the focal batch was made may still be visible at
    # the investigation cutoff. Include those actual events in forward matching.
    relevant_runs = trace.runs | set(batch_runs(graph, focus))
    focal = collect_resources(graph, trace.batches, relevant_runs)
    paths = downstream_paths(graph, focus)
    results = []
    for key, attributes in graph.nodes(data=True):
        if key == focus or attributes["type"] != "production_batch":
            continue
        candidate = collect_resources(graph, {key})
        matches: list[ResourceMatch] = []
        for lot in sorted(focal.lots.keys() & candidate.lots.keys()):
            left, right = focal.lots[lot], candidate.lots[lot]
            matches.append(
                ResourceMatch(
                    kind="material_lot",
                    resource_node_id=lot,
                    context_node_ids=sorted(left.nodes | right.nodes),
                    source_record_ids=sorted(left.evidence | right.evidence),
                )
            )
        for run in sorted(focal.runs.keys() & candidate.runs.keys()):
            matches.append(
                event_match(graph, "process_event", run, focal, candidate, run, run, 0, "")
            )
        for machine in sorted(focal.machines.keys() & candidate.machines.keys()):
            first, second, gap = closest_pair(
                graph,
                focal.machines[machine],
                candidate.machines[machine],
                cutoff,
            )
            matches.append(
                event_match(
                    graph, "machine", machine, focal, candidate, first, second, gap, "PROCESSED_BY"
                )
            )
        for stage in sorted(focal.stages.keys() & candidate.stages.keys()):
            first, second, gap = closest_pair(
                graph,
                focal.stages[stage],
                candidate.stages[stage],
                cutoff,
            )
            if gap <= window_minutes:
                matches.append(
                    event_match(
                        graph,
                        "production_window",
                        stage,
                        focal,
                        candidate,
                        first,
                        second,
                        gap,
                        "PASSED_THROUGH",
                    )
                )
        if key in paths:
            path = paths[key]
            evidence = set(node_evidence(graph, *path))
            for source, target in pairwise(path):
                evidence.update(edge_evidence(graph, source, target, {"CONSUMED_BY", "PRODUCED"}))
            matches.append(
                ResourceMatch(
                    kind="downstream_batch",
                    resource_node_id=path[1],
                    path=path,
                    context_node_ids=sorted(set(path)),
                    source_record_ids=sorted(evidence),
                )
            )
        if not matches:
            continue
        inspections = neighbors(graph, key, "INSPECTED_BY")
        latest = max(
            inspections,
            default=None,
            key=lambda key: (
                graph.nodes[key]["occurred_at"],
                graph.nodes[key]["record_id"],
            ),
        )
        results.append(
            RelatedBatch(
                batch_id=attributes["record_id"],
                batch_code=attributes["label"],
                released_at=attributes["occurred_at"],
                completed_at=attributes["ended_at"],
                inspection_outcome=graph.nodes[latest]["attributes"]["outcome"] if latest else None,
                matches=matches,
                source_record_ids=sorted(
                    {source_id for match in matches for source_id in match.source_record_ids}
                ),
            )
        )

    # Direct flow, shared event and material associations come first. Remaining
    # records are ordered by temporal proximity and stable database identifiers.
    def sort_key(batch: RelatedBatch):
        kinds = {match.kind for match in batch.matches}
        priority = (
            0
            if "downstream_batch" in kinds
            else 1
            if "process_event" in kinds
            else 2
            if "material_lot" in kinds
            else 3
            if "machine" in kinds
            else 4
        )
        nearest = min(
            (match.gap_minutes for match in batch.matches if match.gap_minutes is not None),
            default=float("inf"),
        )
        return priority, nearest, batch.batch_id

    return sorted(results, key=sort_key)
