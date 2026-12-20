"""Normalized synthetic manufacturing records and investigation schema."""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utc_now() -> datetime:
    """Store UTC consistently in SQLite, which lacks timezone-aware datetimes."""
    return datetime.now(UTC).replace(tzinfo=None)


class SourceRecord(Base):
    __tablename__ = "source_records"
    __table_args__ = (UniqueConstraint("source_system", "record_type", "external_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_system: Mapped[str] = mapped_column(String(100))
    record_type: Mapped[str] = mapped_column(String(100))
    external_id: Mapped[str] = mapped_column(String(150))
    payload: Mapped[dict] = mapped_column(JSON)
    canonical_hash: Mapped[str | None] = mapped_column(String(64))
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class ManufacturingStage(Base):
    __tablename__ = "manufacturing_stages"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    operation: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(150))


class Machine(Base):
    __tablename__ = "machines"

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_code: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(150))
    stage_id: Mapped[int | None] = mapped_column(ForeignKey("manufacturing_stages.id"), index=True)
    installed_at: Mapped[datetime | None] = mapped_column(DateTime)
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class Operator(Base):
    __tablename__ = "operators"

    id: Mapped[int] = mapped_column(primary_key=True)
    operator_code: Mapped[str] = mapped_column(String(100), unique=True)
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class MaterialLot(Base):
    __tablename__ = "material_lots"

    id: Mapped[int] = mapped_column(primary_key=True)
    lot_code: Mapped[str] = mapped_column(String(100), unique=True)
    material_code: Mapped[str] = mapped_column(String(100), index=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime)
    received_mass_kg: Mapped[float | None] = mapped_column(Float)
    sulfur_pct: Mapped[float | None] = mapped_column(Float)
    carbon_pct: Mapped[float | None] = mapped_column(Float)
    hardness_hb: Mapped[float | None] = mapped_column(Float)
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class ProductionBatch(Base):
    __tablename__ = "production_batches"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_batch_quantity"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_code: Mapped[str] = mapped_column(String(100), unique=True)
    product_code: Mapped[str] = mapped_column(String(100), index=True)
    quantity: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(30))
    material_lot_id: Mapped[int | None] = mapped_column(ForeignKey("material_lots.id"), index=True)
    material_consumed_kg: Mapped[float | None] = mapped_column(Float)
    released_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class ProductionRun(Base):
    __tablename__ = "production_runs"
    __table_args__ = (
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ck_run_time"),
        Index("ix_run_machine_started", "machine_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_code: Mapped[str] = mapped_column(String(100), unique=True)
    operation: Mapped[str] = mapped_column(String(100))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("production_batches.id"), index=True)
    stage_id: Mapped[int | None] = mapped_column(ForeignKey("manufacturing_stages.id"), index=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"))
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("operators.id"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime)
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class RunBatchLink(Base):
    __tablename__ = "run_batch_links"
    __table_args__ = (
        CheckConstraint("direction IN ('input', 'output')", name="ck_batch_direction"),
        CheckConstraint("quantity > 0", name="ck_run_batch_quantity"),
        UniqueConstraint("run_id", "batch_id", "direction"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("production_runs.id"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("production_batches.id"), index=True)
    direction: Mapped[str] = mapped_column(String(6))
    quantity: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(30))
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class RunMaterialInput(Base):
    __tablename__ = "run_material_inputs"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_material_quantity"),
        UniqueConstraint("run_id", "material_lot_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("production_runs.id"), index=True)
    material_lot_id: Mapped[int] = mapped_column(ForeignKey("material_lots.id"), index=True)
    quantity: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(30))
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class ProcessReading(Base):
    __tablename__ = "process_readings"
    __table_args__ = (Index("ix_reading_run_parameter_time", "run_id", "parameter", "observed_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("production_runs.id"))
    parameter: Mapped[str] = mapped_column(String(100))
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(30))
    observed_at: Mapped[datetime] = mapped_column(DateTime)
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class MaintenanceEvent(Base):
    __tablename__ = "maintenance_events"
    __table_args__ = (
        CheckConstraint("completed_at >= started_at", name="ck_maintenance_time"),
        CheckConstraint("runs_since_previous_service >= 0", name="ck_maintenance_runs"),
        Index("ix_maintenance_machine_started", "machine_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    maintenance_code: Mapped[str] = mapped_column(String(100), unique=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    completed_at: Mapped[datetime] = mapped_column(DateTime)
    maintenance_type: Mapped[str] = mapped_column(String(100))
    runs_since_previous_service: Mapped[int]
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class QualityInspection(Base):
    __tablename__ = "quality_inspections"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('pass', 'fail', 'inconclusive')", name="ck_inspection_outcome"
        ),
        Index("ix_inspection_batch_time", "batch_id", "inspected_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    inspection_code: Mapped[str] = mapped_column(String(100), unique=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("production_batches.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("production_runs.id"), index=True)
    inspected_at: Mapped[datetime] = mapped_column(DateTime)
    outcome: Mapped[str] = mapped_column(String(12))
    inspected_units: Mapped[int | None]
    defective_units: Mapped[int | None]
    average_hardness_hv: Mapped[float | None] = mapped_column(Float)
    max_dimension_error_mm: Mapped[float | None] = mapped_column(Float)
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class Defect(Base):
    __tablename__ = "defects"
    __table_args__ = (CheckConstraint("affected_units > 0", name="ck_defect_affected_units"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    defect_code: Mapped[str] = mapped_column(String(100), unique=True)
    inspection_id: Mapped[int] = mapped_column(ForeignKey("quality_inspections.id"), index=True)
    defect_type: Mapped[str] = mapped_column(String(100), index=True)
    affected_units: Mapped[int]
    description: Mapped[str | None] = mapped_column(Text)
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)


class Investigation(Base):
    __tablename__ = "investigations"

    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    method_version: Mapped[str] = mapped_column(String(100))
    fingerprint: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    cutoff_at: Mapped[datetime | None] = mapped_column(DateTime)
    model_version: Mapped[str | None] = mapped_column(String(64))
    audit_payload: Mapped[dict | None] = mapped_column(JSON)
    graph_payload: Mapped[dict | None] = mapped_column(JSON)


class InvestigationReview(Base):
    __tablename__ = "investigation_reviews"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'in_review', 'reviewed')", name="ck_review_status"),
    )

    investigation_id: Mapped[int] = mapped_column(ForeignKey("investigations.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    note: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class RootCauseCandidate(Base):
    __tablename__ = "root_cause_candidates"
    __table_args__ = (
        CheckConstraint("rank > 0", name="ck_candidate_rank"),
        CheckConstraint("score >= 0 AND score <= 1", name="ck_candidate_score"),
        UniqueConstraint("investigation_id", "rank"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    investigation_id: Mapped[int] = mapped_column(ForeignKey("investigations.id"), index=True)
    hypothesis: Mapped[str] = mapped_column(Text)
    rank: Mapped[int]
    score: Mapped[float] = mapped_column(Float)
    rationale: Mapped[str] = mapped_column(Text)
    candidate_key: Mapped[str | None] = mapped_column(String(100))
    stage_id: Mapped[int | None] = mapped_column(ForeignKey("manufacturing_stages.id"), index=True)
    details: Mapped[dict | None] = mapped_column(JSON)


class CandidateEvidence(Base):
    __tablename__ = "candidate_evidence"
    __table_args__ = (UniqueConstraint("candidate_id", "source_record_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("root_cause_candidates.id"), index=True)
    source_record_id: Mapped[int] = mapped_column(ForeignKey("source_records.id"), index=True)
    explanation: Mapped[str] = mapped_column(Text)
    stance: Mapped[str | None] = mapped_column(String(20))
