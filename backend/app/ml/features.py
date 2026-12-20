"""Extract only completed, pre-inspection observations from persisted records."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from math import isfinite

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import MaterialLot, ProcessReading, ProductionBatch, ProductionRun

FEATURE_SCHEMA_VERSION = "1.0.0"
STAGE_NAMES = {
    1: "Raw material reception",
    2: "Furnace and heat treatment",
    3: "Controlled cooling",
    4: "CNC machining",
    5: "Assembly",
}

# The feature allowlist doubles as the persisted feature schema.
STAGE_FEATURES = {
    1: {
        "material_sulfur_pct": "Measured input lot sulfur (mass %)",
        "material_carbon_pct": "Measured input lot carbon (mass %)",
        "material_hardness_hb": "Measured incoming Brinell hardness",
    },
    2: {
        "furnace_temperature_median_c": "Median measured furnace temperature (°C)",
        "furnace_setpoint_median_c": "Median recorded temperature target (°C)",
        "furnace_offset_median_c": "Median signed temperature offset (°C)",
        "furnace_abs_offset_median_c": "Median absolute temperature offset (°C)",
        "furnace_abs_offset_max_c": "Largest absolute temperature offset (°C)",
        "furnace_offset_std_c": "Temperature offset variability (°C)",
        "furnace_outlier_fraction": "Fraction of offsets exceeding 12°C",
    },
    3: {
        "cooling_rate_median": "Median measured cooling rate (°C/min)",
        "cooling_abs_offset_max": "Largest absolute rate offset from 9°C/min",
        "cooling_rate_std": "Cooling rate variability (°C/min)",
        "cooling_outlier_fraction": "Fraction of rate offsets exceeding 1.5°C/min",
        "cooling_flow_median": "Median coolant flow (L/min)",
        "cooling_temperature_median": "Median cooling temperature (°C)",
        "cooling_temperature_slope": "Temperature-based cooling rate (°C/min)",
    },
    4: {
        "machining_wear_median_mm": "Median measured tool wear (mm)",
        "machining_wear_max_mm": "Peak measured tool wear (mm)",
        "machining_wear_std_mm": "Tool wear variability (mm)",
        "machining_wear_outlier_fraction": "Fraction of wear readings above 0.18 mm",
        "machining_vibration_median": "Median vibration (mm/s RMS)",
        "machining_vibration_max": "Peak vibration (mm/s RMS)",
        "machining_spindle_median": "Median spindle speed (rpm)",
    },
    5: {
        "assembly_torque_median": "Median measured joint torque (N·m)",
        "assembly_target_median": "Median recorded torque target (N·m)",
        "assembly_offset_median": "Median signed torque offset (N·m)",
        "assembly_abs_offset_median": "Median absolute torque offset (N·m)",
        "assembly_abs_offset_max": "Largest absolute torque offset (N·m)",
        "assembly_offset_std": "Torque offset variability (N·m)",
        "assembly_outlier_fraction": "Fraction of offsets exceeding 1.5 N·m",
        "assembly_gap_median_mm": "Median joint gap (mm)",
    },
}
SUPERVISED_FEATURES = (
    "batch_quantity",
    *(feature for fields in STAGE_FEATURES.values() for feature in fields),
)
FEATURE_DESCRIPTIONS = {
    "batch_quantity": "Order quantity before inspection",
    **{key: value for fields in STAGE_FEATURES.values() for key, value in fields.items()},
}

PARAMETERS = {
    2: {"temperature_c": "C", "setpoint_c": "C"},
    3: {"temperature_c": "C", "cooling_rate_c_per_min": "C/min", "coolant_flow_lpm": "L/min"},
    4: {"tool_wear_mm": "mm", "vibration_rms_mm_s": "mm/s", "spindle_speed_rpm": "rpm"},
    5: {"torque_nm": "N*m", "target_torque_nm": "N*m", "joint_gap_mm": "mm"},
}

Value = float | None


@dataclass(frozen=True)
class StageFeatures:
    stage_id: int
    run_id: int
    completed_at: datetime
    values: dict[str, Value]
    source_record_ids: tuple[int, ...]

    @property
    def has_observations(self) -> bool:
        return any(value is not None for value in self.values.values())


@dataclass(frozen=True)
class BatchFeatures:
    batch_id: int
    batch_code: str
    lot_code: str | None
    quantity: float
    stages: dict[int, StageFeatures]

    @property
    def prediction_at(self) -> datetime | None:
        return self.stages[max(self.stages)].completed_at if self.stages else None

    @property
    def ready(self) -> bool:
        return set(self.stages) == set(STAGE_FEATURES) and all(
            stage.has_observations for stage in self.stages.values()
        )

    def vector(self) -> dict[str, Value]:
        values: dict[str, Value] = dict.fromkeys(SUPERVISED_FEATURES)
        values["batch_quantity"] = self.quantity
        for stage in self.stages.values():
            values.update(stage.values)
        return values


def finite(value: float | None) -> Value:
    return float(value) if value is not None and isfinite(value) else None


def statistic(values: list[float], operation) -> Value:
    return float(operation(values)) if values else None


def offset_stats(offsets: list[float], tolerance: float) -> tuple[Value, ...]:
    absolute = [abs(value) for value in offsets]
    return (
        statistic(offsets, np.median),
        statistic(absolute, np.median),
        statistic(absolute, max),
        statistic(offsets, np.std),
        statistic([float(value > tolerance) for value in absolute], np.mean),
    )


def sensor_features(stage_id: int, readings: list) -> dict[str, Value]:
    values: dict[str, list[float]] = defaultdict(list)
    observations: dict[tuple[int, datetime], dict[str, float]] = defaultdict(dict)
    temperatures: list[tuple[datetime, float]] = []
    for row in readings:
        if PARAMETERS[stage_id].get(row.parameter) != row.unit or finite(row.value) is None:
            continue
        values[row.parameter].append(float(row.value))
        observations[(row.source_record_id, row.observed_at)][row.parameter] = row.value
        if row.parameter == "temperature_c":
            temperatures.append((row.observed_at, row.value))

    def median(parameter: str) -> Value:
        return statistic(values[parameter], np.median)

    def peak(parameter: str) -> Value:
        return statistic(values[parameter], max)

    def std(parameter: str) -> Value:
        return statistic(values[parameter], np.std)

    def paired_offsets(measurement: str, target: str, tolerance: float) -> tuple[Value, ...]:
        offsets = [
            row[measurement] - row[target]
            for row in observations.values()
            if measurement in row and target in row
        ]
        return offset_stats(offsets, tolerance)

    if stage_id == 2:
        statistics = paired_offsets("temperature_c", "setpoint_c", 12.0)
        result = (median("temperature_c"), median("setpoint_c"), *statistics)
    elif stage_id == 3:
        offsets = [abs(value - 9.0) for value in values["cooling_rate_c_per_min"]]
        temperatures.sort()
        slope = None
        if len(temperatures) >= 2:
            elapsed = (temperatures[-1][0] - temperatures[0][0]).total_seconds() / 60
            if elapsed > 0:
                slope = (temperatures[0][1] - temperatures[-1][1]) / elapsed
        result = (
            median("cooling_rate_c_per_min"),
            statistic(offsets, max),
            std("cooling_rate_c_per_min"),
            statistic([float(value > 1.5) for value in offsets], np.mean),
            median("coolant_flow_lpm"),
            median("temperature_c"),
            slope,
        )
    elif stage_id == 4:
        result = (
            median("tool_wear_mm"),
            peak("tool_wear_mm"),
            std("tool_wear_mm"),
            statistic([float(value > 0.18) for value in values["tool_wear_mm"]], np.mean),
            median("vibration_rms_mm_s"),
            peak("vibration_rms_mm_s"),
            median("spindle_speed_rpm"),
        )
    else:
        statistics = paired_offsets("torque_nm", "target_torque_nm", 1.5)
        result = (
            median("torque_nm"),
            median("target_torque_nm"),
            *statistics,
            median("joint_gap_mm"),
        )
    return dict(zip(STAGE_FEATURES[stage_id], result, strict=True))


def extract_features(
    session: Session,
    batch_id: int | None = None,
    as_of: datetime | None = None,
) -> list[BatchFeatures]:
    """Select the first consecutive completed stage 1-5 chain for each batch.

    This query never accesses inspection results, defects, ground truth, batch
    completion time, future runs, or timestamps as predictive variables.
    """
    batch_statement = select(
        ProductionBatch.id,
        ProductionBatch.batch_code,
        ProductionBatch.quantity,
        ProductionBatch.released_at,
        ProductionBatch.material_lot_id,
    )
    run_statement = select(
        ProductionRun.id,
        ProductionRun.batch_id,
        ProductionRun.stage_id,
        ProductionRun.started_at,
        ProductionRun.ended_at,
        ProductionRun.source_record_id,
    ).where(
        ProductionRun.stage_id.in_(STAGE_FEATURES),
        ProductionRun.ended_at.is_not(None),
        ProductionRun.batch_id.is_not(None),
    )
    if batch_id is not None:
        batch_statement = batch_statement.where(ProductionBatch.id == batch_id)
        run_statement = run_statement.where(ProductionRun.batch_id == batch_id)
    if as_of is not None:
        run_statement = run_statement.where(ProductionRun.ended_at <= as_of)
    batches = session.execute(batch_statement.order_by(ProductionBatch.id)).all()
    inspection_starts = select(
        ProductionRun.batch_id,
        func.min(ProductionRun.started_at),
    ).where(ProductionRun.stage_id == 6, ProductionRun.batch_id.is_not(None))
    if batch_id is not None:
        inspection_starts = inspection_starts.where(ProductionRun.batch_id == batch_id)
    first_inspection_start = dict(
        session.execute(
            inspection_starts.group_by(ProductionRun.batch_id),
        ).all()
    )
    lots = {
        row.id: row
        for row in session.execute(
            select(
                MaterialLot.id,
                MaterialLot.lot_code,
                MaterialLot.received_at,
                MaterialLot.sulfur_pct,
                MaterialLot.carbon_pct,
                MaterialLot.hardness_hb,
                MaterialLot.source_record_id,
            )
        )
    }
    runs_by_batch: dict[int, dict[int, list]] = defaultdict(lambda: defaultdict(list))
    for row in session.execute(run_statement.order_by(ProductionRun.started_at, ProductionRun.id)):
        runs_by_batch[row.batch_id][row.stage_id].append(row)

    selected: dict[int, list] = {}
    sensor_runs = {}
    for batch in batches:
        previous_end = batch.released_at
        chain = []
        for stage_id in STAGE_FEATURES:
            candidates = [
                run
                for run in runs_by_batch[batch.id][stage_id]
                if (previous_end is None or run.started_at >= previous_end)
                and run.ended_at >= run.started_at
                and (
                    batch.id not in first_inspection_start
                    or run.ended_at <= first_inspection_start[batch.id]
                )
            ]
            if not candidates:
                break
            run = min(candidates, key=lambda row: (row.ended_at, row.started_at, row.id))
            chain.append(run)
            previous_end = run.ended_at
            if stage_id in PARAMETERS:
                sensor_runs[run.id] = run
        selected[batch.id] = chain

    readings_by_run: dict[int, list] = defaultdict(list)
    # Chunk IN clauses to support both SQLite's legacy and modern variable limits.
    run_ids = list(sensor_runs)
    for offset in range(0, len(run_ids), 500):
        for row in session.execute(
            select(
                ProcessReading.run_id,
                ProcessReading.parameter,
                ProcessReading.value,
                ProcessReading.unit,
                ProcessReading.observed_at,
                ProcessReading.source_record_id,
            )
            .where(ProcessReading.run_id.in_(run_ids[offset : offset + 500]))
            .order_by(ProcessReading.observed_at, ProcessReading.id)
        ):
            run = sensor_runs[row.run_id]
            if (
                run.started_at <= row.observed_at <= run.ended_at
                and PARAMETERS[run.stage_id].get(row.parameter) == row.unit
                and finite(row.value) is not None
            ):
                readings_by_run[run.id].append(row)
    snapshots = []
    for batch in batches:
        stages = {}
        lot = lots.get(batch.material_lot_id)
        for run in selected[batch.id]:
            sources = {run.source_record_id}
            if run.stage_id == 1:
                values = dict.fromkeys(STAGE_FEATURES[1])
                if lot and lot.received_at is not None and lot.received_at <= run.started_at:
                    values = {
                        "material_sulfur_pct": finite(lot.sulfur_pct),
                        "material_carbon_pct": finite(lot.carbon_pct),
                        "material_hardness_hb": finite(lot.hardness_hb),
                    }
                    sources.add(lot.source_record_id)
            else:
                records = readings_by_run[run.id]
                values = sensor_features(run.stage_id, records)
                sources.update(row.source_record_id for row in records)
            stages[run.stage_id] = StageFeatures(
                run.stage_id,
                run.id,
                run.ended_at,
                values,
                tuple(sorted(sources)),
            )
        snapshots.append(
            BatchFeatures(
                batch.id,
                batch.batch_code,
                lot.lot_code if lot else None,
                float(batch.quantity),
                stages,
            )
        )
    return snapshots
