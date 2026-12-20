"""Read-only factory snapshot for the enterprise workspace."""

from collections import defaultdict
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.lineage.anomalies import RULES, TARGET_PARAMETERS, evaluate_reading
from app.models import (
    Machine,
    ManufacturingStage,
    MaterialLot,
    ProcessReading,
    ProductionBatch,
    ProductionRun,
    QualityInspection,
)
from app.queries import data_status
from app.rca.schemas import Incident
from app.rca.service import list_incidents
from app.rca.signals import MECHANISMS
from app.routes import SessionDep
from app.schemas import DataStatus, UtcDateTime

Status = Literal["normal", "anomaly", "quality_alert", "unknown"]
RECENT_RUNS = 5


class Telemetry(BaseModel):
    parameter: str
    value: float
    unit: str
    observed_at: UtcDateTime | None
    source_record_id: int


class RecentRun(BaseModel):
    id: int
    run_code: str
    batch_id: int | None
    batch_code: str | None
    machine_code: str
    started_at: UtcDateTime
    ended_at: UtcDateTime | None
    source_record_id: int


class AnomalyFlag(Telemetry):
    machine_code: str
    batch_id: int | None
    run_id: int
    rule_id: str


class MachineSnapshot(BaseModel):
    id: int
    name: str
    machine_code: str
    status: Status
    latest_run: RecentRun | None


class StageSnapshot(BaseModel):
    id: int
    name: str
    operation: str
    status: Status
    machine_count: int
    process_event_count: int
    anomalous_machines: int
    machines: list[MachineSnapshot]
    telemetry: list[Telemetry]
    telemetry_run: RecentRun | None
    recent_anomalies: list[AnomalyFlag]
    recent_runs: list[RecentRun]


class QualityDay(BaseModel):
    date: str
    inspections: int
    failed_inspections: int
    inspected_units: int
    defective_units: int
    defect_rate: float | None


class FactoryOverview(BaseModel):
    data: DataStatus
    observed_at: UtcDateTime | None
    anomalous_machines: int
    monitored_machines: int
    active_investigations: int
    defect_rate: float | None
    quality_trend: list[QualityDay]
    stages: list[StageSnapshot]
    recent_incidents: list[Incident]


def quality_trend(session: Session) -> list[QualityDay]:
    latest = session.scalar(select(func.max(QualityInspection.inspected_at)))
    if latest is None:
        return []
    day = func.date(QualityInspection.inspected_at)
    first = latest.date() - timedelta(days=13)
    rows = session.execute(
        select(
            day,
            func.count(),
            func.sum(case((QualityInspection.outcome == "fail", 1), else_=0)),
            func.coalesce(func.sum(QualityInspection.inspected_units), 0),
            func.coalesce(func.sum(QualityInspection.defective_units), 0),
        )
        .where(day >= first.isoformat())
        .group_by(day)
    )
    counts = {row[0]: row[1:] for row in rows}
    result = []
    for offset in range(14):
        date = (first + timedelta(days=offset)).isoformat()
        inspections, failures, units, defects = counts.get(date, (0, 0, 0, 0))
        result.append(
            QualityDay(
                date=date,
                inspections=inspections,
                failed_inspections=failures,
                inspected_units=units,
                defective_units=defects,
                defect_rate=defects / units if units else None,
            )
        )
    return result


def stage_snapshots(session: Session) -> list[StageSnapshot]:
    """Latest recorded run per machine, with up to five recent runs for evidence."""
    machines = list(session.scalars(select(Machine).order_by(Machine.machine_code)))
    ranked = select(
        ProductionRun.id,
        func.row_number()
        .over(
            partition_by=ProductionRun.machine_id,
            order_by=(ProductionRun.started_at.desc(), ProductionRun.id.desc()),
        )
        .label("position"),
    ).subquery()
    rows = session.execute(
        select(ProductionRun, Machine, ProductionBatch, MaterialLot)
        .join(ranked, ranked.c.id == ProductionRun.id)
        .join(Machine, Machine.id == ProductionRun.machine_id)
        .outerjoin(ProductionBatch, ProductionBatch.id == ProductionRun.batch_id)
        .outerjoin(MaterialLot, MaterialLot.id == ProductionBatch.material_lot_id)
        .where(ranked.c.position <= RECENT_RUNS)
        .order_by(ProductionRun.started_at.desc(), ProductionRun.id.desc())
    ).all()
    run_ids = [run.id for run, *_ in rows]
    readings = defaultdict(list)
    targets = defaultdict(dict)
    for row in session.scalars(
        select(ProcessReading)
        .where(ProcessReading.run_id.in_(run_ids))
        .order_by(ProcessReading.observed_at.desc(), ProcessReading.id.desc())
    ):
        readings[row.run_id].append(row)
        if row.parameter in TARGET_PARAMETERS:
            targets[(row.run_id, row.source_record_id, row.observed_at)][row.parameter] = (
                row.value,
                row.unit,
            )
    inspections = {}
    for row in session.scalars(
        select(QualityInspection)
        .where(QualityInspection.run_id.in_(run_ids))
        .order_by(QualityInspection.inspected_at.desc(), QualityInspection.id.desc())
    ):
        inspections.setdefault(row.run_id, row)

    stage_runs = defaultdict(list)
    stage_flags = defaultdict(list)
    latest_machine = {}
    telemetry_by_run = {}
    for run, machine, batch, lot in rows:
        record = RecentRun(
            id=run.id,
            run_code=run.run_code,
            batch_id=run.batch_id,
            batch_code=batch.batch_code if batch else None,
            machine_code=machine.machine_code,
            started_at=run.started_at,
            ended_at=run.ended_at,
            source_record_id=run.source_record_id,
        )
        stage_runs[run.stage_id].append(record)
        telemetry = {}
        flags = []
        monitored = False
        quality_alert = False
        for row in readings[run.id]:
            measurement = Telemetry(
                parameter=row.parameter,
                value=row.value,
                unit=row.unit,
                observed_at=row.observed_at,
                source_record_id=row.source_record_id,
            )
            telemetry.setdefault(row.parameter, measurement)
            rule = RULES.get(row.parameter)
            sample_targets = targets[(run.id, row.source_record_id, row.observed_at)]
            if (
                rule
                and rule.stage_id == run.stage_id
                and rule.unit == row.unit
                and (
                    rule.target_parameter is None
                    or sample_targets.get(rule.target_parameter, (None, None))[1] == row.unit
                )
            ):
                monitored = True
            match = evaluate_reading(
                row.parameter, row.value, row.unit, run.stage_id, sample_targets
            )
            if match:
                flags.append(
                    AnomalyFlag(
                        **measurement.model_dump(),
                        machine_code=machine.machine_code,
                        batch_id=run.batch_id,
                        run_id=run.id,
                        rule_id=match["rule_id"],
                    )
                )
        if run.stage_id == 1 and lot is not None:
            for channel, (parameter, value, unit) in zip(
                MECHANISMS[1].channels,
                (
                    ("sulfur_pct", lot.sulfur_pct, "%"),
                    ("carbon_pct", lot.carbon_pct, "%"),
                    ("hardness_hb", lot.hardness_hb, "HB"),
                ),
                strict=True,
            ):
                if value is not None:
                    monitored = True
                    telemetry[parameter] = Telemetry(
                        parameter=parameter,
                        value=value,
                        unit=unit,
                        observed_at=lot.received_at,
                        source_record_id=lot.source_record_id,
                    )
                    if not channel.lower <= value <= channel.upper:
                        flags.append(
                            AnomalyFlag(
                                **telemetry[parameter].model_dump(),
                                machine_code=machine.machine_code,
                                batch_id=run.batch_id,
                                run_id=run.id,
                                rule_id="material_operating_range",
                            )
                        )
        if run.stage_id == 6 and (inspection := inspections.get(run.id)) is not None:
            for parameter, value, unit in (
                ("inspected_units", inspection.inspected_units, "units"),
                ("defective_units", inspection.defective_units, "units"),
                ("average_hardness_hv", inspection.average_hardness_hv, "HV"),
                ("max_dimension_error_mm", inspection.max_dimension_error_mm, "mm"),
            ):
                if value is not None:
                    telemetry[parameter] = Telemetry(
                        parameter=parameter,
                        value=value,
                        unit=unit,
                        observed_at=inspection.inspected_at,
                        source_record_id=inspection.source_record_id,
                    )
            quality_alert = inspection.outcome == "fail" or bool(inspection.defective_units)
            monitored = inspection.outcome in ("pass", "fail")
        telemetry_by_run[run.id] = list(telemetry.values())
        stage_flags[run.stage_id].extend(flags)
        status: Status = (
            "anomaly"
            if flags
            else "quality_alert"
            if quality_alert
            else "normal"
            if monitored
            else "unknown"
        )
        latest_machine.setdefault(machine.id, (record, status))

    event_counts = dict(
        session.execute(
            select(ProductionRun.stage_id, func.count()).group_by(ProductionRun.stage_id)
        ).all()
    )
    result = []
    for stage in session.scalars(select(ManufacturingStage).order_by(ManufacturingStage.id)):
        members = []
        for machine in machines:
            if machine.stage_id != stage.id:
                continue
            latest_run, status = latest_machine.get(machine.id, (None, "unknown"))
            members.append(
                MachineSnapshot(
                    id=machine.id,
                    name=machine.name,
                    machine_code=machine.machine_code,
                    status=status,
                    latest_run=latest_run,
                )
            )
        states = {machine.status for machine in members}
        status = (
            "anomaly"
            if "anomaly" in states
            else "quality_alert"
            if "quality_alert" in states
            else "normal"
            if states == {"normal"}
            else "unknown"
        )
        recent = stage_runs[stage.id]
        latest_run = recent[0] if recent else None
        result.append(
            StageSnapshot(
                id=stage.id,
                name=stage.name,
                operation=stage.operation,
                status=status,
                machine_count=len(members),
                process_event_count=event_counts.get(stage.id, 0),
                anomalous_machines=sum(machine.status == "anomaly" for machine in members),
                machines=members,
                telemetry=telemetry_by_run.get(latest_run.id, []) if latest_run else [],
                telemetry_run=latest_run,
                recent_anomalies=sorted(
                    stage_flags[stage.id],
                    key=lambda item: item.observed_at.isoformat() if item.observed_at else "",
                    reverse=True,
                )[:12],
                recent_runs=recent[:8],
            )
        )
    return result


router = APIRouter(prefix="/api/factory", tags=["factory"])


@router.get("/overview", response_model=FactoryOverview)
def overview(session: SessionDep) -> FactoryOverview:
    data = data_status(session)
    stages = stage_snapshots(session)
    observed_at = session.scalar(select(func.max(QualityInspection.inspected_at)))
    return FactoryOverview(
        data=data,
        observed_at=observed_at,
        anomalous_machines=sum(stage.anomalous_machines for stage in stages),
        monitored_machines=sum(
            machine.status in ("normal", "anomaly")
            for stage in stages
            if stage.id in (1, 2, 3, 4, 5)
            for machine in stage.machines
        ),
        active_investigations=data.counts["investigations"],
        defect_rate=data.defective_units / data.inspected_units if data.inspected_units else None,
        quality_trend=quality_trend(session),
        stages=stages,
        recent_incidents=list_incidents(session, 1, 6, None, None).items,
    )
