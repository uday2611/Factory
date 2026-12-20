"""Actual holdout metrics and post-prediction ground-truth evaluation."""

import json
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score

from app.ml.baseline import threshold_stage
from app.ml.features import STAGE_FEATURES, SUPERVISED_FEATURES, BatchFeatures
from app.ml.training import DataSplit, TrainedModels, frame, isolation_scores, risk_probabilities

MODEL_NAMES = ("threshold_baseline", "isolation_forest", "random_forest")
FACTOR_STAGES = {
    "material_quality": 1,
    "furnace_temperature": 2,
    "cooling_rate": 3,
    "machine_wear": 4,
    "assembly_deviation": 5,
}


def binary_metrics(actual, predicted) -> dict:
    tn, fp, fn, tp = (
        int(value) for value in confusion_matrix(actual, predicted, labels=[0, 1]).ravel()
    )
    return {
        "samples": tn + fp + fn + tp,
        "positives": tp + fn,
        "predicted_positives": tp + fp,
        "precision": float(precision_score(actual, predicted, zero_division=0)),
        "recall": float(recall_score(actual, predicted, zero_division=0)),
        "f1": float(f1_score(actual, predicted, zero_division=0)),
        "false_positive_rate": fp / (fp + tn) if fp + tn else None,
        "confusion_matrix": [[tn, fp], [fn, tp]],
    }


def benchmark(score_one: Callable, snapshots: list[BatchFeatures], count: int) -> dict:
    indices = np.linspace(0, len(snapshots) - 1, min(count, len(snapshots)), dtype=int)
    score_one(snapshots[int(indices[0])])  # Warm-up excluded.
    times = []
    for index in indices:
        started = time.perf_counter_ns()
        score_one(snapshots[int(index)])
        times.append((time.perf_counter_ns() - started) / 1_000_000)
    return {
        "samples": len(times),
        "mean_ms": float(np.mean(times)),
        "median_ms": float(np.median(times)),
        "p95_ms": float(np.percentile(times, 95)),
    }


def heldout_predictions(models: TrainedModels, snapshots: list[BatchFeatures]) -> dict:
    test_frame = frame(snapshots, SUPERVISED_FEATURES)
    baseline = {
        stage_id: np.array(
            [
                threshold_stage(snapshot.stages[stage_id])["flagged"] is True
                for snapshot in snapshots
            ]
        )
        for stage_id in STAGE_FEATURES
    }
    isolation = {
        stage_id: isolation_scores(models.stage_models[stage_id], test_frame[list(fields)]) > 0
        for stage_id, fields in STAGE_FEATURES.items()
    }
    probability = risk_probabilities(models.risk_model, test_frame)
    predictions = {
        "threshold_baseline": np.column_stack(list(baseline.values())).any(axis=1),
        "isolation_forest": np.column_stack(list(isolation.values())).any(axis=1),
        "random_forest": probability >= models.config.risk_threshold,
    }
    return {
        "batch": predictions,
        "threshold_stages": baseline,
        "isolation_stages": isolation,
        "risk_probabilities": probability,
    }


def load_truth(path: Path | None) -> dict[str, dict]:
    """Read evaluation-only labels after all model fitting and scoring is complete."""
    if path is None or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Evaluation truth must be an array of batch records")
    truth = {}
    for item in data:
        code = item["batch_code"]
        factors = item["planted_factors"]
        artifact = item["sensor_artifact_factor"]
        if (
            code in truth
            or not isinstance(factors, list)
            or not set(factors) <= FACTOR_STAGES.keys()
            or (artifact is not None and artifact not in FACTOR_STAGES)
        ):
            raise ValueError("Invalid or duplicate evaluation truth record")
        truth[code] = item
    return truth


def evaluate(models: TrainedModels, split: DataSplit, truth_path: Path | None) -> dict:
    snapshots = [item.snapshot for item in split.test]
    actual = np.array([item.label for item in split.test])
    prediction = heldout_predictions(models, snapshots)
    metrics = {name: binary_metrics(actual, prediction["batch"][name]) for name in MODEL_NAMES}
    count = models.config.latency_samples

    def threshold_one(snapshot):
        return [threshold_stage(stage) for stage in snapshot.stages.values()]

    def isolation_one(snapshot):
        return [
            isolation_scores(models.stage_models[stage], frame([snapshot], list(fields)))
            for stage, fields in STAGE_FEATURES.items()
        ]

    def risk_one(snapshot):
        return risk_probabilities(models.risk_model, frame([snapshot], SUPERVISED_FEATURES))

    for name, scorer in zip(MODEL_NAMES, (threshold_one, isolation_one, risk_one), strict=True):
        metrics[name]["inference_latency"] = benchmark(scorer, snapshots, count)

    # Ground truth may only be read here, after all predictions and latency
    # measurements are frozen. It is never passed to a training or scoring function.
    truth = load_truth(truth_path)
    matched = [index for index, snapshot in enumerate(snapshots) if snapshot.batch_code in truth]
    stage_results = {}
    controls = [
        index
        for index in matched
        if truth[snapshots[index].batch_code]["scenario"] == "negative_control"
    ]
    if matched:
        for stage in STAGE_FEATURES:
            expected = []
            for index in matched:
                record = truth[snapshots[index].batch_code]
                affected = {FACTOR_STAGES[factor] for factor in record["planted_factors"]}
                if record["sensor_artifact_factor"] is not None:
                    affected.add(FACTOR_STAGES[record["sensor_artifact_factor"]])
                expected.append(int(stage in affected))
            stage_results[str(stage)] = {
                "threshold_baseline": binary_metrics(
                    expected,
                    prediction["threshold_stages"][stage][matched],
                ),
                "isolation_forest": binary_metrics(
                    expected,
                    prediction["isolation_stages"][stage][matched],
                ),
            }
    return {
        "target": "first observed pass/fail inspection after assembly completion",
        "decision_rules": {
            "threshold_baseline": "any stage exceeds operating range",
            "isolation_forest": "any stage has positive anomaly score",
            "random_forest": f"fail probability >= {models.config.risk_threshold}",
        },
        "batch_outcome_metrics": metrics,
        "latency_method": "Warm single-batch model scoring on "
        "deterministic held-out samples in milliseconds. "
        "Excludes database extraction, artifact loading, and explanations.",
        "evaluation_truth": {
            "matched_batches": len(matched),
            "heldout_batches": len(snapshots),
            "stage_target": "planted stage perturbation or sensor artifact (evaluation only)",
            "stage_anomaly_metrics": stage_results,
            "negative_control_count": len(controls),
            "negative_control_metrics": {
                name: binary_metrics(actual[controls], prediction["batch"][name][controls])
                for name in MODEL_NAMES
            }
            if controls
            else {},
        },
    }
