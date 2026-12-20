"""Public investigation, incident, and audit contracts."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from app.lineage.schemas import LineageResponse, SourceEvidence
from app.schemas import UtcDateTime


class InvestigationRequest(BaseModel):
    batch_id: Annotated[str, Field(min_length=1, max_length=100)]

    @field_validator("batch_id", mode="before")
    @classmethod
    def validate_identifier(cls, value: str | int) -> str:
        if type(value) not in (str, int) or not str(value).strip() or len(str(value)) > 100:
            raise ValueError("Provide a valid batch ID or batch code")
        return str(value)


class ScoreContribution(BaseModel):
    component: str
    value: float
    weight: float
    weighted_contribution: float
    explanation: str


class EvidenceItem(BaseModel):
    kind: str
    summary: str
    source_record_ids: list[int]
    related_batch_ids: list[int] = Field(default_factory=list)
    observed_at: UtcDateTime | None = None


class CohortMember(BaseModel):
    batch_id: int
    inspection_id: int
    inspected_at: UtcDateTime
    defective: bool
    persistent_deviation: bool | None
    source_record_ids: list[int]


class AssociationAudit(BaseModel):
    cohort: str
    comparison_cohort: str
    members: list[CohortMember]
    comparison_members: list[CohortMember]
    exposed_failures: int
    comparison_failures: int
    exposed_rate: float | None
    comparison_rate: float | None
    reliability: float
    value: float


class CandidateUncertainty(BaseModel):
    level: Literal["moderate", "high"]
    reasons: list[str]
    evidence_coverage: float


class CandidateResult(BaseModel):
    candidate_key: str
    name: str
    stage_id: int
    stage_name: str
    process_event_id: int
    origin_batch_id: int
    rank: int
    score: float
    actionable: bool
    explanation: str
    score_contributions: list[ScoreContribution]
    supporting_evidence: list[EvidenceItem]
    conflicting_evidence: list[EvidenceItem]
    contextual_evidence: list[EvidenceItem]
    source_record_ids: list[int]
    related_batch_ids: list[int]
    uncertainty: CandidateUncertainty
    verification_procedure: str
    observed_features: dict[str, float | None]
    signal_audit: dict[str, float | bool | None]
    association_audits: list[AssociationAudit]


class ModelContext(BaseModel):
    artifact_id: str
    artifact_sha256: str
    model_version: str
    dataset_version: str
    training_boundary: UtcDateTime
    eligible_at_cutoff: bool
    defect_risk: float | None
    stage_anomaly_scores: dict[int, float]


class InvestigationAnalysis(BaseModel):
    batch_id: int
    batch_code: str
    inspection_id: int
    cutoff_at: UtcDateTime
    defect_id: int | None
    method_version: str
    score_kind: Literal["relative evidence support"]
    decision: Literal["candidates_ranked", "insufficient_evidence"]
    model_context: ModelContext
    candidates: list[CandidateResult]
    scoring_configuration: dict
    limitations: list[str]


class InvestigationResponse(InvestigationAnalysis):
    id: int
    created_at: UtcDateTime
    fingerprint: str
    evidence: list[SourceEvidence]


class InvestigationGraph(BaseModel):
    investigation_id: int
    fingerprint: str
    graph: LineageResponse


class Incident(BaseModel):
    defect_id: int
    defect_code: str
    defect_type: str
    affected_units: int
    batch_id: int
    batch_code: str
    inspection_id: int
    inspected_at: UtcDateTime
    latest_investigation_id: int | None
