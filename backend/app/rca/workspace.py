"""Human review, original records and cutoff-compatible cross-batch impact."""

from collections import Counter
from math import ceil
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.ingestion.contracts import normalize_timestamp
from app.lineage.graph import build_graph, node_id
from app.lineage.schemas import GraphNodeData, ResourceMatch
from app.lineage.tracing import neighbors, related_batches, upstream_trace
from app.models import InvestigationReview, ProductionBatch, SourceRecord, utc_now
from app.rca.routes import InvestigationId, read_investigation
from app.rca.service import record_fingerprint
from app.rca.signals import MECHANISMS
from app.routes import PageNumber, PageSize, SessionDep
from app.schemas import UtcDateTime

router = APIRouter(prefix="/api", tags=["investigation-workspace"])
ReviewStatus = Literal["pending", "in_review", "reviewed"]
Priority = Literal[
    "higher_inspection_priority", "further_investigation_required", "lower_observed_risk"
]
METHOD = "impact-1.0.0"
ASSUMPTIONS = [
    "Only observations at or before the saved defect inspection cutoff are used. "
    "The comparison is computed from currently imported observations at that cutoff.",
    "Higher priority requires an actionable focal mechanism and a corresponding shared "
    "resource or production window with an observed range anomaly (or the same abnormal lot).",
    "Further investigation covers other strong links, range flags, or absent/nonpassing "
    "inspections. "
    "Lower observed risk requires an observed pass, no matched range flag and only weaker links.",
    "Priority is a human inspection recommendation. Shared resources and anomalies "
    "do not establish defects.",
    "Financial exposure is a hypothetical inspection budget: recorded quantity times the assumed "
    "USD cost per unit for higher-priority and further-investigation batches. Lower-priority "
    "batches contribute zero additional budget. No actual costs or loss probabilities "
    "are available.",
]


class ReviewRequest(BaseModel):
    status: ReviewStatus
    note: Annotated[str, Field(max_length=2000)] = ""


class ReviewResponse(ReviewRequest):
    investigation_id: int
    updated_at: UtcDateTime | None = None


class OriginalRecord(BaseModel):
    id: int
    source_system: str
    record_type: str
    external_id: str
    imported_at: UtcDateTime
    canonical_hash: str | None
    payload: dict


class ImpactMatch(ResourceMatch):
    resource_label: str
    relevant_to_candidate: bool


class ImpactBatch(BaseModel):
    batch_id: int
    batch_code: str
    quantity: float
    unit: str
    inspection_outcome: Literal["pass", "fail", "inconclusive"] | None
    priority: Priority
    reasons: list[str]
    matches: list[ImpactMatch]
    anomalies: list[GraphNodeData]
    source_record_ids: list[int]
    simulated_exposure_usd: float


class SharedResource(BaseModel):
    kind: str
    resource_node_id: str
    label: str
    batch_count: int


class ImpactResponse(BaseModel):
    investigation_id: int
    investigation_fingerprint: str
    impact_fingerprint: str
    method_version: str
    model_version: str
    cutoff_at: UtcDateTime
    window_minutes: int
    assumed_cost_per_unit_usd: float
    total: int
    page: int
    page_size: int
    total_pages: int
    priority_counts: dict[str, int]
    simulated_exposure_usd: float
    exposure_units: dict[str, float]
    shared_resources: list[SharedResource]
    items: list[ImpactBatch]
    assumptions: list[str]


def review_response(row, investigation_id: int) -> ReviewResponse:
    return ReviewResponse(
        investigation_id=investigation_id,
        status=row.status if row else "pending",
        note=row.note if row else "",
        updated_at=row.updated_at if row else None,
    )


@router.get("/source-records/{record_id}", response_model=OriginalRecord)
def original_record(record_id: int, session: SessionDep) -> OriginalRecord:
    row = session.get(SourceRecord, record_id)
    if row is None:
        raise HTTPException(404, "Original source record not found")
    return OriginalRecord.model_validate(row, from_attributes=True)


@router.get("/investigations/{id}/review", response_model=ReviewResponse)
def read_review(id: InvestigationId, session: SessionDep) -> ReviewResponse:
    read_investigation(session, id)
    return review_response(session.get(InvestigationReview, id), id)


@router.post("/investigations/{id}/review", response_model=ReviewResponse)
def update_review(id: InvestigationId, body: ReviewRequest, request: Request) -> ReviewResponse:
    database = request.app.state.database
    with database.import_lock, database.session_factory() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        read_investigation(session, id)
        row = session.get(InvestigationReview, id)
        if row is None:
            row = InvestigationReview(investigation_id=id, status=body.status, note=body.note)
            session.add(row)
        elif row.status != body.status or row.note != body.note:
            row.status, row.note, row.updated_at = body.status, body.note, utc_now()
        session.flush()
        result = review_response(row, id)
        session.commit()
        return result


def material_flag(attributes: dict) -> bool:
    return any(
        value is not None and not channel.lower <= value <= channel.upper
        for channel in MECHANISMS[1].channels
        if (value := attributes.get(channel.median.removeprefix("material_"))) is not None
    )


def assess_impact(
    graph, batch, actionable_events: set[str], material_origins: set[str], cost: float
):
    matches, flagged, sources = [], {}, set(batch.source_record_ids)
    relevant_flag, abnormal_material = False, False
    for match in batch.matches:
        resource = graph.nodes[match.resource_node_id]
        material_relevant = match.kind == "material_lot" and bool(
            material_origins.intersection(match.context_node_ids)
        )
        relevant = match.focus_event_id in actionable_events or material_relevant
        matches.append(
            ImpactMatch(
                **match.model_dump(),
                resource_label=resource["label"],
                relevant_to_candidate=relevant,
            )
        )
        sources.update(resource["source_record_ids"])
        if material_relevant and material_flag(resource["attributes"]):
            abnormal_material = True
        if match.related_event_id:
            for key in neighbors(graph, match.related_event_id, "RECORDED_EVENT"):
                node = graph.nodes[key]
                if node["type"] == "sensor_anomaly":
                    flagged[key] = GraphNodeData.model_validate(node)
                    sources.update(node["source_record_ids"])
                    relevant_flag = relevant_flag or relevant
    key = node_id("production_batch", batch.batch_id)
    for inspection in neighbors(graph, key, "INSPECTED_BY"):
        sources.update(graph.nodes[inspection]["source_record_ids"])
    details = graph.nodes[key]["attributes"]
    strong_link = any(
        match.kind in ("material_lot", "downstream_batch", "process_event")
        or match.relevant_to_candidate
        for match in matches
    )
    reasons = [
        f"Shared {match.kind.replace('_', ' ')}: {match.resource_label}"
        + (f" ({match.gap_minutes:g} minute gap)" if match.gap_minutes is not None else "")
        for match in matches
    ]
    if relevant_flag or abnormal_material:
        priority = "higher_inspection_priority"
        reasons.append("Observed anomaly on a shared candidate-related event or material lot.")
    elif strong_link or flagged or batch.inspection_outcome != "pass":
        priority = "further_investigation_required"
        reasons.append(
            "Resource connection, threshold evidence or incomplete/nonpassing quality "
            "evidence warrants review."
        )
    else:
        priority = "lower_observed_risk"
        reasons.append(
            "Earlier inspection passed; no range flags on matched events and only weaker "
            "links observed."
        )
    quantity = details["quantity"]
    return ImpactBatch(
        batch_id=batch.batch_id,
        batch_code=batch.batch_code,
        quantity=quantity,
        unit=details["unit"],
        inspection_outcome=batch.inspection_outcome,
        priority=priority,
        reasons=reasons,
        matches=matches,
        anomalies=[flagged[key] for key in sorted(flagged)],
        source_record_ids=sorted(sources),
        simulated_exposure_usd=round(quantity * cost, 2)
        if priority != "lower_observed_risk"
        else 0,
    )


@router.get("/investigations/{id}/impact", response_model=ImpactResponse)
def impact(
    id: InvestigationId,
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    window_minutes: Annotated[int, Query(ge=0, le=10080)] = 60,
    cost_per_unit: Annotated[float, Query(ge=0, le=100000)] = 5.0,
) -> ImpactResponse:
    audit = read_investigation(session, id)
    anchor = session.get(ProductionBatch, audit.batch_id)
    cutoff = normalize_timestamp(audit.cutoff_at)
    graph = build_graph(session, cutoff, anchor)
    focus = node_id("production_batch", audit.batch_id)
    trace = upstream_trace(graph, focus)
    candidates = [row for row in audit.candidates if row.actionable]
    events = {node_id("process_event", row.process_event_id) for row in candidates}
    origins = {
        node_id("production_batch", row.origin_batch_id)
        for row in candidates
        if row.candidate_key == "material_quality"
    }
    rows = [
        assess_impact(graph, batch, events, origins, cost_per_unit)
        for batch in related_batches(graph, focus, trace, cutoff, window_minutes)
    ]
    priorities = (
        "higher_inspection_priority",
        "further_investigation_required",
        "lower_observed_risk",
    )
    rows.sort(key=lambda row: (priorities.index(row.priority), row.batch_id))
    counts = Counter(row.priority for row in rows)
    resources = Counter(
        (match.kind, match.resource_node_id, match.resource_label)
        for row in rows
        for match in row.matches
    )
    units = Counter()
    for row in rows:
        if row.priority != "lower_observed_risk":
            units[row.unit] += row.quantity
    fingerprint = record_fingerprint(
        {
            "investigation": audit.fingerprint,
            "method": METHOD,
            "window": window_minutes,
            "unit_cost": cost_per_unit,
            "rows": [row.model_dump(mode="json") for row in rows],
        },
        {},
    )
    return ImpactResponse(
        investigation_id=id,
        investigation_fingerprint=audit.fingerprint,
        impact_fingerprint=fingerprint,
        method_version=METHOD,
        model_version=audit.model_context.model_version,
        cutoff_at=audit.cutoff_at,
        window_minutes=window_minutes,
        assumed_cost_per_unit_usd=cost_per_unit,
        total=len(rows),
        page=page,
        page_size=page_size,
        total_pages=ceil(len(rows) / page_size),
        priority_counts={key: counts[key] for key in priorities},
        simulated_exposure_usd=round(sum(row.simulated_exposure_usd for row in rows), 2),
        exposure_units=dict(units),
        shared_resources=[
            SharedResource(kind=kind, resource_node_id=resource, label=label, batch_count=count)
            for (kind, resource, label), count in sorted(
                resources.items(), key=lambda item: (-item[1], item[0])
            )
        ],
        items=rows[(page - 1) * page_size : page * page_size],
        assumptions=ASSUMPTIONS,
    )
