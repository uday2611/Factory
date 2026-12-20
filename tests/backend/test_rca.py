import json
from datetime import datetime
from pathlib import Path

import pytest
from app.config import Settings
from app.lineage.graph import build_graph, node_id
from app.lineage.tracing import upstream_trace
from app.main import create_app
from app.ml.artifacts import ModelRegistry, save_artifacts
from app.ml.evaluation import evaluate as ml_evaluate
from app.ml.features import StageFeatures, extract_features
from app.ml.training import TrainingConfig, fit_models, label_examples, split_examples
from app.models import (
    CandidateEvidence,
    Investigation,
    MaintenanceEvent,
    ProcessReading,
    ProductionBatch,
    RootCauseCandidate,
    SourceRecord,
)
from app.rca import evaluation as rca_evaluation
from app.rca.catalog import Catalog
from app.rca.ranking import WEIGHTS, analyze, association, generate_inputs
from app.rca.schemas import CohortMember
from app.rca.service import record_fingerprint
from app.rca.signals import MECHANISMS, assess_signal
from app.synthetic.config import GeneratorConfig
from app.synthetic.export import export_dataset
from app.synthetic.generator import generate_dataset
from fastapi.testclient import TestClient
from sqlalchemy import func, select


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    root = tmp_path_factory.mktemp("phase5")
    dataset = root / "dataset"
    export_dataset(
        generate_dataset(GeneratorConfig(batch_count=240, maintenance_every_runs=4)), dataset
    )
    settings = Settings(
        database_url=f"sqlite:///{(root / 'factory.db').as_posix()}",
        demo_data_dir=dataset / "observations",
        model_dir=root / "models",
    )
    truth_path = dataset / "ground_truth" / "batch_truth.json"
    config = TrainingConfig(seed=42, isolation_trees=20, random_forest_trees=30, latency_samples=2)
    with TestClient(create_app(settings)) as client:
        assert client.post("/api/demo/load").status_code == 200
        database = client.app.state.database
        with database.session_factory() as session:
            snapshots = extract_features(session)
            split = split_examples(label_examples(session, snapshots), config)
        models = fit_models(split, config)
        evaluation = ml_evaluate(models, split, truth_path)
        metadata = save_artifacts(settings.model_dir, models, split, evaluation, len(snapshots))
        artifact = ModelRegistry(settings.model_dir).active()
        first_failure = next(
            row
            for row in split.test
            if row.label
            and any(
                assess_signal(stage, MECHANISMS[stage_id]).persistent
                for stage_id, stage in row.snapshot.stages.items()
            )
        )
        yield client, settings, database, split, artifact, metadata, truth_path, first_failure


def stage(stage_id, values):
    return StageFeatures(stage_id, 1, datetime(2025, 1, 1), values, (1,))


def test_sustained_and_transient_anomalies_have_distinct_evidence():
    sustained = assess_signal(
        stage(2, {"furnace_abs_offset_median_c": 36, "furnace_abs_offset_max_c": 48}), MECHANISMS[2]
    )
    transient = assess_signal(
        stage(2, {"furnace_abs_offset_median_c": 3, "furnace_abs_offset_max_c": 55}), MECHANISMS[2]
    )
    assert sustained.persistent
    assert sustained.sustained == pytest.approx(2 / 3)
    assert sustained.conflict == 0
    assert transient.peak > 0 and not transient.persistent
    assert transient.conflict == 1


def test_correlated_wear_and_vibration_use_maximum_signal():
    wear_only = assess_signal(
        stage(4, {"machining_wear_median_mm": 0.36, "machining_wear_max_mm": 0.36}), MECHANISMS[4]
    )
    both = assess_signal(
        stage(
            4,
            {
                "machining_wear_median_mm": 0.36,
                "machining_wear_max_mm": 0.36,
                "machining_vibration_median": 4.7,
                "machining_vibration_max": 4.7,
            },
        ),
        MECHANISMS[4],
    )
    assert both.sustained == pytest.approx(wear_only.sustained)
    assert both.peak == pytest.approx(wear_only.peak)
    assert both.coverage > wear_only.coverage


def test_smoothed_association_is_signed_and_shrunk_for_small_cohorts():
    earlier = datetime(2025, 1, 1)
    exposed = [
        CohortMember(
            batch_id=1,
            inspection_id=1,
            inspected_at=earlier,
            defective=True,
            persistent_deviation=True,
            source_record_ids=[1],
        )
    ]
    normal = [
        CohortMember(
            batch_id=2,
            inspection_id=2,
            inspected_at=earlier,
            defective=False,
            persistent_deviation=False,
            source_record_ids=[2],
        )
    ]
    result = association("shared", "reference", exposed, normal)
    assert result.exposed_rate == pytest.approx(2 / 3)
    assert result.comparison_rate == pytest.approx(1 / 3)
    assert result.value == pytest.approx((2 / 3 - 1 / 3) / 36)
    assert association("reverse", "reference", normal, exposed).value == pytest.approx(
        -result.value
    )
    assert association("missing", "reference", exposed, []).value == 0


def test_investigation_score_contributions_persistence_and_idempotence(prepared):
    client, _, database, _, _, _, _, example = prepared
    first = client.post("/api/investigations", json={"batch_id": example.snapshot.batch_code})
    assert first.status_code in (201, 200)
    result = first.json()
    assert result["score_kind"] == "relative evidence support"
    assert result["model_context"]["eligible_at_cutoff"]
    assert result["candidates"]
    assert [row["rank"] for row in result["candidates"]] == list(
        range(1, len(result["candidates"]) + 1)
    )
    assert [row["score"] for row in result["candidates"]] == sorted(
        [row["score"] for row in result["candidates"]],
        reverse=True,
    )
    cutoff = datetime.fromisoformat(result["cutoff_at"])
    evidence_ids = {row["id"] for row in result["evidence"]}
    for candidate in result["candidates"]:
        assert candidate["name"] and candidate["stage_id"] in range(1, 6)
        assert candidate["verification_procedure"] and candidate["uncertainty"]["reasons"]
        assert candidate["supporting_evidence"]
        assert isinstance(candidate["conflicting_evidence"], list)
        assert 0 <= candidate["score"] <= 1
        contributions = candidate["score_contributions"]
        assert {item["component"]: item["weight"] for item in contributions} == WEIGHTS
        assert candidate["score"] == pytest.approx(
            max(0, min(1, sum(item["weighted_contribution"] for item in contributions)))
        )
        assert all(
            item["weighted_contribution"] == pytest.approx(item["value"] * item["weight"])
            for item in contributions
        )
        cross, historical = candidate["association_audits"]
        groups = [
            cross["members"],
            cross["comparison_members"],
            historical["members"],
            historical["comparison_members"],
        ]
        all_ids = [member["batch_id"] for group in groups for member in group]
        assert len(all_ids) == len(set(all_ids))
        assert example.snapshot.batch_id not in all_ids
        assert all(
            datetime.fromisoformat(member["inspected_at"]) < cutoff
            for group in groups
            for member in group
        )
        assert set(candidate["related_batch_ids"]) == {
            member["batch_id"] for member in cross["members"]
        }
        assert set(candidate["source_record_ids"]) <= evidence_ids
    identifier = result["id"]
    assert client.get(f"/api/investigations/{identifier}").json() == result
    repeated = client.post("/api/investigations", json={"batch_id": example.snapshot.batch_id})
    assert repeated.status_code == 200 and repeated.json() == result
    with database.session_factory() as session:
        record = session.get(Investigation, identifier)
        assert record.fingerprint == record_fingerprint(record.audit_payload, record.graph_payload)
        rows = list(
            session.scalars(
                select(RootCauseCandidate)
                .where(
                    RootCauseCandidate.investigation_id == identifier,
                )
                .order_by(RootCauseCandidate.rank)
            )
        )
        assert len(rows) == len(result["candidates"])
        for row, candidate in zip(rows, result["candidates"], strict=True):
            assert row.score == candidate["score"] and row.details == candidate
            linked = set(
                session.scalars(
                    select(CandidateEvidence.source_record_id).where(
                        CandidateEvidence.candidate_id == row.id,
                    )
                )
            )
            assert linked == set(candidate["source_record_ids"])


def test_workspace_review_original_records_and_deterministic_impact(prepared):
    client, _, database, _, _, _, _, example = prepared
    result = client.post(
        "/api/investigations", json={"batch_id": example.snapshot.batch_code}
    ).json()
    path = f"/api/investigations/{result['id']}"
    assert client.get(f"{path}/review").json()["status"] == "pending"
    saved = client.post(f"{path}/review", json={"status": "in_review", "note": "Check tooling"})
    assert saved.status_code == 200
    assert client.get(f"{path}/review").json() == saved.json()
    assert client.get(path).json() == result
    assert client.post(f"{path}/review", json={"status": "invalid"}).status_code == 422
    source_id = result["evidence"][0]["id"]
    source = client.get(f"/api/source-records/{source_id}").json()
    with database.session_factory() as session:
        assert source["payload"] == session.get(SourceRecord, source_id).payload
    assert client.get("/api/source-records/99999999").status_code == 404

    response = client.get(f"{path}/impact?page_size=200")
    assert response.status_code == 200
    impact = response.json()
    assert impact == client.get(f"{path}/impact?page_size=200").json()
    assert impact["total"] == sum(impact["priority_counts"].values()) > 0
    assert impact["investigation_fingerprint"] == result["fingerprint"]
    cutoff = datetime.fromisoformat(impact["cutoff_at"])
    for row in impact["items"]:
        assert row["batch_id"] != result["batch_id"]
        assert row["matches"] and row["source_record_ids"] and row["reasons"]
        assert all(
            datetime.fromisoformat(flag["occurred_at"]) <= cutoff for flag in row["anomalies"]
        )
        if row["priority"] == "lower_observed_risk":
            assert row["inspection_outcome"] == "pass" and row["simulated_exposure_usd"] == 0
    zero = client.get(f"{path}/impact?cost_per_unit=0").json()
    assert zero["simulated_exposure_usd"] == 0
    assert zero["priority_counts"] == impact["priority_counts"]
    assert zero["impact_fingerprint"] != impact["impact_fingerprint"]


def test_reporting_simulation_and_local_copilot(prepared):
    client, _, _, _, _, _, _, example = prepared
    audit = client.post(
        "/api/investigations", json={"batch_id": example.snapshot.batch_code}
    ).json()
    path = f"/api/investigations/{audit['id']}"
    simulation = client.get(f"{path}/simulation?coverage=0.5&cost_per_unit=5").json()
    assert simulation["scenario_budget_usd"] == round(simulation["full_budget_usd"] / 2, 2)
    assert client.get(f"{path}/simulation?coverage=1.1").status_code == 422
    assert client.get(f"{path}/copilot?topic=verification").json()["answer"]
    pdf = client.get(f"{path}/report.pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-") and pdf.content.endswith(b"%%EOF\n")
    assert audit["batch_code"].encode() in pdf.content
    export = client.get(f"{path}/impact.csv")
    assert export.status_code == 200 and "source_record_ids" in export.text
    assert client.get("/api/evaluation/report").json()["rca"] is None
    assert len(client.get("/api/demo/scenarios").json()["scenarios"]) == 3


def test_graph_and_investigation_are_immutable_and_survive_restart(prepared):
    client, settings, database, _, _, _, _, example = prepared
    result = client.post(
        "/api/investigations", json={"batch_id": example.snapshot.batch_code}
    ).json()
    identifier = result["id"]
    graph_response = client.get(f"/api/investigations/{identifier}/graph").json()
    assert graph_response["fingerprint"] == result["fingerprint"]
    graph = graph_response["graph"]
    nodes = {node["data"]["id"]: node["data"] for node in graph["elements"]["nodes"]}
    assert len(nodes) == graph["node_count"]
    for edge in graph["elements"]["edges"]:
        assert edge["data"]["source"] in nodes and edge["data"]["target"] in nodes
    for candidate in result["candidates"]:
        event = node_id("process_event", candidate["process_event_id"])
        if event in nodes:
            assert candidate["rank"] in nodes[event]["attributes"]["candidate_ranks"]
    # Alter a current measured record and prove retrieval remains the saved audit.
    with database.session_factory.begin() as session:
        reading = session.scalar(
            select(ProcessReading)
            .where(
                ProcessReading.run_id == example.snapshot.stages[2].run_id,
            )
            .limit(1)
        )
        reading_id, original = reading.id, reading.value
        reading.value = original + 500
    try:
        assert client.get(f"/api/investigations/{identifier}").json() == result
        assert client.get(f"/api/investigations/{identifier}/graph").json() == graph_response
        with TestClient(create_app(settings)) as restarted:
            assert restarted.get(f"/api/investigations/{identifier}").json() == result
    finally:
        with database.session_factory.begin() as session:
            session.get(ProcessReading, reading_id).value = original


def test_earlier_investigation_excludes_later_trained_model(prepared):
    client, _, database, split, artifact, _, _, _ = prepared
    early = next(row for row in split.train if row.label)
    with database.session_factory() as session:
        catalog = Catalog(session, artifact)
        batch = session.get(ProductionBatch, early.snapshot.batch_id)
        inspection = catalog.inspections[batch.id]
        graph = build_graph(session, inspection.inspected_at, batch)
        analysis = analyze(
            catalog,
            batch.id,
            batch.batch_code,
            inspection,
            None,
            upstream_trace(graph, node_id("production_batch", batch.id)),
        )
        assert not analysis.model_context.eligible_at_cutoff
        assert analysis.model_context.defect_risk is None
        assert analysis.model_context.stage_anomaly_scores == {}
        assert all(
            candidate.signal_audit["isolation_margin"] is None for candidate in analysis.candidates
        )
    assert client.get("/api/health").status_code == 200


def test_maintenance_candidate_uses_actual_overdue_interval(prepared):
    _, _, database, _, artifact, _, _, _ = prepared
    with database.session_factory() as session:
        catalog = Catalog(session, artifact)
        selection = next(
            (row.snapshot, stage_id, stage)
            for row in catalog.history
            for stage_id, stage in row.snapshot.stages.items()
            if catalog.signals[(row.snapshot.batch_id, stage_id)].peak == 0
            and catalog.service_context(stage.run_id).typical_runs is not None
            and catalog.service_context(stage.run_id).completed_runs >= 2
        )
        snapshot, stage_id, stage = selection
        event = catalog.runs[stage.run_id]
        for service in session.scalars(
            select(MaintenanceEvent).where(
                MaintenanceEvent.machine_id == event.machine_id,
                MaintenanceEvent.completed_at <= event.started_at,
                MaintenanceEvent.maintenance_type == "preventive_service",
            )
        ):
            service.runs_since_previous_service = 1
        session.flush()
        updated = Catalog(session, artifact)
        inspection = updated.inspections[snapshot.batch_id]
        batch = session.get(ProductionBatch, snapshot.batch_id)
        graph = build_graph(session, inspection.inspected_at, batch)
        trace = upstream_trace(graph, node_id("production_batch", batch.id))
        candidates = generate_inputs(updated, trace, inspection.inspected_at)
        assert any(row.mechanism.key == f"maintenance_gap_stage_{stage_id}" for row in candidates)
        analysis = analyze(updated, batch.id, batch.batch_code, inspection, None, trace)
        candidate = next(
            row
            for row in analysis.candidates
            if row.candidate_key == f"maintenance_gap_stage_{stage_id}"
        )
        assert candidate.signal_audit["completed_runs_since_service"] > 1
        assert candidate.signal_audit["typical_service_interval"] == 1
        assert any(item.kind == "maintenance_context" for item in candidate.supporting_evidence)
        session.rollback()


def test_incidents_and_invalid_investigation_requests(prepared):
    client, _, database, _, _, _, truth_path, example = prepared
    response = client.post("/api/investigations", json={"batch_id": example.snapshot.batch_code})
    assert response.status_code in (200, 201)
    count = client.get("/api/data/status").json()["counts"]["defects"]
    incidents = client.get("/api/incidents?page_size=2").json()
    assert incidents["total"] == count and len(incidents["items"]) == 2
    matching = client.get(
        "/api/incidents", params={"search": example.snapshot.batch_code, "investigated": True}
    ).json()
    assert (
        matching["total"] == 1
        and matching["items"][0]["latest_investigation_id"] == response.json()["id"]
    )
    control = next(
        row
        for row in json.loads(truth_path.read_text(encoding="utf-8"))
        if row["scenario"] == "negative_control"
    )
    assert (
        client.post("/api/investigations", json={"batch_id": control["batch_code"]}).status_code
        == 409
    )
    assert client.post("/api/investigations", json={"batch_id": "UNKNOWN"}).status_code == 404
    assert client.post("/api/investigations", json={"batch_id": True}).status_code == 422
    assert client.get("/api/investigations/999999").status_code == 404
    assert client.get("/api/investigations/999999/graph").status_code == 404
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRecord)) > 0


def test_evaluation_uses_ground_truth_only_after_all_rankings(prepared, monkeypatch):
    _, settings, database, split, artifact, metadata, truth_path, _ = prepared
    original_analyze = rca_evaluation.analyze
    original_read = Path.read_text
    scored = []

    def observed_analyze(*args, **kwargs):
        result = original_analyze(*args, **kwargs)
        scored.append(result.batch_code)
        return result

    def checked_read(path, *args, **kwargs):
        if path == truth_path:
            assert len(scored) == len(split.test)
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(rca_evaluation, "analyze", observed_analyze)
    monkeypatch.setattr(Path, "read_text", checked_read)
    with database.session_factory() as session:
        result = rca_evaluation.evaluate(
            session,
            artifact,
            settings.model_dir / metadata["artifact_id"] / "split.json",
            truth_path,
        )
    assert result["heldout_batches"] == result["matched_truth_batches"] == len(split.test)
    assert result["negative_controls"]["batches"] > 0
    assert 0 <= result["negative_controls"]["actionable_false_attribution_rate"] <= 1
    assert result["root_cause_metrics"]["batches"] > 0
    assert 0 <= result["root_cause_metrics"]["top1_accuracy"] <= 1
    assert len(scored) == len(set(scored))


def test_multifactor_metrics_account_for_all_factors_and_missing_rankings():
    sample = [
        {
            "planted_factors": ["A", "B"],
            "ranking": [
                {"candidate_key": "A", "actionable": True},
                {"candidate_key": "X", "actionable": False},
                {"candidate_key": "B", "actionable": True},
            ],
        },
        {
            "planted_factors": ["C", "D"],
            "ranking": [
                {"candidate_key": "X", "actionable": False},
                {"candidate_key": "C", "actionable": True},
            ],
        },
        {"planted_factors": ["E"], "ranking": []},
    ]
    result = rca_evaluation.summarize(sample)
    assert result["top1_accuracy"] == pytest.approx(1 / 3)
    assert result["top3_recall"] == pytest.approx((1 + 0.5) / 3)
    assert result["mean_reciprocal_rank"] == pytest.approx((1 + 0.5) / 3)
    assert result["top3_all_factors"] == 1
