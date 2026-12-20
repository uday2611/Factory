import pytest
from app.config import Settings
from app.database import Database
from app.models import Machine, ProductionBatch, SourceRecord
from pydantic import ValidationError
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError


@pytest.fixture
def database(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    db.initialize()
    try:
        yield db
    finally:
        db.close()


def test_schema_initializes_idempotently(database):
    database.initialize()
    expected_tables = {
        "source_records",
        "machines",
        "manufacturing_stages",
        "operators",
        "material_lots",
        "production_batches",
        "production_runs",
        "run_batch_links",
        "run_material_inputs",
        "process_readings",
        "maintenance_events",
        "quality_inspections",
        "defects",
        "investigations",
        "investigation_reviews",
        "root_cause_candidates",
        "candidate_evidence",
    }
    assert set(inspect(database.engine).get_table_names()) == expected_tables
    with database.engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1


def test_foreign_keys_enforce_provenance(database):
    with database.session_factory() as session:
        session.add(Machine(machine_code="SYN-M01", name="Synthetic machine", source_record_id=99))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_source_record_identity_is_unique(database):
    fields = {
        "source_system": "synthetic-mes",
        "record_type": "machine",
        "external_id": "SYN-M01",
        "payload": {"machine_code": "SYN-M01"},
    }
    with database.session_factory() as session:
        session.add_all([SourceRecord(**fields), SourceRecord(**fields)])
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_batch_quantity_must_be_positive(database):
    with database.session_factory() as session:
        source = SourceRecord(
            source_system="synthetic-mes", record_type="batch", external_id="SYN-B01", payload={}
        )
        session.add(source)
        session.flush()
        session.add(
            ProductionBatch(
                batch_code="SYN-B01",
                product_code="SYN-P01",
                quantity=0,
                unit="pcs",
                source_record_id=source.id,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


@pytest.mark.parametrize("url", ["postgresql://localhost/demo", "invalid"])
def test_only_sqlite_database_urls_are_supported(url):
    with pytest.raises(ValidationError):
        Settings(database_url=url)
