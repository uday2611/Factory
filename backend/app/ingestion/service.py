"""Transactional normalization of validated source records into SQLite."""

import logging
from collections import defaultdict
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import func, insert, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Database
from app.ingestion.contracts import MEASUREMENT_FIELDS
from app.ingestion.parsing import ImportFile, ImportLog, ParsedRecord, parse_files
from app.models import (
    Defect,
    Machine,
    MaintenanceEvent,
    ManufacturingStage,
    MaterialLot,
    ProcessReading,
    ProductionBatch,
    ProductionRun,
    QualityInspection,
    SourceRecord,
    utc_now,
)
from app.schemas import ImportResponse

logger = logging.getLogger(__name__)


class InvalidReference(ValueError):
    def __init__(self, field: str, message: str, code: str = "invalid_reference") -> None:
        super().__init__(message)
        self.field = field
        self.code = code


def lookup(records: dict, key: object, field: str):
    if key not in records:
        raise InvalidReference(field, "Referenced record does not exist", "missing_reference")
    return records[key]


def require(condition: bool, field: str, message: str) -> None:
    if not condition:
        raise InvalidReference(field, message)


def by_code(session: Session, model, field: str) -> dict:
    return {getattr(row, field): row for row in session.scalars(select(model))}


def existing_sources(session: Session) -> dict:
    statement = select(
        SourceRecord.source_system,
        SourceRecord.record_type,
        SourceRecord.external_id,
        SourceRecord.canonical_hash,
    )
    return {
        (row.source_system, row.record_type, row.external_id): row.canonical_hash
        for row in session.execute(statement)
    }


class ImportWriter:
    def __init__(self, session: Session, log: ImportLog, records: dict[str, list[ParsedRecord]]):
        self.session = session
        self.log = log
        self.records = records
        self.source_ids: dict[tuple[str, str, str], int] = {}

    def insert_sources(self) -> None:
        existing = existing_sources(self.session)
        pending = []
        imported_at = utc_now()
        for table, records in self.records.items():
            new = []
            for record in records:
                key = record.source_key
                if key in existing:
                    if existing[key] == record.canonical_hash:
                        self.log.counts(table).duplicates += 1
                    else:
                        self.log.record_issue(
                            record,
                            "duplicate_conflict",
                            "Identifier already exists with different or legacy source data",
                            status=409,
                        )
                    continue
                new.append(record)
                pending.append(
                    {
                        "source_system": record.source_system,
                        "record_type": table,
                        "external_id": record.external_id,
                        "payload": record.raw,
                        "canonical_hash": record.canonical_hash,
                        "imported_at": imported_at,
                    }
                )
            self.records[table] = new
        if self.log.status_code != 200 or not pending:
            return
        statement = insert(SourceRecord).returning(
            SourceRecord.source_system,
            SourceRecord.record_type,
            SourceRecord.external_id,
            SourceRecord.id,
        )
        for row in self.session.execute(statement, pending):
            self.source_ids[(row.source_system, row.record_type, row.external_id)] = row.id

    def write_table(self, table: str, model, make_rows, existing_codes: dict | None = None) -> None:
        pending = []
        for record in self.records[table]:
            if existing_codes is not None and record.external_id in existing_codes:
                self.log.record_issue(
                    record,
                    "duplicate_conflict",
                    "Identifier already exists in the manufacturing database",
                    status=409,
                )
                continue
            data = record.model.model_dump()
            try:
                values = make_rows(data, self.source_ids[record.source_key])
                pending.extend(values)
            except InvalidReference as exc:
                self.log.record_issue(record, exc.code, str(exc), exc.field)
        if self.log.status_code != 200:
            return
        if pending:
            self.session.execute(insert(model), pending)
        self.log.counts(table).inserted = len(self.records[table])

    def write_all(self) -> None:
        self.insert_sources()
        if self.log.status_code != 200 or not self.source_ids:
            return
        session = self.session
        self.write_table(
            "material_lots",
            MaterialLot,
            lambda data, source: [{**data, "source_record_id": source}],
            by_code(session, MaterialLot, "lot_code"),
        )
        if self.log.status_code != 200:
            return
        lots = by_code(session, MaterialLot, "lot_code")
        stages = {row.id: row for row in session.scalars(select(ManufacturingStage))}

        def machine_rows(data, source):
            stage = lookup(stages, data.pop("stage_number"), "stage_number")
            return [{**data, "stage_id": stage.id, "source_record_id": source}]

        self.write_table(
            "machines", Machine, machine_rows, by_code(session, Machine, "machine_code")
        )
        if self.log.status_code != 200:
            return
        machines = by_code(session, Machine, "machine_code")
        consumed = defaultdict(float)
        for lot_id, mass in session.execute(
            select(ProductionBatch.material_lot_id, func.sum(ProductionBatch.material_consumed_kg))
            .where(ProductionBatch.material_lot_id.is_not(None))
            .group_by(ProductionBatch.material_lot_id)
        ):
            consumed[lot_id] = mass or 0

        def batch_rows(data, source):
            lot = lookup(lots, data.pop("lot_code"), "lot_code")
            require(
                lot.received_at is None or lot.received_at <= data["released_at"],
                "released_at",
                "Batch release precedes material receipt",
            )
            mass = consumed[lot.id] + data["material_consumed_kg"]
            require(
                lot.received_mass_kg is None or mass <= lot.received_mass_kg + 1e-6,
                "material_consumed_kg",
                "Total batch allocation exceeds received lot mass",
            )
            consumed[lot.id] = mass
            return [{**data, "material_lot_id": lot.id, "source_record_id": source}]

        self.write_table(
            "production_batches",
            ProductionBatch,
            batch_rows,
            by_code(session, ProductionBatch, "batch_code"),
        )
        if self.log.status_code != 200:
            return
        batches = by_code(session, ProductionBatch, "batch_code")

        def run_rows(data, source):
            batch = lookup(batches, data.pop("batch_code"), "batch_code")
            machine = lookup(machines, data.pop("machine_code"), "machine_code")
            stage = lookup(stages, data.pop("stage_number"), "stage_number")
            require(
                data["operation"] == stage.operation,
                "operation",
                "Operation does not match manufacturing stage",
            )
            require(
                machine.stage_id is None or machine.stage_id == stage.id,
                "machine_code",
                "Machine belongs to a different manufacturing stage",
            )
            require(
                batch.released_at is None or batch.released_at <= data["started_at"],
                "started_at",
                "Process event precedes batch release",
            )
            require(
                machine.installed_at is None or machine.installed_at <= data["started_at"],
                "started_at",
                "Process event precedes machine installation",
            )
            if batch.completed_at is not None:
                require(
                    data["ended_at"] is not None and data["ended_at"] <= batch.completed_at,
                    "ended_at",
                    "Process event extends beyond batch completion",
                )
            return [
                {
                    **data,
                    "batch_id": batch.id,
                    "machine_id": machine.id,
                    "stage_id": stage.id,
                    "source_record_id": source,
                }
            ]

        self.write_table(
            "production_runs", ProductionRun, run_rows, by_code(session, ProductionRun, "run_code")
        )
        if self.log.status_code != 200:
            return
        runs = by_code(session, ProductionRun, "run_code")

        for table, (stage_number, fields) in MEASUREMENT_FIELDS.items():

            def reading_rows(data, source, stage_number=stage_number, fields=fields):
                run = lookup(runs, data["run_code"], "run_code")
                observed = data["observed_at"]
                require(
                    run.stage_id == stage_number,
                    "run_code",
                    "Measurement belongs to a different manufacturing stage",
                )
                require(
                    run.started_at <= observed
                    and (run.ended_at is None or observed <= run.ended_at),
                    "observed_at",
                    "Measurement timestamp lies outside its process event",
                )
                return [
                    {
                        "run_id": run.id,
                        "parameter": parameter,
                        "unit": unit,
                        "value": data[parameter],
                        "observed_at": observed,
                        "source_record_id": source,
                    }
                    for parameter, unit in fields.items()
                    if data[parameter] is not None
                ]

            self.write_table(table, ProcessReading, reading_rows)
            if self.log.status_code != 200:
                return

        def maintenance_rows(data, source):
            machine = lookup(machines, data.pop("machine_code"), "machine_code")
            require(
                machine.installed_at is None or machine.installed_at <= data["started_at"],
                "started_at",
                "Maintenance precedes machine installation",
            )
            code = data.pop("maintenance_id")
            return [
                {
                    **data,
                    "maintenance_code": code,
                    "machine_id": machine.id,
                    "source_record_id": source,
                }
            ]

        self.write_table(
            "maintenance_history",
            MaintenanceEvent,
            maintenance_rows,
            by_code(session, MaintenanceEvent, "maintenance_code"),
        )
        if self.log.status_code != 200:
            return

        def inspection_rows(data, source):
            run = lookup(runs, data.pop("run_code"), "run_code")
            batch = lookup(batches, data.pop("batch_code"), "batch_code")
            require(
                run.stage_id == 6 and run.batch_id == batch.id,
                "run_code",
                "Inspection must reference the final inspection event for the same batch",
            )
            require(
                run.started_at <= data["inspected_at"]
                and (run.ended_at is None or data["inspected_at"] <= run.ended_at)
                and (batch.completed_at is None or data["inspected_at"] <= batch.completed_at),
                "inspected_at",
                "Inspection timestamp lies outside its production event",
            )
            require(
                data["inspected_units"] <= batch.quantity,
                "inspected_units",
                "Inspected units exceed batch quantity",
            )
            return [{**data, "batch_id": batch.id, "run_id": run.id, "source_record_id": source}]

        self.write_table(
            "inspection_results",
            QualityInspection,
            inspection_rows,
            by_code(session, QualityInspection, "inspection_code"),
        )
        if self.log.status_code != 200:
            return
        new_codes = {record.external_id for record in self.records["inspection_results"]}
        if new_codes:
            inspections = by_code(session, QualityInspection, "inspection_code")
            defects = [
                {
                    "defect_code": f"DEF-{uuid5(NAMESPACE_URL, 'factorytrace/' + code).hex}",
                    "inspection_id": inspections[code].id,
                    "defect_type": "nonconforming_component",
                    "affected_units": inspections[code].defective_units,
                    "source_record_id": inspections[code].source_record_id,
                }
                for code in sorted(new_codes)
                if inspections[code].defective_units
            ]
            if defects:
                session.execute(insert(Defect), defects)


def import_files(
    database: Database,
    settings: Settings,
    files: list[ImportFile],
) -> tuple[ImportResponse, int]:
    """Return a committed import or an explicit rejection with no partial writes."""
    log = ImportLog()
    parsed = parse_files(files, settings, log)
    if log.status_code != 200:
        return log.response(), log.status_code
    with database.import_lock, database.session_factory() as session:
        try:
            # Reserve the SQLite writer lock before checking the existing identifiers.
            # Concurrent imports therefore cannot both decide a source identifier is new.
            session.execute(text("BEGIN IMMEDIATE"))
            ImportWriter(session, log, parsed).write_all()
            if log.status_code == 200:
                session.commit()
            else:
                session.rollback()
        except IntegrityError:
            session.rollback()
            logger.warning("An import violated a database integrity constraint")
            log.issue(
                "database",
                None,
                None,
                "constraint_violation",
                "Import conflicted with the database's integrity constraints",
                status=409,
            )
    return log.response(), log.status_code
