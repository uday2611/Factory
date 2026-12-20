"""Explainable single-batch inference using the saved preprocessing pipelines."""

from collections.abc import Callable
from datetime import datetime

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml.baseline import threshold_stage
from app.ml.features import (
    FEATURE_DESCRIPTIONS,
    STAGE_FEATURES,
    STAGE_NAMES,
    SUPERVISED_FEATURES,
    BatchFeatures,
    extract_features,
)
from app.ml.schemas import AnomalyResponse, DefectRiskResponse, FeatureContribution, StageAnomaly
from app.ml.training import TrainedModels, frame, isolation_scores, risk_probabilities
from app.models import ProductionBatch

EXPLANATION_METHOD = (
    "Replace one observed feature at a time with its training-set median and measure the "
    "change in the model output. Positive contributions support the original score; "
    "negative contributions reduce it. Correlated features may interact."
)


class BatchNotFound(ValueError):
    pass


class NotReady(ValueError):
    pass


def find_snapshot(session: Session, identifier: str, as_of: datetime | None) -> BatchFeatures:
    batch_id = session.scalar(
        select(ProductionBatch.id).where(ProductionBatch.batch_code == identifier)
    )
    if (
        batch_id is None
        and identifier.isascii()
        and identifier.isdecimal()
        and len(identifier) <= 18
    ):
        batch_id = session.scalar(
            select(ProductionBatch.id).where(ProductionBatch.id == int(identifier))
        )
    if batch_id is None:
        raise BatchNotFound("Production batch not found")
    snapshot = extract_features(session, batch_id, as_of)[0]
    if snapshot.prediction_at is None:
        raise NotReady("No completed pre-inspection production stage at the requested time")
    return snapshot


def explain(
    values: pd.DataFrame,
    original: float,
    training_medians: dict[str, float],
    score: Callable[[pd.DataFrame], np.ndarray],
) -> list[FeatureContribution]:
    """Batch all one-feature median replacements into a single model invocation."""
    names = list(values.columns)
    replacements = np.repeat(values.to_numpy(), len(names), axis=0)
    for index, name in enumerate(names):
        replacements[index, index] = training_medians[name]
    changed = score(pd.DataFrame(replacements, columns=names))
    contributions = [
        FeatureContribution(
            feature=name,
            description=FEATURE_DESCRIPTIONS[name],
            observed_value=None if pd.isna(values.iloc[0, index]) else float(values.iloc[0, index]),
            training_median=training_medians[name],
            score_at_median=float(changed[index]),
            contribution=float(original - changed[index]),
        )
        for index, name in enumerate(names)
    ]
    return sorted(contributions, key=lambda item: (-abs(item.contribution), item.feature))


def context(snapshot: BatchFeatures, models: TrainedModels) -> dict:
    return {
        "batch_id": snapshot.batch_id,
        "batch_code": snapshot.batch_code,
        "prediction_at": snapshot.prediction_at,
        "complete_for_risk": snapshot.ready,
        "model_version": models.model_version,
        "dataset_version": models.dataset_version,
    }


def anomaly_results(snapshot: BatchFeatures, models: TrainedModels) -> AnomalyResponse:
    stages = []
    for stage_id, stage in snapshot.stages.items():
        isolation = None
        if stage.has_observations:
            values = frame([snapshot], list(STAGE_FEATURES[stage_id]))
            model = models.stage_models[stage_id]
            score = float(isolation_scores(model, values)[0])
            isolation = {
                "score": score,
                "flagged": score > 0,
                "contributions": explain(
                    values,
                    score,
                    models.training_medians,
                    lambda changed, stage_model=model: isolation_scores(stage_model, changed),
                ),
            }
        stages.append(
            StageAnomaly(
                stage_id=stage_id,
                stage_name=STAGE_NAMES[stage_id],
                process_event_id=stage.run_id,
                completed_at=stage.completed_at,
                source_record_ids=list(stage.source_record_ids),
                threshold=threshold_stage(stage),
                isolation_forest=isolation,
                feature_values=stage.values,
            )
        )
    return AnomalyResponse(
        **context(snapshot, models),
        stages=stages,
        threshold_flagged=any(stage.threshold.flagged is True for stage in stages),
        isolation_forest_flagged=any(
            stage.isolation_forest is not None and stage.isolation_forest.flagged
            for stage in stages
        ),
        explanation_method=EXPLANATION_METHOD,
    )


def defect_risk(snapshot: BatchFeatures, models: TrainedModels) -> DefectRiskResponse:
    if not snapshot.ready:
        raise NotReady(
            "Defect-risk prediction requires observed features from completed stages 1-5"
        )
    values = frame([snapshot], SUPERVISED_FEATURES)
    probability = float(risk_probabilities(models.risk_model, values)[0])
    return DefectRiskResponse(
        **context(snapshot, models),
        model="random_forest",
        defect_risk=probability,
        decision_threshold=models.config.risk_threshold,
        predicted_defect=probability >= models.config.risk_threshold,
        threshold_flagged=any(
            threshold_stage(stage)["flagged"] is True for stage in snapshot.stages.values()
        ),
        isolation_forest_flagged=any(
            float(isolation_scores(models.stage_models[stage], values[list(fields)])[0]) > 0
            for stage, fields in STAGE_FEATURES.items()
        ),
        feature_values=snapshot.vector(),
        stage_source_record_ids={
            key: list(stage.source_record_ids) for key, stage in snapshot.stages.items()
        },
        contributions=explain(
            values,
            probability,
            models.training_medians,
            lambda changed: risk_probabilities(models.risk_model, changed),
        ),
        explanation_method=EXPLANATION_METHOD,
    )
