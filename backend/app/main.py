"""Application factory and health API."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.dashboard import router as dashboard_router
from app.database import Database
from app.ingestion.limits import ImportBodyLimitMiddleware
from app.lineage.routes import router as lineage_router
from app.ml.artifacts import ModelRegistry
from app.ml.routes import router as ml_router
from app.rca.routes import router as rca_router
from app.rca.workspace import router as workspace_router
from app.reporting import router as reporting_router
from app.routes import router
from app.schemas import ErrorResponse, HealthResponse

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        logging.basicConfig(level=config.log_level)
        database = Database(config.database_url)
        try:
            database.initialize()
            application.state.database = database
            yield
        finally:
            database.close()

    application = FastAPI(
        title="FactoryTrace AI",
        description="Team Nova · HACKDAY 2.0 · IND06",
        version="0.10.0",
        lifespan=lifespan,
    )
    application.state.settings = config
    application.state.model_registry = ModelRegistry(config.model_dir)
    application.add_middleware(ImportBodyLimitMiddleware, max_bytes=config.import_max_request_bytes)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Accept", "Content-Type"],
    )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled application error", exc_info=exc)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    @application.get(
        "/api/health",
        response_model=HealthResponse,
        responses={
            503: {"model": HealthResponse, "description": "Database unavailable"},
            500: {"model": ErrorResponse},
        },
        tags=["system"],
    )
    def health(request: Request) -> HealthResponse | JSONResponse:
        try:
            request.app.state.database.check_connection()
        except SQLAlchemyError:
            logger.exception("Database health probe failed")
            return JSONResponse(
                status_code=503,
                content=HealthResponse(
                    status="degraded", service="factorytrace-ai", database="unavailable"
                ).model_dump(),
            )
        return HealthResponse(status="ok", service="factorytrace-ai", database="connected")

    application.include_router(router)
    application.include_router(lineage_router)
    application.include_router(ml_router)
    application.include_router(rca_router)
    application.include_router(workspace_router)
    application.include_router(reporting_router)
    application.include_router(dashboard_router)
    return application


app = create_app()
