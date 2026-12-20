"""Database-backed read models for factory and batch APIs."""

from collections import defaultdict
from collections.abc import Callable
from math import ceil

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.ingestion.contracts import INPUT_SCHEMAS
from app.models import (
    Defect,
    Investigation,
    Machine,
    MaintenanceEvent,
    ManufacturingStage,
    MaterialLot,
    ProcessReading,
    ProductionBatch,
    ProductionRun,
    QualityInspection,
    RunBatchLink,
    SourceRecord,
)
from app.schemas import (
    BatchDetail,
    BatchResponse,
    DataStatus,
    InspectionResponse,
    MachineResponse,
    MaterialResponse,
    Page,
    ProcessEventResponse,
    SensorResponse,
    StageResponse,
)


def paginate(
    session: Session, statement, order_by: tuple, page: int, page_size: int, convert: Callable
) -> Page:
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = session.execute(
        statement.order_by(*order_by).offset((page - 1) * page_size).limit(page_size)
    )
    return Page(
        items=[convert(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=ceil(total / page_size),
    )


def data_status(session: Session) -> DataStatus:
    models = {
        "material_lots": MaterialLot,
        "machines": Machine,
        "manufacturing_stages": ManufacturingStage,
        "production_batches": ProductionBatch,
        "process_events": ProductionRun,
        "sensor_measurements": ProcessReading,
        "maintenance_events": MaintenanceEvent,
        "inspection_results": QualityInspection,
        "defects": Defect,
        "investigations": Investigation,
        "source_records": SourceRecord,
    }
    counts = {
        name: session.scalar(select(func.count()).select_from(model)) or 0
        for name, model in models.items()
    }
    observations = dict.fromkeys(INPUT_SCHEMAS, 0)
    for name, count in session.execute(
        select(SourceRecord.record_type, func.count(SourceRecord.id))
        .where(SourceRecord.record_type.in_(INPUT_SCHEMAS))
        .group_by(SourceRecord.record_type)
    ):
        observations[name] = count
    inspection_counts = dict(
        session.execute(
            select(QualityInspection.outcome, func.count(QualityInspection.id)).group_by(
                QualityInspection.outcome
            )
        ).all()
    )
    inspected_units, defective_units = session.execute(
        select(
            func.coalesce(func.sum(QualityInspection.inspected_units), 0),
            func.coalesce(func.sum(QualityInspection.defective_units), 0),
        )
    ).one()
    return DataStatus(
        has_data=counts["source_records"] > 0,
        counts=counts,
        observations=observations,
        last_imported_at=session.scalar(select(func.max(SourceRecord.imported_at))),
        passed_inspections=inspection_counts.get("pass", 0),
        failed_inspections=inspection_counts.get("fail", 0),
        inspected_units=inspected_units,
        defective_units=defective_units,
    )


LATEST_OUTCOME = (
    select(QualityInspection.outcome)
    .where(QualityInspection.batch_id == ProductionBatch.id)
    .order_by(QualityInspection.inspected_at.desc(), QualityInspection.id.desc())
    .limit(1)
    .correlate(ProductionBatch)
    .scalar_subquery()
)


def batch_statement():
    return select(
        ProductionBatch,
        MaterialLot.lot_code,
        LATEST_OUTCOME.label("inspection_outcome"),
    ).outerjoin(MaterialLot, ProductionBatch.material_lot_id == MaterialLot.id)


def batch_response(row) -> BatchResponse:
    batch, lot_code, outcome = row
    return BatchResponse(
        id=batch.id,
        batch_code=batch.batch_code,
        product_code=batch.product_code,
        quantity=batch.quantity,
        unit=batch.unit,
        lot_code=lot_code,
        material_consumed_kg=batch.material_consumed_kg,
        released_at=batch.released_at,
        completed_at=batch.completed_at,
        inspection_outcome=outcome,
    )


def list_batches(
    session: Session,
    page: int,
    page_size: int,
    search: str | None,
    lot_code: str | None,
    product_code: str | None,
    outcome: str | None,
    released_from,
    released_to,
) -> Page[BatchResponse]:
    statement = batch_statement()
    if search:
        statement = statement.where(
            or_(
                ProductionBatch.batch_code.icontains(search, autoescape=True),
                ProductionBatch.product_code.icontains(search, autoescape=True),
                MaterialLot.lot_code.icontains(search, autoescape=True),
            )
        )
    if lot_code is not None:
        statement = statement.where(MaterialLot.lot_code == lot_code)
    if product_code is not None:
        statement = statement.where(ProductionBatch.product_code == product_code)
    if outcome is not None:
        statement = statement.where(
            LATEST_OUTCOME.is_(None) if outcome == "uninspected" else outcome == LATEST_OUTCOME
        )
    if released_from is not None:
        statement = statement.where(ProductionBatch.released_at >= released_from)
    if released_to is not None:
        statement = statement.where(ProductionBatch.released_at <= released_to)
    return paginate(
        session,
        statement,
        (ProductionBatch.released_at, ProductionBatch.id),
        page,
        page_size,
        batch_response,
    )


def inspection_statement():
    return (
        select(QualityInspection, ProductionBatch.batch_code, ProductionRun.run_code)
        .join(ProductionBatch, QualityInspection.batch_id == ProductionBatch.id)
        .outerjoin(ProductionRun, QualityInspection.run_id == ProductionRun.id)
    )


def inspection_response(row) -> InspectionResponse:
    record, batch_code, run_code = row
    return InspectionResponse(
        id=record.id,
        inspection_code=record.inspection_code,
        batch_id=record.batch_id,
        batch_code=batch_code,
        run_code=run_code,
        inspected_at=record.inspected_at,
        outcome=record.outcome,
        inspected_units=record.inspected_units,
        defective_units=record.defective_units,
        average_hardness_hv=record.average_hardness_hv,
        max_dimension_error_mm=record.max_dimension_error_mm,
        source_record_id=record.source_record_id,
    )


def list_inspections(
    session: Session,
    page: int,
    page_size: int,
    search: str | None,
    batch_id: int | None,
    batch_code: str | None,
    outcome: str | None,
) -> Page[InspectionResponse]:
    statement = inspection_statement()
    if search:
        statement = statement.where(
            or_(
                QualityInspection.inspection_code.icontains(search, autoescape=True),
                ProductionBatch.batch_code.icontains(search, autoescape=True),
            )
        )
    if batch_id is not None:
        statement = statement.where(QualityInspection.batch_id == batch_id)
    if batch_code is not None:
        statement = statement.where(ProductionBatch.batch_code == batch_code)
    if outcome is not None:
        statement = statement.where(QualityInspection.outcome == outcome)
    return paginate(
        session,
        statement,
        (QualityInspection.inspected_at, QualityInspection.id),
        page,
        page_size,
        inspection_response,
    )


def batch_detail(session: Session, identifier: str) -> BatchDetail | None:
    row = session.execute(batch_statement().where(ProductionBatch.batch_code == identifier)).first()
    if row is None and identifier.isascii() and identifier.isdecimal() and len(identifier) <= 18:
        row = session.execute(
            batch_statement().where(ProductionBatch.id == int(identifier))
        ).first()
    if row is None:
        return None
    batch = row[0]
    material = session.get(MaterialLot, batch.material_lot_id) if batch.material_lot_id else None
    material_response = (
        MaterialResponse.model_validate(material, from_attributes=True) if material else None
    )
    run_rows = session.execute(
        select(ProductionRun, Machine.machine_code)
        .join(Machine, ProductionRun.machine_id == Machine.id)
        .where(
            or_(
                ProductionRun.batch_id == batch.id,
                and_(
                    ProductionRun.batch_id.is_(None),
                    select(RunBatchLink.id)
                    .where(
                        RunBatchLink.batch_id == batch.id,
                        RunBatchLink.run_id == ProductionRun.id,
                    )
                    .exists(),
                ),
            )
        )
        .order_by(ProductionRun.started_at, ProductionRun.id)
    ).all()
    run_ids = [run.id for run, _ in run_rows]
    readings = defaultdict(list)
    if run_ids:
        for measurement in session.scalars(
            select(ProcessReading)
            .where(ProcessReading.run_id.in_(run_ids))
            .order_by(ProcessReading.observed_at, ProcessReading.id)
        ):
            readings[measurement.run_id].append(
                SensorResponse.model_validate(measurement, from_attributes=True)
            )
    events = [
        ProcessEventResponse(
            id=run.id,
            run_code=run.run_code,
            stage_id=run.stage_id,
            operation=run.operation,
            machine_code=machine_code,
            started_at=run.started_at,
            ended_at=run.ended_at,
            source_record_id=run.source_record_id,
            measurements=readings[run.id],
        )
        for run, machine_code in run_rows
    ]
    inspections = [
        inspection_response(inspection)
        for inspection in session.execute(
            inspection_statement()
            .where(QualityInspection.batch_id == batch.id)
            .order_by(QualityInspection.inspected_at, QualityInspection.id)
        )
    ]
    return BatchDetail(
        **batch_response(row).model_dump(),
        source_record_id=batch.source_record_id,
        material_lot=material_response,
        process_events=events,
        inspections=inspections,
    )


def list_stages(
    session: Session, page: int, page_size: int, search: str | None
) -> Page[StageResponse]:
    machines = select(func.count(Machine.id)).where(Machine.stage_id == ManufacturingStage.id)
    events = select(func.count(ProductionRun.id)).where(
        ProductionRun.stage_id == ManufacturingStage.id
    )
    statement = select(ManufacturingStage, machines.scalar_subquery(), events.scalar_subquery())
    if search:
        statement = statement.where(
            or_(
                ManufacturingStage.name.icontains(search, autoescape=True),
                ManufacturingStage.operation.icontains(search, autoescape=True),
            )
        )

    def convert(row):
        stage, machine_count, event_count = row
        return StageResponse(
            id=stage.id,
            name=stage.name,
            operation=stage.operation,
            machine_count=machine_count,
            process_event_count=event_count,
        )

    return paginate(session, statement, (ManufacturingStage.id,), page, page_size, convert)


def list_machines(
    session: Session, page: int, page_size: int, search: str | None, stage_id: int | None
) -> Page[MachineResponse]:
    maintenance_count = select(func.count(MaintenanceEvent.id)).where(
        MaintenanceEvent.machine_id == Machine.id,
    )
    last_maintenance = select(func.max(MaintenanceEvent.completed_at)).where(
        MaintenanceEvent.machine_id == Machine.id,
    )
    statement = select(
        Machine,
        ManufacturingStage.name,
        maintenance_count.scalar_subquery(),
        last_maintenance.scalar_subquery(),
    ).outerjoin(
        ManufacturingStage,
        Machine.stage_id == ManufacturingStage.id,
    )
    if search:
        statement = statement.where(
            or_(
                Machine.machine_code.icontains(search, autoescape=True),
                Machine.name.icontains(search, autoescape=True),
            )
        )
    if stage_id is not None:
        statement = statement.where(Machine.stage_id == stage_id)

    def convert(row):
        machine, stage_name, count, last = row
        return MachineResponse(
            id=machine.id,
            machine_code=machine.machine_code,
            name=machine.name,
            stage_id=machine.stage_id,
            stage_name=stage_name,
            installed_at=machine.installed_at,
            maintenance_count=count,
            last_maintenance_at=last,
        )

    return paginate(session, statement, (Machine.stage_id, Machine.id), page, page_size, convert)
