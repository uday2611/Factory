"""Pydantic input schemas for the Phase 1 observation formats."""

from datetime import UTC, datetime
from typing import Annotated, ClassVar, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    FiniteFloat,
    StringConstraints,
    field_validator,
    model_validator,
)


def normalize_timestamp(value: object) -> datetime:
    """Accept ISO timestamp strings, normalize explicit offsets, assume UTC if naive."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and len(value) > 10 and value[10] in ("T", " "):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("A valid ISO 8601 timestamp is required") from exc
    else:
        raise ValueError("A valid ISO 8601 timestamp is required")
    if parsed.tzinfo is not None:
        try:
            parsed = parsed.astimezone(UTC)
        except (ValueError, OverflowError) as exc:
            raise ValueError("Timestamp lies outside the supported UTC range") from exc
    return parsed.replace(tzinfo=None)


Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
Timestamp = Annotated[datetime, BeforeValidator(normalize_timestamp)]
PositiveNumber = Annotated[FiniteFloat, Field(gt=0, le=1e15)]
NonnegativeNumber = Annotated[FiniteFloat, Field(ge=0, le=1e15)]
Percentage = Annotated[FiniteFloat, Field(ge=0, le=100)]
PositiveCount = Annotated[int, Field(gt=0, le=1_000_000_000)]
NonnegativeCount = Annotated[int, Field(ge=0, le=1_000_000_000)]
StageNumber = Annotated[int, Field(ge=1, le=6)]


class InputRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def handle_missing_values(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Boolean values are not valid manufacturing field values")
        if isinstance(value, str):
            return value.strip() or None
        return value


class MaterialLotInput(InputRecord):
    lot_code: Code
    material_code: Code
    received_at: Timestamp
    received_mass_kg: PositiveNumber
    sulfur_pct: Percentage | None = None
    carbon_pct: Percentage | None = None
    hardness_hb: PositiveNumber | None = None


class MachineInput(InputRecord):
    machine_code: Code
    name: Name
    stage_number: StageNumber
    installed_at: Timestamp


class BatchInput(InputRecord):
    batch_code: Code
    lot_code: Code
    product_code: Code
    quantity: PositiveCount
    unit: Unit
    material_consumed_kg: PositiveNumber
    released_at: Timestamp
    completed_at: Timestamp | None = None

    @model_validator(mode="after")
    def check_times(self) -> Self:
        if self.completed_at is not None and self.completed_at < self.released_at:
            raise ValueError("completed_at must not precede released_at")
        return self


class RunInput(InputRecord):
    run_code: Code
    batch_code: Code
    machine_code: Code
    stage_number: StageNumber
    operation: Code
    started_at: Timestamp
    ended_at: Timestamp | None = None

    @model_validator(mode="after")
    def check_times(self) -> Self:
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at must not precede started_at")
        return self


class ReadingInput(InputRecord):
    reading_id: Code
    run_code: Code
    observed_at: Timestamp
    measured_fields: ClassVar[tuple[str, ...]]

    @model_validator(mode="after")
    def check_measurement(self) -> Self:
        if all(getattr(self, field) is None for field in self.measured_fields):
            raise ValueError("At least one measured value is required")
        return self


class FurnaceInput(ReadingInput):
    measured_fields = ("temperature_c",)
    temperature_c: FiniteFloat | None = None
    setpoint_c: FiniteFloat | None = None


class CoolingInput(ReadingInput):
    measured_fields = ("temperature_c", "cooling_rate_c_per_min", "coolant_flow_lpm")
    temperature_c: FiniteFloat | None = None
    cooling_rate_c_per_min: NonnegativeNumber | None = None
    coolant_flow_lpm: NonnegativeNumber | None = None


class MachiningInput(ReadingInput):
    measured_fields = ("vibration_rms_mm_s", "tool_wear_mm", "spindle_speed_rpm")
    vibration_rms_mm_s: NonnegativeNumber | None = None
    tool_wear_mm: NonnegativeNumber | None = None
    spindle_speed_rpm: NonnegativeNumber | None = None


class AssemblyInput(ReadingInput):
    measured_fields = ("torque_nm", "joint_gap_mm")
    torque_nm: NonnegativeNumber | None = None
    target_torque_nm: NonnegativeNumber | None = None
    joint_gap_mm: NonnegativeNumber | None = None


class MaintenanceInput(InputRecord):
    maintenance_id: Code
    machine_code: Code
    started_at: Timestamp
    completed_at: Timestamp
    maintenance_type: Code
    runs_since_previous_service: NonnegativeCount

    @model_validator(mode="after")
    def check_times(self) -> Self:
        if self.completed_at < self.started_at:
            raise ValueError("completed_at must not precede started_at")
        return self


class InspectionInput(InputRecord):
    inspection_code: Code
    run_code: Code
    batch_code: Code
    inspected_at: Timestamp
    inspected_units: PositiveCount
    defective_units: NonnegativeCount
    outcome: Literal["pass", "fail", "inconclusive"]
    average_hardness_hv: PositiveNumber | None = None
    max_dimension_error_mm: NonnegativeNumber | None = None

    @model_validator(mode="after")
    def check_outcome(self) -> Self:
        if self.defective_units > self.inspected_units:
            raise ValueError("defective_units cannot exceed inspected_units")
        if (self.outcome == "pass" and self.defective_units > 0) or (
            self.outcome == "fail" and self.defective_units == 0
        ):
            raise ValueError("Inspection outcome and defective_units disagree")
        return self


INPUT_SCHEMAS: dict[str, type[InputRecord]] = {
    "material_lots": MaterialLotInput,
    "machines": MachineInput,
    "production_batches": BatchInput,
    "production_runs": RunInput,
    "furnace_temperature_logs": FurnaceInput,
    "cooling_measurements": CoolingInput,
    "machine_vibration_wear": MachiningInput,
    "assembly_measurements": AssemblyInput,
    "maintenance_history": MaintenanceInput,
    "inspection_results": InspectionInput,
}

# Each multi-parameter sensor observation is normalized into individual scalar
# measurements that retain the same source-record foreign key.
MEASUREMENT_FIELDS: dict[str, tuple[int, dict[str, str]]] = {
    "furnace_temperature_logs": (2, {"temperature_c": "C", "setpoint_c": "C"}),
    "cooling_measurements": (
        3,
        {"temperature_c": "C", "cooling_rate_c_per_min": "C/min", "coolant_flow_lpm": "L/min"},
    ),
    "machine_vibration_wear": (
        4,
        {"vibration_rms_mm_s": "mm/s", "tool_wear_mm": "mm", "spindle_speed_rpm": "rpm"},
    ),
    "assembly_measurements": (
        5,
        {"torque_nm": "N*m", "target_torque_nm": "N*m", "joint_gap_mm": "mm"},
    ),
}
