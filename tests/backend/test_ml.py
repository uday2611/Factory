import json
from datetime import timedelta

import numpy as np
import pytest
from app.config import Settings
from app.main import create_app
from app.ml.artifacts import ModelRegistry, ModelUnavailable, save_artifacts, sha256_file
from app.ml.baseline import threshold_stage
from app.ml.evaluation import binary_metrics, evaluate, heldout_predictions
from app.ml.features import STAGE_FEATURES, SUPERVISED_FEATURES, extract_features
from app.ml.inference import anomaly_results, defect_risk
from app.ml.training import (
    TrainingConfig,
    fit_models,
    frame,
    isolation_scores,
    label_examples,
    risk_probabilities,
    split_examples,
)
from app.models import (
    ProcessReading,
    ProductionBatch,
    ProductionRun,
    QualityInspection,
    SourceRecord,
)
from app.synthetic.config import GeneratorConfig
from app.synthetic.export import export_dataset
from app.synthetic.generator import generate_dataset
from fastapi.testclient import TestClient
from sqlalchemy import select


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    root = tmp_path_factory.mktemp("phase4")
    dataset_dir = root / "observations"
    export_dataset(generate_dataset(GeneratorConfig(batch_count=320)), dataset_dir)
    model_dir = root / "models"
    config = TrainingConfig(seed=42, isolation_trees=20, random_forest_trees=30, latency_samples=3)
    settings = Settings(
        database_url="sqlite:///:memory:",
        demo_data_dir=dataset_dir / "observations",
        model_dir=model_dir,
    )
    truth = dataset_dir / "ground_truth" / "batch_truth.json"
    with TestClient(create_app(settings)) as client:
        assert client.post("/api/demo/load").status_code == 200
        database = client.app.state.database
        with database.session_factory() as session:
            snapshots = extract_features(session)
            labeled = label_examples(session, snapshots)
        split = split_examples(labeled, config)
        models = fit_models(split, config)
        metrics = evaluate(models, split, truth)
        metadata = save_artifacts(model_dir, models, split, metrics, len(snapshots))
        yield client, snapshots, labeled, split, models, metrics, metadata, model_dir, truth


def test_feature_schema_and_chronological_lot_disjoint_split(trained):
    _, snapshots, labeled, split, models, _, _, _, _ = trained
    assert len(snapshots) == len(labeled) == 320
    assert len(split.train) + len(split.test) + len(split.purged) == len(labeled)
    assert {entry.snapshot.lot_code for entry in split.train}.isdisjoint(
        entry.snapshot.lot_code for entry in split.test
    )
    assert all(entry.inspection_at < split.boundary for entry in split.train)
    assert all(entry.snapshot.prediction_at >= split.boundary for entry in split.test)
    assert all(entry.inspection_at > entry.snapshot.prediction_at for entry in labeled)
    assert {entry.label for entry in split.train} == {0, 1}
    assert {entry.label for entry in split.test} == {0, 1}
    assert len(SUPERVISED_FEATURES) == 33
    for snapshot in snapshots:
        assert snapshot.ready
        assert set(snapshot.stages) == {1, 2, 3, 4, 5}
        assert set(snapshot.vector()) == set(SUPERVISED_FEATURES)
    forbidden = {
        "batch_code",
        "lot_code",
        "scenario",
        "planted_factors",
        "defective_units",
        "outcome",
        "inspected_at",
        "completed_at",
        "unit_defect_probability",
    }
    assert not forbidden & set(SUPERVISED_FEATURES)
    assert models.dataset_version == split.dataset_version


def test_train_only_imputation_and_scaled_stage_pipelines(trained):
    _, _, _, split, models, _, _, _, _ = trained
    train_frame = frame([row.snapshot for row in split.train], SUPERVISED_FEATURES)
    assert models.risk_model.named_steps["forest"].class_weight == "balanced_subsample"
    np.testing.assert_allclose(
        models.risk_model.named_steps["imputer"].statistics_, train_frame.median().to_numpy()
    )
    for stage, fields in STAGE_FEATURES.items():
        pipeline = models.stage_models[stage]
        assert list(pipeline.named_steps) == ["imputer", "scaler", "forest"]
        np.testing.assert_allclose(
            pipeline.named_steps["imputer"].statistics_,
            train_frame[list(fields)].median().to_numpy(),
        )
        heldout = frame([split.test[0].snapshot], list(fields))
        heldout.iloc[0, 0] = np.nan
        before = pipeline.named_steps["imputer"].statistics_.copy()
        assert np.isfinite(isolation_scores(pipeline, heldout)).all()
        np.testing.assert_array_equal(before, pipeline.named_steps["imputer"].statistics_)
    heldout = frame([split.test[0].snapshot], SUPERVISED_FEATURES)
    heldout.iloc[0, 1] = np.nan
    probabilities = risk_probabilities(models.risk_model, heldout)
    assert np.isfinite(probabilities).all() and 0 <= probabilities[0] <= 1


def test_future_reading_and_inspection_changes_do_not_change_features(trained):
    client, _, _, split, _, _, _, _, _ = trained
    batch_id = split.test[0].snapshot.batch_id
    database = client.app.state.database
    with database.session_factory() as session:
        before = extract_features(session, batch_id)[0]
        batch = session.get(ProductionBatch, batch_id)
        batch.completed_at += timedelta(days=10)
        inspection = session.scalar(
            select(QualityInspection).where(QualityInspection.batch_id == batch_id)
        )
        inspection.outcome = "pass" if inspection.outcome == "fail" else "fail"
        inspection.average_hardness_hv = 999.0
        inspection.max_dimension_error_mm = 100.0
        inspection.defective_units = 19
        run = session.get(ProductionRun, before.stages[2].run_id)
        source = SourceRecord(
            source_system="synthetic-ml-test",
            record_type="future",
            external_id="future-sensor",
            payload={"future": True},
        )
        session.add(source)
        session.flush()
        session.add(
            ProcessReading(
                run_id=run.id,
                parameter="temperature_c",
                value=99999,
                unit="C",
                observed_at=before.prediction_at + timedelta(minutes=1),
                source_record_id=source.id,
            )
        )
        session.add(
            ProductionRun(
                run_code="FUTURE-REWORK",
                operation="assembly",
                stage_id=5,
                batch_id=batch_id,
                machine_id=run.machine_id,
                started_at=before.prediction_at + timedelta(days=1),
                ended_at=before.prediction_at + timedelta(days=1, minutes=30),
                source_record_id=source.id,
            )
        )
        session.flush()
        after = extract_features(session, batch_id)[0]
        assert before == after
        session.rollback()


def test_partial_missing_sensor_value_remains_missing_without_fabrication(trained):
    client, _, _, split, models, _, _, _, _ = trained
    batch_id = split.test[0].snapshot.batch_id
    database = client.app.state.database
    with database.session_factory() as session:
        before = extract_features(session, batch_id)[0]
        run_id = before.stages[4].run_id
        for reading in session.scalars(
            select(ProcessReading).where(
                ProcessReading.run_id == run_id,
                ProcessReading.parameter == "tool_wear_mm",
            )
        ):
            session.delete(reading)
        session.flush()
        after = extract_features(session, batch_id)[0]
        assert after.ready
        assert after.vector()["machining_wear_median_mm"] is None
        result = defect_risk(after, models)
        assert 0 <= result.defect_risk <= 1
        assert result.feature_values["machining_wear_median_mm"] is None
        assert any(
            contribution.feature == "machining_wear_median_mm"
            and contribution.observed_value is None
            for contribution in result.contributions
        )
        session.rollback()


def test_same_seed_reproduces_predictions_and_split(trained):
    _, _, labeled, split, models, _, _, _, _ = trained
    regenerated_split = split_examples(labeled, models.config)
    assert regenerated_split == split
    regenerated = fit_models(regenerated_split, models.config)
    assert regenerated.model_version == models.model_version
    snapshots = [item.snapshot for item in split.test]
    values = frame(snapshots, SUPERVISED_FEATURES)
    np.testing.assert_array_equal(
        risk_probabilities(models.risk_model, values),
        risk_probabilities(regenerated.risk_model, values),
    )
    for stage, fields in STAGE_FEATURES.items():
        np.testing.assert_array_equal(
            isolation_scores(models.stage_models[stage], values[list(fields)]),
            isolation_scores(regenerated.stage_models[stage], values[list(fields)]),
        )


def test_persisted_bundle_and_metrics_are_verifiable(trained):
    _, _, _, split, models, metrics, metadata, directory, _ = trained
    loaded = ModelRegistry(directory).active()
    assert loaded.metadata == json.loads(json.dumps(metadata))
    assert loaded.evaluation == metrics
    bundle_path = directory / metadata["artifact_id"]
    for name, digest in metadata["files"].items():
        assert sha256_file(bundle_path / name) == digest
    records = json.loads((bundle_path / "split.json").read_text(encoding="utf-8"))
    assert {row["material_lot"] for row in records["train"]}.isdisjoint(
        row["material_lot"] for row in records["test"]
    )
    assert metadata["training_config"]["seed"] == models.config.seed
    assert metadata["feature_schema"]["supervised_features"] == list(SUPERVISED_FEATURES)
    assert metadata["dataset_version"] == split.dataset_version
    values = frame([item.snapshot for item in split.test], SUPERVISED_FEATURES)
    np.testing.assert_array_equal(
        risk_probabilities(loaded.models.risk_model, values),
        risk_probabilities(models.risk_model, values),
    )


def test_metrics_are_computed_from_heldout_predictions(trained):
    _, _, _, split, models, metrics, _, _, _ = trained
    actual = [item.label for item in split.test]
    prediction = heldout_predictions(models, [item.snapshot for item in split.test])
    for name, results in metrics["batch_outcome_metrics"].items():
        expected = binary_metrics(actual, prediction["batch"][name])
        assert {key: results[key] for key in expected} == expected
        assert sum(sum(row) for row in results["confusion_matrix"]) == len(split.test)
        assert results["inference_latency"]["samples"] == models.config.latency_samples
        assert results["inference_latency"]["median_ms"] > 0


def test_negative_controls_have_independent_evaluation_and_real_inference(trained):
    _, _, _, split, models, metrics, _, _, truth_path = trained
    truth = {row["batch_code"]: row for row in json.loads(truth_path.read_text(encoding="utf-8"))}
    snapshots = [item.snapshot for item in split.test]
    controls = [
        index
        for index, snapshot in enumerate(snapshots)
        if truth[snapshot.batch_code]["scenario"] == "negative_control"
    ]
    assert controls
    assert all(split.test[index].label == 0 for index in controls)
    prediction = heldout_predictions(models, snapshots)
    evaluation = metrics["evaluation_truth"]
    assert evaluation["negative_control_count"] == len(controls)
    for name, result in evaluation["negative_control_metrics"].items():
        assert result == binary_metrics([0] * len(controls), prediction["batch"][name][controls])
    for index in controls:
        snapshot = snapshots[index]
        assert any(threshold_stage(stage)["flagged"] for stage in snapshot.stages.values())
        risk = defect_risk(snapshot, models)
        assert risk.defect_risk == pytest.approx(prediction["risk_probabilities"][index])
        assert risk.predicted_defect == (risk.defect_risk >= models.config.risk_threshold)
    assert set(evaluation["stage_anomaly_metrics"]) == {"1", "2", "3", "4", "5"}


def test_truth_file_only_changes_post_prediction_evaluation(trained):
    _, _, _, split, models, with_truth, _, _, _ = trained
    without_truth = evaluate(models, split, None)
    assert without_truth["evaluation_truth"]["matched_batches"] == 0
    assert without_truth["evaluation_truth"]["stage_anomaly_metrics"] == {}
    for name, metrics in with_truth["batch_outcome_metrics"].items():
        assert {key: value for key, value in metrics.items() if key != "inference_latency"} == {
            key: value
            for key, value in without_truth["batch_outcome_metrics"][name].items()
            if key != "inference_latency"
        }


def test_inference_apis_clamp_to_preinspection_milestone(trained):
    client, _, _, split, models, _, _, _, _ = trained
    example = split.test[0]
    code = example.snapshot.batch_code
    anomalies = client.get(f"/api/anomalies/{code}")
    risk = client.get(f"/api/defect-risk/{code}")
    assert anomalies.status_code == risk.status_code == 200
    data = risk.json()
    assert [row["stage_id"] for row in anomalies.json()["stages"]] == [1, 2, 3, 4, 5]
    assert data["model_version"] == models.model_version
    assert data["prediction_at"] == example.snapshot.prediction_at.isoformat() + "Z"
    assert len(data["contributions"]) == len(SUPERVISED_FEATURES)
    assert data["defect_risk"] == pytest.approx(defect_risk(example.snapshot, models).defect_risk)
    for contribution in data["contributions"]:
        assert contribution["contribution"] == pytest.approx(
            data["defect_risk"] - contribution["score_at_median"],
        )
    early = example.snapshot.stages[1].completed_at.isoformat() + "Z"
    partial = client.get(f"/api/anomalies/{code}", params={"as_of": early})
    assert partial.status_code == 200 and len(partial.json()["stages"]) == 1
    assert client.get(f"/api/defect-risk/{code}", params={"as_of": early}).status_code == 409
    later = (example.inspection_at + timedelta(days=1)).isoformat() + "Z"
    assert client.get(f"/api/defect-risk/{code}", params={"as_of": later}).json() == data
    assert client.get("/api/defect-risk/MISSING").status_code == 404
    assert client.get("/api/evaluation/metrics").json()["evaluation"] == trained[5]


def test_stage_explanation_matches_actual_isolation_decision(trained):
    _, _, _, split, models, _, _, _, _ = trained
    response = anomaly_results(split.test[0].snapshot, models)
    for stage in response.stages:
        assert stage.isolation_forest is not None
        assert stage.isolation_forest.score == pytest.approx(
            float(
                isolation_scores(
                    models.stage_models[stage.stage_id],
                    frame([split.test[0].snapshot], list(STAGE_FEATURES[stage.stage_id])),
                )[0]
            )
        )
        for contribution in stage.isolation_forest.contributions:
            assert contribution.contribution == pytest.approx(
                stage.isolation_forest.score - contribution.score_at_median,
            )


def test_missing_artifact_is_reported_as_unavailable(tmp_path):
    with TestClient(
        create_app(Settings(database_url="sqlite:///:memory:", model_dir=tmp_path / "untrained"))
    ) as client:
        response = client.get("/api/evaluation/metrics")
        assert response.status_code == 503
        assert "No trained model" in response.json()["detail"]
        assert client.get("/api/health").status_code == 200
    with pytest.raises(ModelUnavailable):
        ModelRegistry(tmp_path / "untrained").active()
