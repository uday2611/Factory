"""Chronological, material-lot-disjoint training on observed inspection labels."""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd
import sklearn
from pydantic import BaseModel, ConfigDict, Field
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml.features import (
    FEATURE_SCHEMA_VERSION,
    STAGE_FEATURES,
    SUPERVISED_FEATURES,
    BatchFeatures,
)
from app.models import QualityInspection

MODEL_FORMAT_VERSION = 1
MODEL_ALGORITHM_VERSION = "1.0.0"


class TrainingError(ValueError):
    pass


class TrainingConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    test_fraction: float = Field(default=0.20, ge=0.10, le=0.40)
    contamination: float = Field(default=0.12, gt=0, le=0.5)
    isolation_trees: int = Field(default=100, ge=10, le=500)
    random_forest_trees: int = Field(default=160, ge=10, le=500)
    risk_threshold: float = Field(default=0.50, gt=0, lt=1)
    latency_samples: int = Field(default=32, ge=1, le=256)


@dataclass(frozen=True)
class LabeledBatch:
    snapshot: BatchFeatures
    label: int
    inspection_at: datetime
    inspection_code: str


@dataclass(frozen=True)
class DataSplit:
    train: list[LabeledBatch]
    test: list[LabeledBatch]
    purged: list[LabeledBatch]
    boundary: datetime
    dataset_version: str


@dataclass
class TrainedModels:
    config: TrainingConfig
    dataset_version: str
    model_version: str
    stage_models: dict[int, Pipeline]
    risk_model: Pipeline
    training_medians: dict[str, float]


def dataset_version(examples: list[LabeledBatch]) -> str:
    digest = hashlib.sha256(FEATURE_SCHEMA_VERSION.encode())
    for example in sorted(examples, key=lambda item: item.snapshot.batch_code):
        snapshot = example.snapshot
        record = {
            "batch_code": snapshot.batch_code,
            "lot_code": snapshot.lot_code,
            "prediction_at": snapshot.prediction_at.isoformat(),
            "features": snapshot.vector(),
            "label": example.label,
            "inspection_at": example.inspection_at.isoformat(),
            "inspection_code": example.inspection_code,
        }
        digest.update(
            json.dumps(record, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
        )
        digest.update(b"\n")
    return digest.hexdigest()


def label_examples(session: Session, snapshots: list[BatchFeatures]) -> list[LabeledBatch]:
    """Use the first observed final inspection only as the supervised/evaluation label."""
    first_inspection = {}
    for row in session.execute(
        select(
            QualityInspection.batch_id,
            QualityInspection.inspection_code,
            QualityInspection.inspected_at,
            QualityInspection.outcome,
            QualityInspection.defective_units,
        ).order_by(QualityInspection.inspected_at, QualityInspection.id)
    ):
        first_inspection.setdefault(row.batch_id, row)
    labeled = []
    for snapshot in snapshots:
        row = first_inspection.get(snapshot.batch_id)
        if (
            not snapshot.ready
            or not snapshot.lot_code
            or row is None
            or row.outcome not in ("pass", "fail")
            or row.inspected_at <= snapshot.prediction_at
        ):
            continue
        labeled.append(
            LabeledBatch(
                snapshot,
                int(row.outcome == "fail" or (row.defective_units or 0) > 0),
                row.inspected_at,
                row.inspection_code,
            )
        )
    return labeled


def split_examples(examples: list[LabeledBatch], config: TrainingConfig) -> DataSplit:
    """Hold out the latest prediction times and purge earlier shared-lot examples.

    Training inspection labels must also have been available before the first
    held-out prediction. No test records can influence preprocessing or fitting.
    """
    ordered = sorted(
        examples, key=lambda item: (item.snapshot.prediction_at, item.snapshot.batch_code)
    )
    if len(ordered) < 20:
        raise TrainingError("At least 20 eligible inspected batches are needed to train")
    split_index = int(len(ordered) * (1 - config.test_fraction))
    boundary = ordered[split_index].snapshot.prediction_at
    test = [item for item in ordered if item.snapshot.prediction_at >= boundary]
    test_lots = {item.snapshot.lot_code for item in test}
    train, purged = [], []
    for item in ordered:
        if item.snapshot.prediction_at >= boundary:
            continue
        if item.snapshot.lot_code in test_lots or item.inspection_at >= boundary:
            purged.append(item)
        else:
            train.append(item)
    if len(train) < 10 or {item.label for item in train} != {0, 1}:
        raise TrainingError(
            "The purged training set needs at least ten batches and both defect classes"
        )
    if {item.label for item in test} != {0, 1}:
        raise TrainingError("The chronological holdout must contain both defect classes")
    return DataSplit(train, test, purged, boundary, dataset_version(examples))


def frame(snapshots: list[BatchFeatures], columns: tuple[str, ...] | list[str]) -> pd.DataFrame:
    return pd.DataFrame([snapshot.vector() for snapshot in snapshots], columns=columns).astype(
        float
    )


def imputer() -> SimpleImputer:
    return SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True)


def fit_models(split: DataSplit, config: TrainingConfig) -> TrainedModels:
    snapshots = [item.snapshot for item in split.train]
    training_data = frame(snapshots, SUPERVISED_FEATURES)
    medians = {name: float(value) for name, value in training_data.median().fillna(0).items()}
    stage_models = {}
    for stage, fields in STAGE_FEATURES.items():
        pipeline = Pipeline(
            [
                ("imputer", imputer()),
                ("scaler", StandardScaler()),
                (
                    "forest",
                    IsolationForest(
                        n_estimators=config.isolation_trees,
                        contamination=config.contamination,
                        random_state=(config.seed + stage) % 2**32,
                        n_jobs=1,
                    ),
                ),
            ]
        )
        pipeline.fit(training_data[list(fields)])
        stage_models[stage] = pipeline
    risk_model = Pipeline(
        [
            ("imputer", imputer()),
            (
                "forest",
                RandomForestClassifier(
                    n_estimators=config.random_forest_trees,
                    max_depth=10,
                    min_samples_leaf=4,
                    class_weight="balanced_subsample",
                    random_state=config.seed,
                    n_jobs=1,
                ),
            ),
        ]
    )
    risk_model.fit(training_data, np.array([item.label for item in split.train]))
    version = hashlib.sha256(
        json.dumps(
            {
                "dataset_version": split.dataset_version,
                "config": config.model_dump(),
                "feature_schema": FEATURE_SCHEMA_VERSION,
                "algorithm_version": MODEL_ALGORITHM_VERSION,
                "sklearn_version": sklearn.__version__,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return TrainedModels(config, split.dataset_version, version, stage_models, risk_model, medians)


def isolation_scores(model: Pipeline, values: pd.DataFrame) -> np.ndarray:
    # Positive scores indicate Isolation Forest's learned outlier region.
    return -model.decision_function(values)


def risk_probabilities(model: Pipeline, values: pd.DataFrame) -> np.ndarray:
    return model.predict_proba(values)[:, list(model.classes_).index(1)]
