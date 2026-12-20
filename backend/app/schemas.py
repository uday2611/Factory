"""Public API response contracts."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field


def utc_datetime(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


UtcDateTime = Annotated[datetime, BeforeValidator(utc_datetime)]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: Literal["factorytrace-ai"]
    database: Literal["connected", "unavailable"]


class ErrorResponse(BaseModel):
    detail: str


class ImportIssue(BaseModel):
    file: str
    table: str | None = None
    row: int | None = None
    field: str | None = None
    code: str
    message: str


class TableImportCounts(BaseModel):
    received: int = 0
    inserted: int = 0
    duplicates: int = 0
    invalid: int = 0


class ImportResponse(BaseModel):
    status: Literal["imported", "rejected"]
    received: int
    inserted: int
    duplicates: int
    invalid: int
    tables: dict[str, TableImportCounts]
    errors: list[ImportIssue] = Field(default_factory=list)
    errors_truncated: bool = False


class DataStatus(BaseModel):
    has_data: bool
    counts: dict[str, int]
    observations: dict[str, int]
    last_imported_at: UtcDateTime | None
    passed_inspections: int
    failed_inspections: int
    inspected_units: int
    defective_units: int


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int
    total_pages: int


class StageResponse(BaseModel):
    id: int
    operation: str
    name: str
    machine_count: int
    process_event_count: int


class MachineResponse(BaseModel):
    id: int
    machine_code: str
    name: str
    stage_id: int | None
    stage_name: str | None
    installed_at: UtcDateTime | None
    maintenance_count: int
    last_maintenance_at: UtcDateTime | None


class MaterialResponse(BaseModel):
    id: int
    lot_code: str
    material_code: str
    received_at: UtcDateTime | None
    received_mass_kg: float | None
    sulfur_pct: float | None
    carbon_pct: float | None
    hardness_hb: float | None
    source_record_id: int


class BatchResponse(BaseModel):
    id: int
    batch_code: str
    product_code: str
    quantity: float
    unit: str
    lot_code: str | None
    material_consumed_kg: float | None
    released_at: UtcDateTime | None
    completed_at: UtcDateTime | None
    inspection_outcome: Literal["pass", "fail", "inconclusive"] | None


class SensorResponse(BaseModel):
    id: int
    parameter: str
    value: float
    unit: str
    observed_at: UtcDateTime
    source_record_id: int


class ProcessEventResponse(BaseModel):
    id: int
    run_code: str
    stage_id: int | None
    operation: str
    machine_code: str
    started_at: UtcDateTime
    ended_at: UtcDateTime | None
    source_record_id: int
    measurements: list[SensorResponse]


class InspectionResponse(BaseModel):
    id: int
    inspection_code: str
    batch_id: int
    batch_code: str
    run_code: str | None
    inspected_at: UtcDateTime
    outcome: Literal["pass", "fail", "inconclusive"]
    inspected_units: int | None
    defective_units: int | None
    average_hardness_hv: float | None
    max_dimension_error_mm: float | None
    source_record_id: int


class BatchDetail(BatchResponse):
    source_record_id: int
    material_lot: MaterialResponse | None
    process_events: list[ProcessEventResponse]
    inspections: list[InspectionResponse]
