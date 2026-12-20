"""As-of investigation context, focused subgraphs, and evidence serialization."""

from dataclasses import dataclass
from datetime import datetime
from math import ceil

import networkx as nx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.ingestion.contracts import normalize_timestamp
from app.lineage.graph import add_edge, build_graph, node_id
from app.lineage.schemas import (
    CutoffReason,
    Direction,
    ExplorationResponse,
    GraphEdge,
    GraphEdgeData,
    GraphElements,
    GraphNode,
    GraphNodeData,
    LineageResponse,
    RelatedBatch,
    RelatedBatchesResponse,
    SourceEvidence,
)
from app.lineage.tracing import related_batches, upstream_trace
from app.models import (
    Defect,
    ProductionBatch,
    ProductionRun,
    QualityInspection,
    RunBatchLink,
    SourceRecord,
)


class BatchNotFound(ValueError):
    pass


class NodeNotFound(ValueError):
    pass


@dataclass(frozen=True)
class InvestigationContext:
    batch: ProductionBatch
    cutoff: datetime | None
    reason: CutoffReason
    defect_inspection_id: int | None

    @property
    def focus(self) -> str:
        return node_id("production_batch", self.batch.id)

    def response_fields(self) -> dict:
        return {
            "batch_id": self.batch.id,
            "batch_code": self.batch.batch_code,
            "as_of": self.cutoff,
            "cutoff_reason": self.reason,
            "defect_inspection_id": self.defect_inspection_id,
        }


def resolve_context(
    session: Session,
    identifier: str,
    as_of: datetime | None,
) -> InvestigationContext:
    batch = session.scalar(select(ProductionBatch).where(ProductionBatch.batch_code == identifier))
    if batch is None and identifier.isascii() and identifier.isdecimal() and len(identifier) <= 18:
        batch = session.get(ProductionBatch, int(identifier))
    if batch is None:
        raise BatchNotFound("Production batch not found")

    inspections = select(QualityInspection).where(QualityInspection.batch_id == batch.id)
    first_defect = session.scalar(
        inspections.where(
            or_(
                QualityInspection.outcome == "fail",
                QualityInspection.defective_units > 0,
                select(Defect.id).where(Defect.inspection_id == QualityInspection.id).exists(),
            )
        )
        .order_by(QualityInspection.inspected_at, QualityInspection.id)
        .limit(1)
    )
    requested = normalize_timestamp(as_of) if as_of is not None else None

    reason: CutoffReason
    if first_defect is not None and (requested is None or requested >= first_defect.inspected_at):
        cutoff, reason = first_defect.inspected_at, "first_defect_inspection"
    elif requested is not None:
        cutoff, reason = requested, "requested_as_of"
    else:
        latest_inspection = session.scalar(
            inspections.order_by(
                QualityInspection.inspected_at.desc(), QualityInspection.id.desc()
            ).limit(1)
        )
        if latest_inspection is not None:
            cutoff, reason = latest_inspection.inspected_at, "latest_inspection"
        elif batch.completed_at is not None:
            cutoff, reason = batch.completed_at, "batch_completed"
        else:
            last_run = session.scalar(
                select(
                    func.max(func.coalesce(ProductionRun.ended_at, ProductionRun.started_at))
                ).where(
                    or_(
                        ProductionRun.batch_id == batch.id,
                        select(RunBatchLink.id)
                        .where(
                            RunBatchLink.batch_id == batch.id,
                            RunBatchLink.run_id == ProductionRun.id,
                        )
                        .exists(),
                    )
                )
            )
            activity = [value for value in (last_run, batch.released_at) if value is not None]
            cutoff = max(activity, default=None)
            reason = "last_activity" if cutoff is not None else "undated_batch"
    if cutoff is not None and batch.released_at is not None and batch.released_at > cutoff:
        raise ValueError("Batch was not released at the requested investigation cutoff")
    defect_id = (
        first_defect.id
        if first_defect is not None and cutoff is not None and first_defect.inspected_at <= cutoff
        else None
    )
    return InvestigationContext(batch, cutoff, reason, defect_id)


def bounded_neighborhood(
    graph: nx.MultiDiGraph,
    focus: str,
    max_nodes: int,
    depth: int | None = None,
) -> tuple[set[str], bool]:
    """Use a bounded BFS over the undirected view while retaining original edge directions."""
    selected = {focus}
    for _, target in nx.bfs_edges(
        graph.to_undirected(as_view=True),
        focus,
        depth_limit=depth,
        sort_neighbors=sorted,
    ):
        if len(selected) >= max_nodes:
            return selected, True
        selected.add(target)
    return selected, False


def evidence_records(session: Session, source_ids: set[int]) -> list[SourceEvidence]:
    if not source_ids:
        return []
    return [
        SourceEvidence(
            id=row.id,
            source_system=row.source_system,
            record_type=row.record_type,
            external_id=row.external_id,
        )
        for row in session.execute(
            select(
                SourceRecord.id,
                SourceRecord.source_system,
                SourceRecord.record_type,
                SourceRecord.external_id,
            )
            .where(SourceRecord.id.in_(source_ids))
            .order_by(SourceRecord.id)
        )
    ]


def graph_payload(
    session: Session,
    graph: nx.MultiDiGraph,
    extra_evidence: set[int] | None = None,
) -> dict:
    nodes = [
        GraphNode(data=GraphNodeData.model_validate(attributes))
        for _, attributes in sorted(graph.nodes(data=True), key=lambda item: item[0])
    ]
    edges = [
        GraphEdge(data=GraphEdgeData.model_validate(attributes))
        for _, _, attributes in sorted(graph.edges(data=True), key=lambda item: item[2]["id"])
    ]
    ids = {
        source_id for element in [*nodes, *edges] for source_id in element.data.source_record_ids
    }
    ids.update(extra_evidence or set())
    return {
        "elements": GraphElements(nodes=nodes, edges=edges),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "evidence": evidence_records(session, ids),
    }


def trace_warnings(context: InvestigationContext, has_runs: bool) -> list[str]:
    if context.cutoff is None:
        return ["No dated activity is available for this batch. Only the batch record is shown."]
    if not has_runs:
        return ["No upstream process events are linked to this batch at the investigation cutoff."]
    return []


def lineage(
    session: Session,
    identifier: str,
    as_of: datetime | None,
    direction: Direction,
    max_nodes: int,
    related_limit: int,
    window_minutes: int,
    *,
    prepared_graph: nx.MultiDiGraph | None = None,
) -> LineageResponse:
    context = resolve_context(session, identifier, as_of)
    graph = (
        prepared_graph
        if prepared_graph is not None
        else build_graph(session, context.cutoff, context.batch)
    )
    upstream = upstream_trace(graph, context.focus)
    warnings = trace_warnings(context, bool(upstream.runs))
    upstream_graph = graph.subgraph(upstream.nodes)
    if direction == "forward":
        selected, truncated = {context.focus}, False
    else:
        selected, truncated = bounded_neighborhood(upstream_graph, context.focus, max_nodes)

    matches = (
        []
        if direction == "backward"
        else related_batches(
            graph,
            context.focus,
            upstream,
            context.cutoff,
            window_minutes,
        )
    )
    included: list[RelatedBatch] = []
    if matches:
        upstream_paths = nx.single_source_shortest_path(
            upstream_graph.to_undirected(as_view=True),
            context.focus,
        )
        for candidate in matches:
            if len(included) >= related_limit:
                break
            needed = {node_id("production_batch", candidate.batch_id)}
            for match in candidate.matches:
                needed.update(match.context_node_ids)
            # In a forward-only view, retain actual connecting upstream paths for
            # a material or event shared through an upstream production batch.
            for key in list(needed):
                needed.update(upstream_paths.get(key, []))
            if len(selected | needed) > max_nodes:
                continue
            selected.update(needed)
            included.append(candidate)
        truncated = truncated or len(included) < len(matches)

    focused = graph.subgraph(selected).copy()
    for candidate in included:
        shared = [match for match in candidate.matches if match.kind != "downstream_batch"]
        if shared:
            add_edge(
                focused,
                context.focus,
                node_id("production_batch", candidate.batch_id),
                "SHARED_RESOURCE",
                evidence=sorted(
                    {source_id for match in shared for source_id in match.source_record_ids}
                ),
                match_kinds=sorted({match.kind for match in shared}),
                resource_node_ids=sorted({match.resource_node_id for match in shared}),
            )
    if truncated:
        warnings.append(
            "Graph or related-batch limit reached. "
            "Explore nodes or paginate related batches for more records."
        )
    ordered_process_events = sorted(
        upstream.runs & selected,
        key=lambda key: (graph.nodes[key]["occurred_at"], graph.nodes[key]["record_id"]),
    )
    return LineageResponse(
        **context.response_fields(),
        focus_node=context.focus,
        direction=direction,
        **graph_payload(
            session,
            focused,
            {source_id for candidate in included for source_id in candidate.source_record_ids},
        ),
        ordered_process_events=ordered_process_events,
        upstream_batch_ids=sorted(
            graph.nodes[key]["record_id"] for key in upstream.batches & selected
        ),
        related_batches=included,
        related_total=len(matches),
        window_minutes=window_minutes,
        truncated=truncated,
        warnings=warnings,
    )


def explore(
    session: Session,
    identifier: str,
    focus_node: str,
    as_of: datetime | None,
    depth: int,
    max_nodes: int,
) -> ExplorationResponse:
    context = resolve_context(session, identifier, as_of)
    graph = build_graph(session, context.cutoff, context.batch)
    if focus_node not in graph:
        raise NodeNotFound("Graph node not found at the investigation cutoff")
    selected, truncated = bounded_neighborhood(graph, focus_node, max_nodes, depth)
    warnings = (
        ["Graph node limit reached. Reduce depth or explore another node."] if truncated else []
    )
    return ExplorationResponse(
        **context.response_fields(),
        focus_node=focus_node,
        depth=depth,
        truncated=truncated,
        warnings=warnings,
        **graph_payload(session, graph.subgraph(selected)),
    )


def related_page(
    session: Session,
    identifier: str,
    as_of: datetime | None,
    window_minutes: int,
    page: int,
    page_size: int,
) -> RelatedBatchesResponse:
    context = resolve_context(session, identifier, as_of)
    graph = build_graph(session, context.cutoff, context.batch)
    matches = related_batches(
        graph, context.focus, upstream_trace(graph, context.focus), context.cutoff, window_minutes
    )
    items = matches[(page - 1) * page_size : page * page_size]
    return RelatedBatchesResponse(
        **context.response_fields(),
        items=items,
        total=len(matches),
        page=page,
        page_size=page_size,
        total_pages=ceil(len(matches) / page_size),
        window_minutes=window_minutes,
        evidence=evidence_records(
            session, {source_id for item in items for source_id in item.source_record_ids}
        ),
    )
