"""Investigation creation and immutable audit retrieval endpoints."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.lineage.service import BatchNotFound
from app.ml.artifacts import ModelUnavailable
from app.rca.schemas import (
    Incident,
    InvestigationGraph,
    InvestigationRequest,
    InvestigationResponse,
)
from app.rca.service import (
    DefectRequired,
    InvestigationNotFound,
    LegacyInvestigation,
    create_investigation,
    get_investigation,
    investigation_graph,
    list_incidents,
)
from app.routes import PageNumber, PageSize, Search, SessionDep
from app.schemas import ErrorResponse, Page

router = APIRouter(prefix="/api", tags=["investigations"])
InvestigationId = Annotated[int, Path(ge=1)]
ERRORS = {
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}


@router.post(
    "/investigations",
    response_model=InvestigationResponse,
    status_code=201,
    responses={200: {"model": InvestigationResponse}, **ERRORS},
)
def investigate(request: Request, body: InvestigationRequest) -> JSONResponse:
    """Create an auditable defect investigation or return its identical existing snapshot."""
    database = request.app.state.database
    try:
        artifact = request.app.state.model_registry.active()
        with database.import_lock, database.session_factory() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            result, created = create_investigation(session, body.batch_id, artifact)
            session.commit()
    except BatchNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except DefectRequired as exc:
        raise HTTPException(409, str(exc)) from exc
    except ModelUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except OperationalError as exc:
        raise HTTPException(
            503, "Database temporarily unavailable; retry the investigation"
        ) from exc
    return JSONResponse(status_code=201 if created else 200, content=result.model_dump(mode="json"))


@router.get("/investigations/{id}", response_model=InvestigationResponse, responses=ERRORS)
def read_investigation(session: SessionDep, id: InvestigationId) -> InvestigationResponse:
    try:
        return get_investigation(session, id)
    except InvestigationNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except LegacyInvestigation as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/investigations/{id}/graph", response_model=InvestigationGraph, responses=ERRORS)
def read_graph(session: SessionDep, id: InvestigationId) -> InvestigationGraph:
    try:
        return investigation_graph(session, id)
    except InvestigationNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except LegacyInvestigation as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/incidents", response_model=Page[Incident])
def incidents(
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 50,
    search: Search = None,
    investigated: bool | None = None,
) -> Page[Incident]:
    return list_incidents(session, page, page_size, search, investigated)
