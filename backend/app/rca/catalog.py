"""Consistent observation catalog for live and held-out investigation scoring."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.contracts import normalize_timestamp
from app.ml.artifacts import LoadedArtifact
from app.ml.features import STAGE_FEATURES, SUPERVISED_FEATURES, BatchFeatures, extract_features
from app.ml.training import frame, isolation_scores, label_examples, risk_probabilities
from app.models import Machine, MaintenanceEvent, MaterialLot, ProductionRun, QualityInspection
from app.rca.signals import MECHANISMS, Signal, assess_signal, squash


@dataclass(frozen=True)
class ServiceContext:
    last_service: MaintenanceEvent | None
    typical_runs: float | None
    completed_runs: int | None
    source_ids: tuple[int, ...]

    @property
    def overdue(self) -> bool:
        return (
            self.typical_runs is not None
            and self.completed_runs is not None
            and self.completed_runs > self.typical_runs
        )

    @property
    def strength(self) -> float:
        if not self.overdue:
            return 0.0
        return squash((self.completed_runs - self.typical_runs) / self.typical_runs)


@dataclass(frozen=True)
class HistoricalBatch:
    snapshot: BatchFeatures
    inspection: QualityInspection
    defective: bool


class Catalog:
    def __init__(self, session: Session, artifact: LoadedArtifact):
        self.artifact = artifact
        self.training_boundary = normalize_timestamp(artifact.metadata["split"]["test_begins_at"])
        snapshots = extract_features(session)
        self.snapshots = {row.batch_id: row for row in snapshots}
        self.runs = {run.id: run for run in session.scalars(select(ProductionRun))}
        self.machines = {machine.id: machine for machine in session.scalars(select(Machine))}
        self.lots = {lot.lot_code: lot for lot in session.scalars(select(MaterialLot))}
        self.inspections = {}
        for row in session.scalars(
            select(QualityInspection).order_by(
                QualityInspection.inspected_at,
                QualityInspection.id,
            )
        ):
            self.inspections.setdefault(row.batch_id, row)
        self.history = [
            HistoricalBatch(row.snapshot, self.inspections[row.snapshot.batch_id], bool(row.label))
            for row in label_examples(session, snapshots)
        ]
        self.history.sort(
            key=lambda row: (row.inspection.inspected_at, row.snapshot.batch_id), reverse=True
        )
        self.signals: dict[tuple[int, int], Signal] = {
            (row.batch_id, stage_id): assess_signal(stage, MECHANISMS[stage_id])
            for row in snapshots
            for stage_id, stage in row.stages.items()
        }
        self.stage_scores = {}
        for stage_id, fields in STAGE_FEATURES.items():
            eligible = [
                row
                for row in snapshots
                if stage_id in row.stages and row.stages[stage_id].has_observations
            ]
            if eligible:
                scores = isolation_scores(
                    artifact.models.stage_models[stage_id], frame(eligible, list(fields))
                )
                self.stage_scores.update(
                    {
                        (row.batch_id, stage_id): float(score)
                        for row, score in zip(eligible, scores, strict=True)
                    }
                )
        ready = [row for row in snapshots if row.ready]
        self.risks = {}
        if ready:
            self.risks = {
                row.batch_id: float(score)
                for row, score in zip(
                    ready,
                    risk_probabilities(
                        artifact.models.risk_model, frame(ready, SUPERVISED_FEATURES)
                    ),
                    strict=True,
                )
            }

        services = defaultdict(list)
        for service in session.scalars(
            select(MaintenanceEvent).order_by(
                MaintenanceEvent.completed_at,
                MaintenanceEvent.id,
            )
        ):
            services[service.machine_id].append(service)
        machine_runs = defaultdict(list)
        for run in sorted(
            self.runs.values(), key=lambda run: (run.ended_at or datetime.max, run.id)
        ):
            if run.ended_at is not None:
                machine_runs[run.machine_id].append((run.ended_at, run.source_record_id))
        self.services = services
        self.machine_runs = machine_runs
        self.machine_run_times = {
            key: [value[0] for value in rows] for key, rows in machine_runs.items()
        }
        self.service_cache: dict[int, ServiceContext] = {}

    def service_context(self, run_id: int) -> ServiceContext:
        if run_id in self.service_cache:
            return self.service_cache[run_id]
        run = self.runs[run_id]
        prior = [
            record
            for record in self.services[run.machine_id]
            if record.completed_at <= run.started_at
        ]
        latest = prior[-1] if prior else None
        cadence = [
            record
            for record in prior
            if record.maintenance_type == "preventive_service"
            and record.runs_since_previous_service > 0
        ][-5:]
        typical = (
            float(median([record.runs_since_previous_service for record in cadence]))
            if cadence
            else None
        )
        count = None
        sources = {record.source_record_id for record in cadence}
        if latest is not None:
            sources.add(latest.source_record_id)
            times = self.machine_run_times.get(run.machine_id, [])
            start = bisect_right(times, latest.completed_at)
            end = bisect_right(times, run.started_at)
            count = max(0, end - start)
            sources.update(source for _, source in self.machine_runs[run.machine_id][start:end])
        context = ServiceContext(latest, typical, count, tuple(sorted(sources)))
        self.service_cache[run_id] = context
        return context
