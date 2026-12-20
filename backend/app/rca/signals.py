"""Observed mechanisms and de-correlated stage-level evidence."""

from dataclasses import dataclass

from app.ml.features import StageFeatures


@dataclass(frozen=True)
class Channel:
    median: str
    peak: str
    lower: float
    upper: float
    scale: float
    peak_lower: float | None = None
    peak_upper: float | None = None


@dataclass(frozen=True)
class Mechanism:
    key: str
    name: str
    stage_id: int
    channels: tuple[Channel, ...]
    verification: str


MECHANISMS = {
    1: Mechanism(
        "material_quality",
        "Incoming material quality variation",
        1,
        (
            Channel("material_sulfur_pct", "material_sulfur_pct", 0, 0.028, 0.028),
            Channel("material_carbon_pct", "material_carbon_pct", 0.36, 0.44, 0.08),
            Channel("material_hardness_hb", "material_hardness_hb", 160, 200, 40),
        ),
        "Ask quality engineering to review the lot certificate and repeat composition and hardness "
        "measurements on retained material; compare accepted and rejected parts from this lot.",
    ),
    2: Mechanism(
        "furnace_temperature",
        "Furnace temperature deviation",
        2,
        (Channel("furnace_abs_offset_median_c", "furnace_abs_offset_max_c", 0, 12, 12),),
        "Review the recorded heat-treatment profile against its recipe and independently verify "
        "thermocouple calibration and part hardness.",
    ),
    3: Mechanism(
        "cooling_rate",
        "Cooling rate variation",
        3,
        (Channel("cooling_rate_median", "cooling_abs_offset_max", 7.5, 10.5, 1.5, 0, 1.5),),
        "Review coolant-flow and temperature records; ask process engineering to compare the "
        "observed cooling curve with the approved process and inspect affected parts.",
    ),
    4: Mechanism(
        "machine_wear",
        "CNC tooling wear or abnormal vibration",
        4,
        (
            Channel("machining_wear_median_mm", "machining_wear_max_mm", 0, 0.18, 0.18),
            Channel("machining_vibration_median", "machining_vibration_max", 0, 2.35, 2.35),
        ),
        "Ask qualified maintenance and quality personnel to inspect retained tooling, review "
        "vibration and tool-change records, and compare dimensional measurements "
        "on affected parts.",
    ),
    5: Mechanism(
        "assembly_deviation",
        "Assembly torque deviation",
        5,
        (Channel("assembly_abs_offset_median", "assembly_abs_offset_max", 0, 1.5, 1.5),),
        "Review the assembly torque trace and calibration record; ask quality personnel to "
        "check joint geometry and compare affected and accepted assemblies.",
    ),
}


def squash(value: float) -> float:
    return value / (1 + value) if value > 0 else 0.0


@dataclass(frozen=True)
class Signal:
    sustained: float
    peak: float
    coverage: float
    conflict: float
    details: tuple[str, ...]

    @property
    def persistent(self) -> bool:
        return self.sustained > 0


def assess_signal(stage: StageFeatures, mechanism: Mechanism) -> Signal:
    """Use maxima rather than adding correlated features or repeated samples."""
    sustained, peak = [], []
    details = []
    for channel in mechanism.channels:
        typical = stage.values.get(channel.median)
        extreme = stage.values.get(channel.peak)
        if typical is not None:
            sustained.append(
                max(0, channel.lower - typical, typical - channel.upper) / channel.scale
            )
        if extreme is not None:
            low = channel.lower if channel.peak_lower is None else channel.peak_lower
            high = channel.upper if channel.peak_upper is None else channel.peak_upper
            peak.append(max(0, low - extreme, extreme - high) / channel.scale)
        if typical is not None or extreme is not None:
            details.append(
                f"{channel.median}={typical}; allowed [{channel.lower}, {channel.upper}]; "
                f"{channel.peak}={extreme}"
            )
    robust = squash(max(sustained, default=0))
    extreme = max(robust, squash(max(peak, default=0)))
    conflict = float(extreme > 0 and robust == 0 and bool(sustained))
    # Vibration is a proxy for wear. Normal direct wear is counterevidence
    # against this interpretation, even when vibration is persistently high.
    if mechanism.stage_id == 4:
        wear = stage.values.get("machining_wear_median_mm")
        vibration = stage.values.get("machining_vibration_median")
        if wear is not None and vibration is not None and wear <= 0.18 and vibration > 2.35:
            conflict = max(conflict, 0.35)
    return Signal(
        robust, extreme, len(sustained) / len(mechanism.channels), conflict, tuple(details)
    )
