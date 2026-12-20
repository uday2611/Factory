import csv
import io
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from app.config import Settings
from app.database import Database
from app.ingestion.parsing import ImportFile
from app.ingestion.service import import_files
from app.main import create_app
from app.models import MaterialLot, SourceRecord
from app.synthetic.config import GeneratorConfig
from app.synthetic.export import export_dataset
from app.synthetic.generator import generate_dataset
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text


def lot(code="SYN-LOT-01", **changes):
    return {
        "lot_code": code,
        "material_code": "SYN-STEEL",
        "received_at": "2025-01-01T08:00:00+02:00",
        "received_mass_kg": 100.0,
        **changes,
    }


def machine(code="SYN-MAC-01", **changes):
    return {
        "machine_code": code,
        "name": "Synthetic furnace",
        "stage_number": 2,
        "installed_at": "2024-12-01T00:00:00Z",
        **changes,
    }


def batch(code="SYN-BAT-01", lot_code="SYN-LOT-01", **changes):
    return {
        "batch_code": code,
        "lot_code": lot_code,
        "product_code": "SYN-PART",
        "quantity": 10,
        "unit": "pcs",
        "material_consumed_kg": 8.0,
        "released_at": "2025-01-01T07:00:00Z",
        **changes,
    }


def json_file(table, rows):
    return ("files", (f"{table}.json", json.dumps(rows).encode(), "application/json"))


def upload(client, *files):
    return client.post("/api/data/import", files=list(files))


@pytest.fixture
def client():
    with TestClient(create_app(Settings(database_url="sqlite:///:memory:"))) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def phase1_directory():
    return Path(__file__).resolve().parents[2] / "data" / "demo" / "observations"


def test_empty_database_and_stage_master_are_real_records(client):
    status = client.get("/api/data/status").json()
    assert not status["has_data"]
    assert status["counts"]["manufacturing_stages"] == 6
    assert status["counts"]["source_records"] == status["counts"]["production_batches"] == 0
    assert client.get("/api/batches").json()["items"] == []
    stages = client.get("/api/factory/stages").json()
    assert stages["total"] == 6
    assert all(row["machine_count"] == 0 for row in stages["items"])


def test_factory_overview_has_empty_states_without_fake_telemetry(client):
    response = client.get("/api/factory/overview")
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["data"]["has_data"] is False
    assert snapshot["defect_rate"] is None
    assert snapshot["observed_at"] is None
    assert snapshot["quality_trend"] == snapshot["recent_incidents"] == []
    assert snapshot["active_investigations"] == snapshot["anomalous_machines"] == 0
    assert len(snapshot["stages"]) == 6
    assert all(
        stage["status"] == "unknown" and not stage["telemetry"] for stage in snapshot["stages"]
    )


def test_observation_templates_follow_ingestion_contract(client):
    templates = client.get("/api/data/templates").json()
    assert len(templates) == 10
    material = next(table for table in templates if table["table"] == "material_lots")
    csv_response = client.get("/api/data/templates/material_lots?format=csv")
    assert csv_response.status_code == 200
    assert csv_response.headers["content-disposition"] == 'attachment; filename="material_lots.csv"'
    assert next(csv.reader(io.StringIO(csv_response.text))) == material["fields"]
    sample = client.get("/api/data/templates/material_lots?format=json")
    assert sample.status_code == 200
    assert upload(client, json_file("material_lots", sample.json())).status_code == 200
    assert client.get("/api/data/templates/not_a_table").status_code == 404


def test_valid_json_then_equivalent_csv_is_duplicate_and_missing_optional_values_are_null(client):
    response = upload(client, json_file("material_lots", [lot()]))
    assert response.status_code == 200
    assert response.json()["inserted"] == 1
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=[
            "lot_code",
            "material_code",
            "received_at",
            "received_mass_kg",
            "sulfur_pct",
        ],
    )
    writer.writeheader()
    writer.writerow({**lot(received_at="2025-01-01T06:00:00Z"), "sulfur_pct": ""})
    response = upload(client, ("files", ("material_lots.csv", buffer.getvalue(), "text/csv")))
    assert response.status_code == 200
    assert response.json()["duplicates"] == 1
    assert response.json()["inserted"] == 0
    database = client.app.state.database
    with database.session_factory() as session:
        stored = session.scalar(select(MaterialLot))
        source = session.scalar(select(SourceRecord))
        assert stored.received_at.isoformat() == "2025-01-01T06:00:00"
        assert stored.sulfur_pct is None and stored.hardness_hb is None
        assert source.payload["received_at"] == "2025-01-01T08:00:00+02:00"
        assert source.canonical_hash


def test_valid_csv_bundle_imported_in_dependency_order(tmp_path, client):
    dataset = generate_dataset(GeneratorConfig(batch_count=12, maintenance_every_runs=2))
    directory = tmp_path / "small-demo"
    export_dataset(dataset, directory)
    files = [
        ("files", (path.name, path.read_bytes(), "text/csv"))
        for path in sorted((directory / "observations").glob("*.csv"), reverse=True)
    ]
    result = upload(client, *files)
    assert result.status_code == 200
    assert result.json()["inserted"] == sum(len(rows) for rows in dataset.observations.values())
    status = client.get("/api/data/status").json()
    assert status["counts"]["production_batches"] == 12
    assert status["counts"]["process_events"] == 72
    assert status["counts"]["sensor_measurements"] == 12 * 44
    database = client.app.state.database
    with database.engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
    # JSON copies of the same dataset use different encodings, but not new identities.
    files = [
        ("files", (path.name, path.read_bytes(), "application/json"))
        for path in sorted((directory / "observations").glob("*.json"))
    ]
    repeat = upload(client, *files)
    assert repeat.status_code == 200
    assert repeat.json()["duplicates"] == result.json()["inserted"]
    assert repeat.json()["inserted"] == 0
    assert client.get("/api/data/status").json() == status


@pytest.mark.parametrize(
    "invalid",
    [
        lot("INVALID", received_mass_kg="not a number"),
        lot("INVALID", received_mass_kg=True),
        lot("INVALID", received_at="2025-01-01"),
        lot("INVALID", received_mass_kg=None),
        lot("INVALID", lot_code_replace="unexpected"),
        lot("", received_mass_kg=100),
        {key: value for key, value in lot("INVALID").items() if key != "received_at"},
    ],
)
def test_invalid_json_row_rejects_entire_file(client, invalid):
    response = upload(client, json_file("material_lots", [lot(), invalid]))
    assert response.status_code == 422
    result = response.json()
    assert result["status"] == "rejected" and result["inserted"] == 0
    assert result["invalid"] == 1 and result["errors"][0]["row"] == 2
    assert client.get("/api/data/status").json()["counts"]["source_records"] == 0


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("material_lots.csv", "lot_code,received_mass_kg\nSYN,10\n"),
        ("material_lots.csv", "lot_code,lot_code,material_code,received_at,received_mass_kg\n"),
        ("material_lots.json", '{"lot_code":"SYN"}'),
        ("material_lots.json", '[{"lot_code":"one","lot_code":"two"}]'),
        ("material_lots.json", '[{"received_mass_kg":NaN}]'),
        ("material_lots.json", "["),
        ("batch_truth.json", '[{"scenario":"A"}]'),
    ],
)
def test_invalid_file_formats_and_ground_truth_are_rejected(client, filename, content):
    result = upload(client, ("files", (filename, content, "application/octet-stream")))
    assert result.status_code == 422
    assert result.json()["errors"]
    assert client.get("/api/data/status").json()["counts"]["source_records"] == 0


def test_duplicate_within_file_and_conflicting_duplicates(client):
    result = upload(client, json_file("material_lots", [lot(), lot()]))
    assert result.status_code == 200
    assert (result.json()["inserted"], result.json()["duplicates"]) == (1, 1)
    conflict = upload(
        client,
        json_file(
            "material_lots",
            [
                lot("SYN-LOT-02"),
                lot(received_mass_kg=200),
            ],
        ),
    )
    assert conflict.status_code == 409
    assert conflict.json()["errors"][0]["code"] == "duplicate_conflict"
    assert conflict.json()["inserted"] == 0
    conflict_new = upload(
        client,
        json_file(
            "material_lots",
            [
                lot("SYN-LOT-03"),
                lot("SYN-LOT-03", received_mass_kg=300),
            ],
        ),
    )
    assert conflict_new.status_code == 409
    assert client.get("/api/data/status").json()["counts"]["material_lots"] == 1


def test_missing_reference_rolls_back_a_multi_table_import(client):
    result = upload(
        client,
        json_file("production_batches", [batch(lot_code="MISSING")]),
        json_file("material_lots", [lot()]),
        json_file("machines", [machine()]),
    )
    assert result.status_code == 422
    assert result.json()["inserted"] == 0
    issue = result.json()["errors"][0]
    assert (issue["table"], issue["field"], issue["code"]) == (
        "production_batches",
        "lot_code",
        "missing_reference",
    )
    counts = client.get("/api/data/status").json()["counts"]
    assert counts["material_lots"] == counts["machines"] == counts["source_records"] == 0


def test_incompatible_stage_and_out_of_order_event_are_rejected(client):
    assert (
        upload(
            client,
            json_file("material_lots", [lot()]),
            json_file("machines", [machine()]),
            json_file("production_batches", [batch()]),
        ).status_code
        == 200
    )
    run = {
        "run_code": "SYN-RUN-01",
        "batch_code": "SYN-BAT-01",
        "machine_code": "SYN-MAC-01",
        "stage_number": 3,
        "operation": "controlled_cooling",
        "started_at": "2025-01-01T07:10:00Z",
        "ended_at": "2025-01-01T08:10:00Z",
    }
    result = upload(client, json_file("production_runs", [run]))
    assert result.status_code == 422
    assert result.json()["errors"][0]["field"] == "machine_code"
    run.update(
        stage_number=2, operation="furnace_heat_treatment", started_at="2025-01-01T06:55:00Z"
    )
    result = upload(client, json_file("production_runs", [run]))
    assert result.status_code == 422
    assert result.json()["errors"][0]["field"] == "started_at"
    assert client.get("/api/data/status").json()["counts"]["process_events"] == 0


def test_material_allocation_validation_includes_previously_imported_batches(client):
    assert (
        upload(
            client,
            json_file("material_lots", [lot(received_mass_kg=10)]),
            json_file("production_batches", [batch()]),
        ).status_code
        == 200
    )
    result = upload(client, json_file("production_batches", [batch("SYN-BAT-02")]))
    assert result.status_code == 422
    assert result.json()["errors"][0]["field"] == "material_consumed_kg"
    assert client.get("/api/data/status").json()["counts"]["production_batches"] == 1


def test_sensor_missing_values_and_foreign_key_validation(client):
    run = {
        "run_code": "SYN-RUN-01",
        "batch_code": "SYN-BAT-01",
        "machine_code": "SYN-MAC-01",
        "stage_number": 2,
        "operation": "furnace_heat_treatment",
        "started_at": "2025-01-01T07:10:00Z",
        "ended_at": "2025-01-01T08:10:00Z",
    }
    assert (
        upload(
            client,
            json_file("material_lots", [lot()]),
            json_file("machines", [machine()]),
            json_file("production_batches", [batch()]),
            json_file("production_runs", [run]),
        ).status_code
        == 200
    )
    reading = {
        "reading_id": "SYN-READ-01",
        "run_code": run["run_code"],
        "observed_at": "2025-01-01T07:30:00Z",
        "temperature_c": 850,
    }
    assert upload(client, json_file("furnace_temperature_logs", [reading])).status_code == 200
    for changes in (
        {"reading_id": "MISSING-READ", "run_code": "MISSING"},
        {"reading_id": "INVALID-TIME", "observed_at": "2025-01-01T08:11:00Z"},
        {"reading_id": "EMPTY-READ", "temperature_c": None, "setpoint_c": 850},
    ):
        result = upload(client, json_file("furnace_temperature_logs", [{**reading, **changes}]))
        assert result.status_code == 422
    assert client.get("/api/data/status").json()["counts"]["sensor_measurements"] == 1


def test_inspection_validation_rejects_bad_counts(client):
    invalid = {
        "inspection_code": "SYN-QIN-01",
        "run_code": "SYN-RUN",
        "batch_code": "SYN-BAT",
        "inspected_at": "2025-01-01T07:00:00Z",
        "inspected_units": 10,
        "defective_units": 11,
        "outcome": "pass",
    }
    result = upload(client, json_file("inspection_results", [invalid]))
    assert result.status_code == 422
    assert result.json()["errors"][0]["code"] == "invalid_value"


def test_file_request_and_record_limits():
    settings = Settings(
        database_url="sqlite:///:memory:",
        import_max_file_bytes=200,
        import_max_request_bytes=600,
        import_max_rows=1,
    )
    with TestClient(create_app(settings)) as client:
        oversized = upload(
            client, ("files", ("material_lots.json", b"x" * 201, "application/json"))
        )
        assert oversized.status_code == 413
        assert oversized.json()["errors"][0]["code"] == "file_too_large"
        too_large = upload(
            client, ("files", ("material_lots.json", b"x" * 1000, "application/json"))
        )
        assert too_large.status_code == 413
        streamed = client.post(
            "/api/data/import",
            content=iter([b"x" * 400, b"x" * 400]),
            headers={"Content-Type": "multipart/form-data"},
        )
        assert streamed.status_code == 413
        csv_content = (
            "lot_code,material_code,received_at,received_mass_kg\n"
            "L1,STEEL,2025-01-01T00:00:00Z,10\nL2,STEEL,2025-01-01T00:00:00Z,10\n"
        )
        rows = upload(client, ("files", ("material_lots.csv", csv_content, "text/csv")))
        assert rows.status_code == 413
        assert rows.json()["errors"][0]["code"] == "too_many_rows"
        assert client.get("/api/data/status").json()["counts"]["source_records"] == 0


def test_concurrent_imports_are_serialized(tmp_path):
    url = f"sqlite:///{(tmp_path / 'concurrent.db').as_posix()}"
    first, second = Database(url), Database(url)
    first.initialize()
    files = [ImportFile("material_lots.json", json.dumps([lot()]).encode())]
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda database: import_files(database, Settings(database_url=url), files),
                    (first, second),
                )
            )
        assert sorted((response.inserted, response.duplicates) for response, status in results) == [
            (0, 1),
            (1, 0),
        ]
        assert all(status == 200 for _, status in results)
        with first.session_factory() as session:
            assert session.scalar(select(func.count()).select_from(SourceRecord)) == 1
            assert session.scalar(select(func.count()).select_from(MaterialLot)) == 1
    finally:
        first.close()
        second.close()


def test_phase0_database_migration_preserves_existing_rows(tmp_path):
    path = tmp_path / "phase0.db"
    with sqlite3.connect(path) as connection:
        connection.executescript("""
            CREATE TABLE source_records (
              id INTEGER PRIMARY KEY, source_system VARCHAR(100) NOT NULL,
              record_type VARCHAR(100) NOT NULL, external_id VARCHAR(150) NOT NULL,
              payload JSON NOT NULL, imported_at DATETIME NOT NULL,
              UNIQUE(source_system,record_type,external_id)
            );
            CREATE TABLE machines (
              id INTEGER PRIMARY KEY, machine_code VARCHAR(100) NOT NULL UNIQUE,
              name VARCHAR(150) NOT NULL, source_record_id INTEGER NOT NULL
              REFERENCES source_records(id)
            );
            INSERT INTO source_records VALUES
              (1,'synthetic-cmms','machine','LEGACY-1','{}','2025-01-01 00:00:00');
            INSERT INTO machines VALUES (1,'LEGACY-1','Legacy synthetic machine',1);
        """)
    database = Database(f"sqlite:///{path.as_posix()}")
    try:
        database.initialize()
        database.initialize()
        with database.engine.connect() as connection:
            assert connection.execute(text("PRAGMA user_version")).scalar_one() == 4
            assert connection.execute(
                text("SELECT machine_code, stage_id FROM machines")
            ).one() == ("LEGACY-1", None)
            assert (
                connection.execute(text("SELECT count(*) FROM manufacturing_stages")).scalar_one()
                == 6
            )
            assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
    finally:
        database.close()


def test_phase1_demo_load_and_every_api_on_persistent_database(tmp_path, phase1_directory):
    url = f"sqlite:///{(tmp_path / 'demo.db').as_posix()}"
    settings = Settings(database_url=url, demo_data_dir=phase1_directory)
    with TestClient(create_app(settings)) as client:
        first = client.post("/api/demo/load")
        assert first.status_code == 200
        assert first.json()["inserted"] == 58_706
        second = client.post("/api/demo/load")
        assert second.status_code == 200
        assert (second.json()["inserted"], second.json()["duplicates"]) == (0, 58_706)
        status = client.get("/api/data/status").json()
        assert status["counts"] == {
            "material_lots": 601,
            "machines": 17,
            "manufacturing_stages": 6,
            "production_batches": 2400,
            "process_events": 14400,
            "sensor_measurements": 105600,
            "maintenance_events": 488,
            "inspection_results": 2400,
            "defects": 565,
            "investigations": 0,
            "source_records": 58706,
        }
        assert status["failed_inspections"] == 565
        assert status["defective_units"] == 1380
        assert status["inspected_units"] == 277393
        snapshot = client.get("/api/factory/overview").json()
        assert snapshot["data"] == status
        assert snapshot["defect_rate"] == 1380 / 277393
        assert snapshot["active_investigations"] == 0
        assert snapshot["anomalous_machines"] == 3
        assert snapshot["monitored_machines"] == 15
        assert len(snapshot["quality_trend"]) == 14
        assert len(snapshot["stages"]) == 6
        assert sum(stage["machine_count"] for stage in snapshot["stages"]) == 17
        assert all(stage["telemetry"] and stage["recent_runs"] for stage in snapshot["stages"])
        assert all(
            flag["source_record_id"] > 0
            for stage in snapshot["stages"]
            for flag in stage["recent_anomalies"]
        )
        assert (
            snapshot["recent_incidents"] == client.get("/api/incidents?page_size=6").json()["items"]
        )
        assert client.get("/api/health").status_code == 200
        first_page = client.get("/api/batches?page=1&page_size=3").json()
        second_page = client.get("/api/batches?page=2&page_size=3").json()
        assert first_page["total"] == 2400 and first_page["total_pages"] == 800
        assert {row["id"] for row in first_page["items"]}.isdisjoint(
            row["id"] for row in second_page["items"]
        )
        batch_record = first_page["items"][0]
        detail = client.get(f"/api/batches/{batch_record['batch_code']}").json()
        assert client.get(f"/api/batches/{batch_record['id']}").json() == detail
        assert len(detail["process_events"]) == 6
        assert sum(len(event["measurements"]) for event in detail["process_events"]) == 44
        assert detail["material_lot"]["lot_code"] == batch_record["lot_code"]
        assert len(detail["inspections"]) == 1
        assert "scenario" not in json.dumps(detail)
        assert client.get("/api/batches?outcome=fail").json()["total"] == 565
        assert (
            client.get(f"/api/batches?search={batch_record['batch_code'].lower()}").json()["total"]
            == 1
        )
        assert client.get("/api/batches?search=%25").json()["total"] == 0
        assert client.get("/api/batches?outcome=uninspected").json()["total"] == 0
        assert client.get("/api/batches?page_size=201").status_code == 422
        assert client.get("/api/batches/unknown").status_code == 404
        machines = client.get("/api/machines?stage_id=2&search=furnace").json()
        assert machines["total"] == 3
        assert all(row["maintenance_count"] > 0 for row in machines["items"])
        stages = client.get("/api/factory/stages?search=CNC").json()
        assert stages["total"] == 1
        assert stages["items"][0]["process_event_count"] == 2400
        assert client.get("/api/inspections?outcome=fail").json()["total"] == 565
        assert client.get(f"/api/inspections?batch_id={batch_record['id']}").json()["total"] == 1
        openapi = client.get("/openapi.json").json()
        assert set(openapi["paths"]) >= {
            "/api/health",
            "/api/demo/load",
            "/api/data/import",
            "/api/data/status",
            "/api/batches",
            "/api/batches/{batch_id}",
            "/api/factory/stages",
            "/api/machines",
            "/api/inspections",
        }
        with client.app.state.database.engine.connect() as connection:
            assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
            assert (
                connection.execute(
                    text("SELECT count(*) FROM source_records WHERE record_type = 'batch_truth'")
                ).scalar_one()
                == 0
            )
    # Closing and reopening the application leaves the committed dataset available.
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/data/status").json() == status
