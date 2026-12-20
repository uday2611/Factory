"""Read-only REST endpoints for temporal manufacturing lineage."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query

from app.lineage import service
from app.lineage.schemas import (
    Direction,
    ExplorationResponse,
    LineageResponse,
    RelatedBatchesResponse,
)
from app.routes import PageNumber, PageSize, SessionDep
from app.schemas import ErrorResponse

router = APIRouter(prefix="/api", tags=["lineage"])
BatchPath = Annotated[str, Path(min_length=1, max_length=100)]
MaxNodes = Annotated[int, Query(ge=1, le=1000)]
WindowMinutes = Annotated[int, Query(ge=0, le=10080)]
ERRORS = {
    404: {"model": ErrorResponse, "description": "Batch or graph node not found"},
    422: {"description": "Invalid query or investigation cutoff"},
}


@router.get("/lineage/{batch_id}", response_model=LineageResponse, responses=ERRORS)
def get_lineage(
    session: SessionDep,
    batch_id: BatchPath,
    direction: Direction = "backward",
    as_of: datetime | None = None,
    max_nodes: MaxNodes = 300,
    related_limit: Annotated[int, Query(ge=1, le=50)] = 15,
    window_minutes: WindowMinutes = 60,
) -> LineageResponse:
    """Return a focused production trace and optionally shared-resource context."""
    try:
        return service.lineage(
            session, batch_id, as_of, direction, max_nodes, related_limit, window_minutes
        )
    except service.BatchNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/graph/explore", response_model=ExplorationResponse, responses=ERRORS)
def explore_graph(
    session: SessionDep,
    batch_id: Annotated[str, Query(min_length=1, max_length=100)],
    node_id: Annotated[str, Query(min_length=1, max_length=100)],
    as_of: datetime | None = None,
    depth: Annotated[int, Query(ge=0, le=4)] = 1,
    max_nodes: MaxNodes = 100,
) -> ExplorationResponse:
    """Expand a node's bounded neighborhood at the same defect investigation cutoff."""
    try:
        return service.explore(session, batch_id, node_id, as_of, depth, max_nodes)
    except (service.BatchNotFound, service.NodeNotFound) as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/batches/{batch_id}/related", response_model=RelatedBatchesResponse, responses=ERRORS)
def get_related(
    session: SessionDep,
    batch_id: BatchPath,
    as_of: datetime | None = None,
    window_minutes: WindowMinutes = 60,
    page: PageNumber = 1,
    page_size: PageSize = 50,
) -> RelatedBatchesResponse:
    """Find batches linked by observed resources, event windows, or explicit production flow."""
    try:
        return service.related_page(session, batch_id, as_of, window_minutes, page, page_size)
    except service.BatchNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
