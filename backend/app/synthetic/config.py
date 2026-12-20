"""Validated configuration for the synthetic factory simulation."""

from datetime import UTC, datetime
from enum import StrEnum
from math import isclose

from pydantic import BaseModel, ConfigDict, Field, field_validator

GENERATOR_VERSION = "1.0.0"


class Scenario(StrEnum):
    NORMAL = "normal"
    FURNACE = "A"
    COOLING = "B"
    WEAR = "C"
    MATERIAL = "D"
    ASSEMBLY = "E"
    MULTIPLE = "F"
    NEGATIVE_CONTROL = "negative_control"


def default_weights() -> dict[Scenario, float]:
    return {
        Scenario.NORMAL: 0.60,
        Scenario.FURNACE: 0.05,
        Scenario.COOLING: 0.05,
        Scenario.WEAR: 0.05,
        Scenario.MATERIAL: 0.05,
        Scenario.ASSEMBLY: 0.05,
        Scenario.MULTIPLE: 0.05,
        Scenario.NEGATIVE_CONTROL: 0.10,
    }


class GeneratorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    batch_count: int = Field(default=2400, ge=1, le=100_000)
    start_at: datetime = datetime(2025, 1, 1, 6, tzinfo=UTC)
    arrival_interval_minutes: int = Field(default=30, ge=1, le=1440)
    batches_per_lot: int = Field(default=4, ge=1, le=50)
    samples_per_stage: int = Field(default=4, ge=3, le=20)
    maintenance_every_runs: int = Field(default=30, ge=1, le=1000)
    maintenance_duration_minutes: int = Field(default=45, ge=1, le=480)
    sensor_noise_scale: float = Field(default=1.0, ge=0, le=3)
    scenario_weights: dict[Scenario, float] = Field(default_factory=default_weights)

    @field_validator("start_at")
    @classmethod
    def normalize_start(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("start_at must include a UTC offset")
        return value.astimezone(UTC).replace(microsecond=0)

    @field_validator("scenario_weights")
    @classmethod
    def validate_weights(cls, value: dict[Scenario, float]) -> dict[Scenario, float]:
        if set(value) != set(Scenario):
            raise ValueError("scenario_weights must contain normal, A-F, and negative_control")
        if any(not 0 <= weight <= 1 for weight in value.values()):
            raise ValueError("each scenario weight must be finite and within [0, 1]")
        if not isclose(sum(value.values()), 1.0, rel_tol=0, abs_tol=1e-9):
            raise ValueError("scenario weights must sum to 1")
        # Canonical order keeps allocation independent of JSON object ordering.
        return {scenario: value[scenario] for scenario in Scenario}
