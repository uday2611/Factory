"""Atomic immutable investigation snapshots and incident queries."""

import hashlib
import json
from collections import defaultdict
from math import ceil

from sqlalchemy import func, insert, or_, select
from sqlalchemy.orm import Session

from app.lineage.graph import build_graph
from app.lineage.schemas import LineageResponse
from app.lineage.service import evidence_records, lineage, resolve_context
from app.lineage.tracing import upstream_trace
from app.ml.artifacts import LoadedArtifact
from app.models import (
    CandidateEvidence,
    Defect,
    Investigation,
    ProductionBatch,
    QualityInspection,
    RootCauseCandidate,
)
from app.rca.catalog import Catalog
from app.rca.ranking import analyze
from app.rca.schemas import Incident, InvestigationGraph, InvestigationResponse
from app.schemas import Page


class DefectRequired(ValueError):
    pass


class InvestigationNotFound(ValueError):
    pass


class LegacyInvestigation(ValueError):
    pass


def record_fingerprint(payload: dict, graph: dict) -> str:
    canonical = json.dumps(
        {"analysis": payload, "graph": graph},
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def stored_response(record: Investigation) -> InvestigationResponse:
    if record.audit_payload is None or record.fingerprint is None:
        raise LegacyInvestigation("This earlier investigation has no Phase 5 audit snapshot")
    return InvestigationResponse.model_validate(
        {
            **record.audit_payload,
            "id": record.id,
            "created_at": record.created_at,
            "fingerprint": record.fingerprint,
        }
    )


def create_investigation(
    session: Session,
    identifier: str,
    artifact: LoadedArtifact,
) -> tuple[InvestigationResponse, bool]:
    """Run the complete analysis and persist the exact responses in one write transaction."""
    context = resolve_context(session, identifier, None)
    if context.defect_inspection_id is None or context.cutoff is None:
        raise DefectRequired("A batch with an observed defect is required for an investigation")
    inspection = session.get(QualityInspection, context.defect_inspection_id)
    defect = session.scalar(
        select(Defect).where(Defect.inspection_id == inspection.id).order_by(Defect.id).limit(1)
    )
    if defect is None:
        raise DefectRequired("The selected defect inspection has no persisted defect record")
    catalog = Catalog(session, artifact)
    graph = build_graph(session, context.cutoff, context.batch)
    analysis = analyze(
        catalog,
        context.batch.id,
        context.batch.batch_code,
        inspection,
        defect.id,
        upstream_trace(graph, context.focus),
    )
    focused = lineage(session, identifier, context.cutoff, "both", 300, 8, 60, prepared_graph=graph)
    ranks = defaultdict(list)
    for candidate in analysis.candidates:
        ranks[candidate.process_event_id].append(candidate.rank)
    for element in focused.elements.nodes:
        if element.data.type == "process_event" and element.data.record_id in ranks:
            element.data.attributes["candidate_ranks"] = ranks[element.data.record_id]
    evidence_ids = {inspection.source_record_id, defect.source_record_id}
    evidence_ids.update(
        source_id for candidate in analysis.candidates for source_id in candidate.source_record_ids
    )
    ordered = sorted(evidence_ids)
    evidence = []
    for index in range(0, len(ordered), 500):
        evidence.extend(evidence_records(session, set(ordered[index : index + 500])))
    payload = analysis.model_dump(mode="json")
    payload["evidence"] = [record.model_dump(mode="json") for record in evidence]
    graph_payload = focused.model_dump(mode="json")
    fingerprint = record_fingerprint(payload, graph_payload)
    existing = session.scalar(select(Investigation).where(Investigation.fingerprint == fingerprint))
    if existing is not None:
        return stored_response(existing), False
    record = Investigation(
        defect_id=defect.id,
        method_version=analysis.method_version,
        fingerprint=fingerprint,
        cutoff_at=context.cutoff,
        model_version=analysis.model_context.model_version,
        audit_payload=payload,
        graph_payload=graph_payload,
    )
    session.add(record)
    session.flush()
    for candidate in analysis.candidates:
        row = RootCauseCandidate(
            investigation_id=record.id,
            hypothesis=candidate.name,
            candidate_key=candidate.candidate_key,
            rank=candidate.rank,
            score=candidate.score,
            rationale=candidate.explanation,
            stage_id=candidate.stage_id,
            details=candidate.model_dump(mode="json"),
        )
        session.add(row)
        session.flush()
        support, conflict = defaultdict(set), defaultdict(set)
        for item in candidate.supporting_evidence:
            for source_id in item.source_record_ids:
                support[source_id].add(item.kind)
        for item in candidate.conflicting_evidence:
            for source_id in item.source_record_ids:
                conflict[source_id].add(item.kind)
        rows = []
        for source_id in candidate.source_record_ids:
            stance = (
                "both"
                if support[source_id] and conflict[source_id]
                else "support"
                if support[source_id]
                else "conflict"
                if conflict[source_id]
                else "context"
            )
            rows.append(
                {
                    "candidate_id": row.id,
                    "source_record_id": source_id,
                    "stance": stance,
                    "explanation": "Supporting categories: "
                    + ", ".join(sorted(support[source_id]))
                    + ". Conflicting categories: "
                    + ", ".join(sorted(conflict[source_id]))
                    + ". See the immutable candidate audit for details.",
                }
            )
        if rows:
            session.execute(insert(CandidateEvidence), rows)
    return stored_response(record), True


def get_investigation(session: Session, investigation_id: int) -> InvestigationResponse:
    record = session.get(Investigation, investigation_id)
    if record is None:
        raise InvestigationNotFound("Investigation not found")
    return stored_response(record)


def investigation_graph(session: Session, investigation_id: int) -> InvestigationGraph:
    record = session.get(Investigation, investigation_id)
    if record is None:
        raise InvestigationNotFound("Investigation not found")
    if record.graph_payload is None or record.fingerprint is None:
        raise LegacyInvestigation("This earlier investigation has no Phase 5 graph snapshot")
    return InvestigationGraph(
        investigation_id=record.id,
        fingerprint=record.fingerprint,
        graph=LineageResponse.model_validate(record.graph_payload),
    )


def list_incidents(
    session: Session, page: int, page_size: int, search: str | None, investigated: bool | None
) -> Page[Incident]:
    latest = (
        select(func.max(Investigation.id))
        .where(
            Investigation.defect_id == Defect.id,
        )
        .correlate(Defect)
        .scalar_subquery()
    )
    statement = (
        select(Defect, QualityInspection, ProductionBatch, latest)
        .join(
            QualityInspection,
            QualityInspection.id == Defect.inspection_id,
        )
        .join(ProductionBatch, ProductionBatch.id == QualityInspection.batch_id)
    )
    if search:
        statement = statement.where(
            or_(
                ProductionBatch.batch_code.icontains(search, autoescape=True),
                Defect.defect_code.icontains(search, autoescape=True),
            )
        )
    if investigated is not None:
        statement = statement.where(latest.is_not(None) if investigated else latest.is_(None))
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    records = session.execute(
        statement.order_by(QualityInspection.inspected_at.desc(), Defect.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return Page(
        items=[
            Incident(
                defect_id=defect.id,
                defect_code=defect.defect_code,
                defect_type=defect.defect_type,
                affected_units=defect.affected_units,
                batch_id=batch.id,
                batch_code=batch.batch_code,
                inspection_id=inspection.id,
                inspected_at=inspection.inspected_at,
                latest_investigation_id=investigation_id,
            )
            for defect, inspection, batch, investigation_id in records
        ],
        page=page,
        page_size=page_size,
        total=total,
        total_pages=ceil(total / page_size),
    )
