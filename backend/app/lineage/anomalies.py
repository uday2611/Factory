"""Transparent threshold flags on persisted sensor measurements.

These observation-level flags provide graph evidence for lineage exploration.
They use the documented synthetic process targets and tolerances.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SensorRule:
    stage_id: int
    unit: str
    rule_id: str
    tolerance: float
    target_parameter: str | None = None
    nominal_target: float | None = None


RULES = {
    "temperature_c": SensorRule(2, "C", "furnace_setpoint_deviation", 12, "setpoint_c"),
    "cooling_rate_c_per_min": SensorRule(
        3, "C/min", "cooling_rate_deviation", 1.5, nominal_target=9.0
    ),
    "tool_wear_mm": SensorRule(4, "mm", "tool_wear_high", 0.18),
    "vibration_rms_mm_s": SensorRule(4, "mm/s", "vibration_high", 2.35),
    "torque_nm": SensorRule(5, "N*m", "assembly_torque_deviation", 1.5, "target_torque_nm"),
}
TARGET_PARAMETERS = {"setpoint_c", "target_torque_nm"}


def evaluate_reading(
    parameter: str,
    value: float,
    unit: str,
    stage_id: int | None,
    targets: dict[str, tuple[float, str]],
) -> dict | None:
    rule = RULES.get(parameter)
    if rule is None or rule.stage_id != stage_id or rule.unit != unit:
        return None
    reference = rule.nominal_target
    if rule.target_parameter is not None:
        target = targets.get(rule.target_parameter)
        if target is None or target[1] != unit:
            return None
        reference = target[0]
    if reference is not None:
        deviation = abs(value - reference)
        if deviation <= rule.tolerance:
            return None
        comparison = "absolute_deviation"
    else:
        if value <= rule.tolerance:
            return None
        deviation = value - rule.tolerance
        comparison = "upper_limit"
    return {
        "parameter": parameter,
        "value": value,
        "unit": unit,
        "rule_id": rule.rule_id,
        "reference": reference,
        "threshold": rule.tolerance,
        "deviation": round(deviation, 8),
        "comparison": comparison,
    }
