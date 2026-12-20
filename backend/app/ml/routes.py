"""Read-only anomaly, risk, and evaluation APIs."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request

from app.ingestion.contracts import normalize_timestamp
from app.ml.artifacts import ModelUnavailable
from app.ml.inference import BatchNotFound, NotReady, anomaly_results, defect_risk, find_snapshot
from app.ml.schemas import AnomalyResponse, DefectRiskResponse, EvaluationResponse
from app.routes import SessionDep
from app.schemas import ErrorResponse

router = APIRouter(prefix="/api", tags=["machine-learning"])
BatchPath = Annotated[str, Path(min_length=1, max_length=100)]
ERRORS = {
    404: {"model": ErrorResponse, "description": "Production batch not found"},
    409: {"model": ErrorResponse, "description": "Production features not ready"},
    503: {"model": ErrorResponse, "description": "No compatible trained artifact"},
}


def active_model(request: Request):
    try:
        return request.app.state.model_registry.active()
    except ModelUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


def snapshot_at(session, batch_id: str, as_of: datetime | None):
    try:
        cutoff = normalize_timestamp(as_of) if as_of is not None else None
        return find_snapshot(session, batch_id, cutoff)
    except BatchNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except NotReady as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/anomalies/{batch_id}", response_model=AnomalyResponse, responses=ERRORS)
def get_anomalies(
    request: Request, session: SessionDep, batch_id: BatchPath, as_of: datetime | None = None
) -> AnomalyResponse:
    """Report stage-level range deviations and Isolation Forest scores."""
    snapshot = snapshot_at(session, batch_id, as_of)
    return anomaly_results(snapshot, active_model(request).models)


@router.get("/defect-risk/{batch_id}", response_model=DefectRiskResponse, responses=ERRORS)
def get_defect_risk(
    request: Request, session: SessionDep, batch_id: BatchPath, as_of: datetime | None = None
) -> DefectRiskResponse:
    """Predict observed nonconformance risk using the first completed pre-inspection chain."""
    snapshot = snapshot_at(session, batch_id, as_of)
    try:
        return defect_risk(snapshot, active_model(request).models)
    except NotReady as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/evaluation/metrics", response_model=EvaluationResponse, responses={503: ERRORS[503]})
def get_evaluation(request: Request) -> EvaluationResponse:
    """Return measured held-out evaluation for the active immutable model bundle."""
    artifact = active_model(request)
    metadata = artifact.metadata
    return EvaluationResponse(
        artifact_id=metadata["artifact_id"],
        model_version=metadata["model_version"],
        dataset_version=metadata["dataset_version"],
        trained_at=metadata["trained_at"],
        training_config=metadata["training_config"],
        split=metadata["split"],
        evaluation=artifact.evaluation,
    )
