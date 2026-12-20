"""Manufacturing data API endpoints and upload entry points."""

import csv
import io
import json
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from app import queries
from app.ingestion.contracts import INPUT_SCHEMAS, normalize_timestamp
from app.ingestion.parsing import MAX_FILES, ImportFile
from app.ingestion.service import import_files
from app.schemas import (
    BatchDetail,
    BatchResponse,
    DataStatus,
    ErrorResponse,
    ImportResponse,
    InspectionResponse,
    MachineResponse,
    Page,
    StageResponse,
)

router = APIRouter(prefix="/api")
PageNumber = Annotated[int, Query(ge=1, le=1_000_000)]
PageSize = Annotated[int, Query(ge=1, le=200)]
Search = Annotated[str | None, Query(min_length=1, max_length=100)]
CodeFilter = Annotated[str | None, Query(min_length=1, max_length=100)]
Outcome = Literal["pass", "fail", "inconclusive"]
IMPORT_RESPONSES = {
    409: {"model": ImportResponse, "description": "Duplicate conflict or integrity violation"},
    413: {"model": ImportResponse | ErrorResponse, "description": "Upload limit exceeded"},
    422: {"model": ImportResponse | ErrorResponse, "description": "Invalid import"},
    503: {"model": ErrorResponse, "description": "Database temporarily unavailable"},
}


def get_session(request: Request) -> Iterator[Session]:
    database = request.app.state.database
    with database.read_lock(), database.session_factory() as session:
        # SQLite's legacy driver does not begin a transaction for SELECT alone.
        # Hold a consistent read snapshot for these multi-query response models.
        session.execute(text("BEGIN"))
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def import_response(database, settings, files: list[ImportFile]) -> JSONResponse:
    try:
        response, status = import_files(database, settings, files)
    except OperationalError as exc:
        raise HTTPException(503, "Database temporarily unavailable; retry the import") from exc
    return JSONResponse(status_code=status, content=response.model_dump(mode="json"))


@router.post(
    "/demo/load",
    response_model=ImportResponse,
    responses={
        **IMPORT_RESPONSES,
        404: {"model": ErrorResponse, "description": "Demo files unavailable"},
    },
    tags=["data"],
)
def load_demo(request: Request) -> JSONResponse:
    """Import the configured bundled Phase 1 observations in one transaction."""
    settings = request.app.state.settings
    files = []
    total = 0
    for table in INPUT_SCHEMAS:
        path = settings.demo_data_dir / f"{table}.json"
        try:
            with path.open("rb") as handle:
                content = handle.read(settings.import_max_file_bytes + 1)
        except OSError as exc:
            raise HTTPException(404, "Configured demo observation files are unavailable") from exc
        total += len(content)
        if (
            len(content) > settings.import_max_file_bytes
            or total > settings.import_max_request_bytes
        ):
            raise HTTPException(413, "Demo dataset exceeds configured import limits")
        files.append(ImportFile(path.name, content))
    return import_response(request.app.state.database, settings, files)


@router.post(
    "/data/import",
    response_model=ImportResponse,
    responses=IMPORT_RESPONSES,
    tags=["data"],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["files"],
                        "properties": {
                            "files": {
                                "type": "array",
                                "maxItems": MAX_FILES,
                                "items": {"type": "string", "format": "binary"},
                            },
                        },
                    },
                }
            },
        }
    },
)
async def upload_data(request: Request) -> JSONResponse:
    """Upload one or more Phase 1 CSV/JSON observation files by table filename."""
    settings = request.app.state.settings
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise HTTPException(422, "Use multipart/form-data with one or more files")
    files = []
    async with request.form(max_files=MAX_FILES, max_fields=0) as form:
        uploads = form.getlist("files")
        if (
            not uploads
            or len(form.multi_items()) != len(uploads)
            or not all(isinstance(upload, UploadFile) for upload in uploads)
        ):
            raise HTTPException(422, "Provide observation files using the files form field")
        for upload in uploads:
            content = await upload.read(settings.import_max_file_bytes + 1)
            files.append(ImportFile(upload.filename or "", content))
    return await run_in_threadpool(import_response, request.app.state.database, settings, files)


@router.get("/data/status", response_model=DataStatus, tags=["data"])
def get_status(session: SessionDep) -> DataStatus:
    return queries.data_status(session)


@router.get("/data/templates", tags=["data"])
def list_templates() -> list[dict]:
    return [
        {
            "table": name,
            "fields": list(schema.model_fields),
            "required": [
                field for field, info in schema.model_fields.items() if info.is_required()
            ],
        }
        for name, schema in INPUT_SCHEMAS.items()
    ]


@router.get("/data/templates/{table}", tags=["data"])
def download_template(
    request: Request, table: str, format: Literal["csv", "json"] = "csv"
) -> Response:
    schema = INPUT_SCHEMAS.get(table)
    if schema is None:
        raise HTTPException(404, "Unknown observation template")
    if format == "csv":
        buffer = io.StringIO()
        csv.writer(buffer).writerow(schema.model_fields)
        content = buffer.getvalue()
        media_type = "text/csv"
    else:
        # A single actual synthetic record demonstrates the JSON array contract.
        # Its foreign keys may require related observation files when importing.
        settings = request.app.state.settings
        try:
            with (settings.demo_data_dir / f"{table}.json").open("rb") as handle:
                raw = handle.read(settings.import_max_file_bytes + 1)
            if len(raw) > settings.import_max_file_bytes:
                raise ValueError("Demo file exceeds configured size limit")
            records = json.loads(raw)
            if not isinstance(records, list) or not records:
                raise ValueError("No template sample is available")
            sample = schema.model_validate(records[0])
        except (OSError, ValueError) as exc:
            raise HTTPException(404, "Synthetic JSON sample unavailable") from exc
        content = json.dumps([sample.model_dump(mode="json")], indent=2) + "\n"
        media_type = "application/json"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{table}.{format}"'},
    )


@router.get("/batches", response_model=Page[BatchResponse], tags=["batches"])
def get_batches(
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 50,
    search: Search = None,
    lot_code: CodeFilter = None,
    product_code: CodeFilter = None,
    outcome: Literal["pass", "fail", "inconclusive", "uninspected"] | None = None,
    released_from: datetime | None = None,
    released_to: datetime | None = None,
) -> Page[BatchResponse]:
    start = normalize_timestamp(released_from) if released_from else None
    end = normalize_timestamp(released_to) if released_to else None
    if start is not None and end is not None and start > end:
        raise HTTPException(422, "released_from must not exceed released_to")
    return queries.list_batches(
        session, page, page_size, search, lot_code, product_code, outcome, start, end
    )


@router.get(
    "/batches/{batch_id}",
    response_model=BatchDetail,
    responses={404: {"model": ErrorResponse}},
    tags=["batches"],
)
def get_batch(
    session: SessionDep, batch_id: Annotated[str, Path(min_length=1, max_length=100)]
) -> BatchDetail:
    result = queries.batch_detail(session, batch_id)
    if result is None:
        raise HTTPException(404, "Production batch not found")
    return result


@router.get("/factory/stages", response_model=Page[StageResponse], tags=["factory"])
def get_stages(
    session: SessionDep, page: PageNumber = 1, page_size: PageSize = 50, search: Search = None
) -> Page[StageResponse]:
    return queries.list_stages(session, page, page_size, search)


@router.get("/machines", response_model=Page[MachineResponse], tags=["factory"])
def get_machines(
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 50,
    search: Search = None,
    stage_id: Annotated[int | None, Query(ge=1, le=6)] = None,
) -> Page[MachineResponse]:
    return queries.list_machines(session, page, page_size, search, stage_id)


@router.get("/inspections", response_model=Page[InspectionResponse], tags=["quality"])
def get_inspections(
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 50,
    search: Search = None,
    batch_id: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    batch_code: CodeFilter = None,
    outcome: Outcome | None = None,
) -> Page[InspectionResponse]:
    return queries.list_inspections(session, page, page_size, search, batch_id, batch_code, outcome)
