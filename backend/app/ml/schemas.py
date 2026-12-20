"""Typed ML inference and evaluation response contracts."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.ml.training import TrainingConfig
from app.schemas import UtcDateTime


class FeatureContribution(BaseModel):
    feature: str
    description: str
    observed_value: float | None
    training_median: float
    score_at_median: float
    contribution: float


class ThresholdDeviation(BaseModel):
    feature: str
    value: float
    lower: float
    upper: float
    deviation_score: float


class ThresholdResult(BaseModel):
    score: float | None
    flagged: bool | None
    deviations: list[ThresholdDeviation]


class IsolationResult(BaseModel):
    score: float
    flagged: bool
    contributions: list[FeatureContribution]


class StageAnomaly(BaseModel):
    stage_id: int
    stage_name: str
    process_event_id: int
    completed_at: UtcDateTime
    source_record_ids: list[int]
    threshold: ThresholdResult
    isolation_forest: IsolationResult | None
    feature_values: dict[str, float | None]


class InferenceContext(BaseModel):
    batch_id: int
    batch_code: str
    prediction_at: UtcDateTime
    model_version: str
    dataset_version: str
    complete_for_risk: bool


class AnomalyResponse(InferenceContext):
    stages: list[StageAnomaly]
    threshold_flagged: bool
    isolation_forest_flagged: bool
    explanation_method: str


class DefectRiskResponse(InferenceContext):
    model: Literal["random_forest"]
    defect_risk: float
    decision_threshold: float
    predicted_defect: bool
    threshold_flagged: bool
    isolation_forest_flagged: bool
    feature_values: dict[str, float | None]
    stage_source_record_ids: dict[int, list[int]]
    contributions: list[FeatureContribution]
    explanation_method: str


class BinaryMetrics(BaseModel):
    samples: int
    positives: int
    predicted_positives: int
    precision: float
    recall: float
    f1: float
    false_positive_rate: float | None
    confusion_matrix: list[list[int]]


class LatencyMetrics(BaseModel):
    samples: int
    mean_ms: float
    median_ms: float
    p95_ms: float


class BatchMetrics(BinaryMetrics):
    inference_latency: LatencyMetrics


class TruthEvaluation(BaseModel):
    matched_batches: int
    heldout_batches: int
    stage_target: str
    stage_anomaly_metrics: dict[str, dict[str, BinaryMetrics]]
    negative_control_count: int
    negative_control_metrics: dict[str, BinaryMetrics]


class EvaluationMetrics(BaseModel):
    target: str
    decision_rules: dict[str, str]
    batch_outcome_metrics: dict[str, BatchMetrics]
    latency_method: str
    evaluation_truth: TruthEvaluation


class SplitPartition(BaseModel):
    batches: int
    defects: int
    material_lots: int


class SplitSummary(BaseModel):
    strategy: str
    test_begins_at: datetime
    database_batches: int
    eligible_batches: int
    train: SplitPartition
    test: SplitPartition
    purged: SplitPartition


class EvaluationResponse(BaseModel):
    artifact_id: str
    model_version: str
    dataset_version: str
    trained_at: datetime
    training_config: TrainingConfig
    split: SplitSummary
    evaluation: EvaluationMetrics
