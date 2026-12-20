"""Construct a temporally bounded directed graph from normalized SQLite records."""

from collections import defaultdict
from datetime import datetime
from itertools import pairwise

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.lineage.anomalies import RULES, TARGET_PARAMETERS, evaluate_reading
from app.lineage.schemas import NodeType, Relationship
from app.models import (
    Machine,
    MaintenanceEvent,
    ManufacturingStage,
    MaterialLot,
    ProcessReading,
    ProductionBatch,
    ProductionRun,
    QualityInspection,
    RunBatchLink,
    RunMaterialInput,
)


def node_id(kind: NodeType, record_id: int) -> str:
    return f"{kind}:{record_id}"


def add_node(
    graph: nx.MultiDiGraph,
    kind: NodeType,
    record_id: int,
    label: str,
    source_id: int | None = None,
    occurred_at: datetime | None = None,
    ended_at: datetime | None = None,
    **attributes,
) -> None:
    key = node_id(kind, record_id)
    graph.add_node(
        key,
        id=key,
        type=kind,
        record_id=record_id,
        label=label,
        source_record_ids=[source_id] if source_id is not None else [],
        occurred_at=occurred_at,
        ended_at=ended_at,
        attributes=attributes,
    )


def node_evidence(graph: nx.MultiDiGraph, *nodes: str) -> list[int]:
    return sorted(
        {
            source_id
            for key in nodes
            if key in graph
            for source_id in graph.nodes[key]["source_record_ids"]
        }
    )


def add_edge(
    graph: nx.MultiDiGraph,
    source: str,
    target: str,
    relationship: Relationship,
    occurred_at: datetime | None = None,
    evidence: list[int] | None = None,
    **attributes,
) -> None:
    # Never let NetworkX silently create an untyped node for a missing endpoint.
    if source not in graph or target not in graph:
        return
    ids = set(node_evidence(graph, source, target))
    ids.update(evidence or [])
    previous = graph.get_edge_data(source, target, relationship)
    if previous is not None:
        ids.update(previous["source_record_ids"])
    graph.add_edge(
        source,
        target,
        key=relationship,
        id=f"edge:{relationship}:{source}:{target}",
        source=source,
        target=target,
        relationship=relationship,
        source_record_ids=sorted(ids),
        occurred_at=occurred_at,
        attributes=attributes,
    )


def known_at(value: datetime | None, cutoff: datetime) -> datetime | None:
    return value if value is not None and value <= cutoff else None


def add_batch_node(graph: nx.MultiDiGraph, batch: ProductionBatch, cutoff: datetime | None) -> None:
    add_node(
        graph,
        "production_batch",
        batch.id,
        batch.batch_code,
        batch.source_record_id,
        known_at(batch.released_at, cutoff) if cutoff else None,
        known_at(batch.completed_at, cutoff) if cutoff else None,
        batch_code=batch.batch_code,
        product_code=batch.product_code,
        quantity=batch.quantity,
        unit=batch.unit,
        material_consumed_kg=batch.material_consumed_kg,
    )


def add_sensor_flags(
    session: Session,
    graph: nx.MultiDiGraph,
    cutoff: datetime,
    runs: dict[int, ProductionRun],
) -> None:
    # Read only the fields needed for threshold flags and use the measured setpoint
    # from the same source record/time. This avoids linking later setpoint changes.
    rows = session.execute(
        select(
            ProcessReading.id,
            ProcessReading.run_id,
            ProcessReading.parameter,
            ProcessReading.value,
            ProcessReading.unit,
            ProcessReading.observed_at,
            ProcessReading.source_record_id,
        ).where(
            ProcessReading.observed_at <= cutoff,
            ProcessReading.parameter.in_(set(RULES) | TARGET_PARAMETERS),
        )
    ).all()
    targets: dict[tuple[int, int, datetime], dict[str, tuple[float, str]]] = defaultdict(dict)
    for row in rows:
        if row.parameter in TARGET_PARAMETERS:
            targets[(row.run_id, row.source_record_id, row.observed_at)][row.parameter] = (
                row.value,
                row.unit,
            )
    for row in rows:
        run = runs.get(row.run_id)
        if (
            run is None
            or row.observed_at < run.started_at
            or (run.ended_at is not None and row.observed_at > run.ended_at)
        ):
            continue
        match = evaluate_reading(
            row.parameter,
            row.value,
            row.unit,
            run.stage_id,
            targets.get((row.run_id, row.source_record_id, row.observed_at), {}),
        )
        if match is None:
            continue
        label = f"{row.parameter}: {row.value:g} {row.unit}"
        add_node(
            graph, "sensor_anomaly", row.id, label, row.source_record_id, row.observed_at, **match
        )
        add_edge(
            graph,
            node_id("process_event", row.run_id),
            node_id("sensor_anomaly", row.id),
            "RECORDED_EVENT",
            row.observed_at,
        )


def build_graph(
    session: Session,
    cutoff: datetime | None,
    anchor: ProductionBatch,
) -> nx.MultiDiGraph:
    """Return an as-of graph. The calling API chooses a focused subgraph."""
    graph = nx.MultiDiGraph()
    if cutoff is None:
        add_batch_node(graph, anchor, cutoff)
        return graph

    runs = {
        run.id: run
        for run in session.scalars(select(ProductionRun).where(ProductionRun.started_at <= cutoff))
    }
    inspections = list(
        session.scalars(select(QualityInspection).where(QualityInspection.inspected_at <= cutoff))
    )
    links = [
        link
        for link in session.scalars(select(RunBatchLink))
        if link.run_id in runs
        and (link.direction == "input" or known_at(runs[link.run_id].ended_at, cutoff) is not None)
    ]
    evidenced_batches = {run.batch_id for run in runs.values()}
    evidenced_batches.update(inspection.batch_id for inspection in inspections)
    evidenced_batches.update(link.batch_id for link in links)

    for stage in session.scalars(select(ManufacturingStage)):
        add_node(
            graph,
            "manufacturing_stage",
            stage.id,
            stage.name,
            operation=stage.operation,
            stage_number=stage.id,
        )
    for lot in session.scalars(
        select(MaterialLot).where(
            (MaterialLot.received_at <= cutoff) | MaterialLot.received_at.is_(None),
        )
    ):
        add_node(
            graph,
            "material_lot",
            lot.id,
            lot.lot_code,
            lot.source_record_id,
            lot.received_at,
            lot_code=lot.lot_code,
            material_code=lot.material_code,
            received_mass_kg=lot.received_mass_kg,
            sulfur_pct=lot.sulfur_pct,
            carbon_pct=lot.carbon_pct,
            hardness_hb=lot.hardness_hb,
        )
    for machine in session.scalars(
        select(Machine).where(
            (Machine.installed_at <= cutoff) | Machine.installed_at.is_(None),
        )
    ):
        add_node(
            graph,
            "machine",
            machine.id,
            machine.name,
            machine.source_record_id,
            machine.installed_at,
            machine_code=machine.machine_code,
            stage_id=machine.stage_id,
        )
    for batch in session.scalars(
        select(ProductionBatch).where(
            (ProductionBatch.released_at <= cutoff) | ProductionBatch.released_at.is_(None),
        )
    ):
        if (
            batch.released_at is None
            and batch.id != anchor.id
            and batch.id not in evidenced_batches
            and known_at(batch.completed_at, cutoff) is None
        ):
            continue
        add_batch_node(graph, batch, cutoff)
        if batch.material_lot_id is not None:
            add_edge(
                graph,
                node_id("material_lot", batch.material_lot_id),
                node_id("production_batch", batch.id),
                "SUPPLIED_TO",
                batch.released_at,
            )

    direct_runs: dict[int, list[ProductionRun]] = defaultdict(list)
    for run in runs.values():
        key = node_id("process_event", run.id)
        add_node(
            graph,
            "process_event",
            run.id,
            run.run_code,
            run.source_record_id,
            run.started_at,
            known_at(run.ended_at, cutoff),
            operation=run.operation,
            run_code=run.run_code,
            stage_id=run.stage_id,
        )
        if run.batch_id is not None:
            batch_key = node_id("production_batch", run.batch_id)
            add_edge(graph, batch_key, key, "RECORDED_EVENT", run.started_at)
            direct_runs[run.batch_id].append(run)
        add_edge(graph, key, node_id("machine", run.machine_id), "PROCESSED_BY", run.started_at)
        if run.stage_id is not None:
            add_edge(
                graph,
                key,
                node_id("manufacturing_stage", run.stage_id),
                "PASSED_THROUGH",
                run.started_at,
            )
    for batch_runs in direct_runs.values():
        ordered = sorted(batch_runs, key=lambda run: (run.started_at, run.id))
        for previous, following in pairwise(ordered):
            if previous.ended_at is not None and previous.ended_at <= following.started_at:
                add_edge(
                    graph,
                    node_id("process_event", previous.id),
                    node_id("process_event", following.id),
                    "FOLLOWED_BY",
                    following.started_at,
                )

    for link in links:
        run = runs[link.run_id]
        batch_key = node_id("production_batch", link.batch_id)
        run_key = node_id("process_event", run.id)
        if link.direction == "input":
            add_edge(
                graph,
                batch_key,
                run_key,
                "CONSUMED_BY",
                run.started_at,
                [link.source_record_id],
                quantity=link.quantity,
                unit=link.unit,
            )
        else:
            add_edge(
                graph,
                run_key,
                batch_key,
                "PRODUCED",
                run.ended_at,
                [link.source_record_id],
                quantity=link.quantity,
                unit=link.unit,
            )
    for material_input in session.scalars(select(RunMaterialInput)):
        run = runs.get(material_input.run_id)
        if run is not None:
            add_edge(
                graph,
                node_id("material_lot", material_input.material_lot_id),
                node_id("process_event", run.id),
                "SUPPLIED_TO",
                run.started_at,
                [material_input.source_record_id],
                quantity=material_input.quantity,
                unit=material_input.unit,
            )

    for event in session.scalars(
        select(MaintenanceEvent).where(
            MaintenanceEvent.started_at <= cutoff,
            MaintenanceEvent.completed_at <= cutoff,
        )
    ):
        add_node(
            graph,
            "maintenance_event",
            event.id,
            event.maintenance_code,
            event.source_record_id,
            event.started_at,
            event.completed_at,
            maintenance_type=event.maintenance_type,
            runs_since_previous_service=event.runs_since_previous_service,
        )
        add_edge(
            graph,
            node_id("machine", event.machine_id),
            node_id("maintenance_event", event.id),
            "RECORDED_EVENT",
            event.completed_at,
        )
    for inspection in inspections:
        key = node_id("quality_inspection", inspection.id)
        add_node(
            graph,
            "quality_inspection",
            inspection.id,
            inspection.inspection_code,
            inspection.source_record_id,
            inspection.inspected_at,
            outcome=inspection.outcome,
            inspected_units=inspection.inspected_units,
            defective_units=inspection.defective_units,
            average_hardness_hv=inspection.average_hardness_hv,
            max_dimension_error_mm=inspection.max_dimension_error_mm,
        )
        add_edge(
            graph,
            node_id("production_batch", inspection.batch_id),
            key,
            "INSPECTED_BY",
            inspection.inspected_at,
        )
        if inspection.run_id is not None:
            add_edge(
                graph,
                node_id("process_event", inspection.run_id),
                key,
                "INSPECTED_BY",
                inspection.inspected_at,
            )
    add_sensor_flags(session, graph, cutoff, runs)
    return graph
