"""Additive SQLite migration from the Phase 0 schema to the unified database."""

from sqlalchemy import inspect
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine

from app.database import Base
from app.models import ManufacturingStage
from app.synthetic.generator import STAGES

SCHEMA_VERSION = 4

# Existing Phase 0 installations have these tables but lack the imported fields.
# New columns permit legacy records to remain intact. The ingestion contract
# validates required fields for every newly imported record.
PHASE_2_COLUMNS = {
    "source_records": {"canonical_hash": "VARCHAR(64)"},
    "machines": {
        "stage_id": "INTEGER REFERENCES manufacturing_stages(id)",
        "installed_at": "DATETIME",
    },
    "material_lots": {
        "received_at": "DATETIME",
        "received_mass_kg": "FLOAT",
        "sulfur_pct": "FLOAT",
        "carbon_pct": "FLOAT",
        "hardness_hb": "FLOAT",
    },
    "production_batches": {
        "material_lot_id": "INTEGER REFERENCES material_lots(id)",
        "material_consumed_kg": "FLOAT",
        "released_at": "DATETIME",
        "completed_at": "DATETIME",
    },
    "production_runs": {
        "batch_id": "INTEGER REFERENCES production_batches(id)",
        "stage_id": "INTEGER REFERENCES manufacturing_stages(id)",
    },
    "quality_inspections": {
        "run_id": "INTEGER REFERENCES production_runs(id)",
        "inspected_units": "INTEGER",
        "defective_units": "INTEGER",
        "average_hardness_hv": "FLOAT",
        "max_dimension_error_mm": "FLOAT",
    },
}

PHASE_5_COLUMNS = {
    "investigations": {
        "fingerprint": "VARCHAR(64)",
        "cutoff_at": "DATETIME",
        "model_version": "VARCHAR(64)",
        "audit_payload": "JSON",
        "graph_payload": "JSON",
    },
    "root_cause_candidates": {
        "candidate_key": "VARCHAR(100)",
        "stage_id": "INTEGER REFERENCES manufacturing_stages(id)",
        "details": "JSON",
    },
    "candidate_evidence": {"stance": "VARCHAR(20)"},
}

STAGE_NAMES = (
    "Raw material reception",
    "Furnace and heat treatment",
    "Controlled cooling",
    "CNC machining",
    "Assembly",
    "Final quality inspection",
)


def initialize_schema(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        version = connection.exec_driver_sql("PRAGMA user_version").scalar_one()
        if version > SCHEMA_VERSION:
            raise RuntimeError("Database schema is newer than this application")
        Base.metadata.create_all(connection)
        if version < SCHEMA_VERSION:
            inspector = inspect(connection)
            for table, additions in {**PHASE_2_COLUMNS, **PHASE_5_COLUMNS}.items():
                existing = {column["name"] for column in inspector.get_columns(table)}
                for name, definition in additions.items():
                    if name not in existing:
                        # All identifiers and SQL types are static migration definitions.
                        connection.exec_driver_sql(
                            f'ALTER TABLE "{table}" ADD COLUMN "{name}" {definition}'
                        )
            for table in Base.metadata.tables.values():
                for index in table.indexes:
                    index.create(connection, checkfirst=True)
            connection.exec_driver_sql(f"PRAGMA user_version={SCHEMA_VERSION}")

        stages = [
            {"id": number, "operation": stage.name, "name": stage_name}
            for number, (stage, stage_name) in enumerate(zip(STAGES, STAGE_NAMES, strict=True), 1)
        ]
        connection.execute(insert(ManufacturingStage).on_conflict_do_nothing(), stages)
