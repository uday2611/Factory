"""Stage-specific engineering ranges and interpretable deviation scores."""

from app.ml.features import StageFeatures

# Fixed synthetic operating ranges applied to observed stage aggregates. Peak
# measurements intentionally catch transient sensor artifacts as well as sustained shifts.
OPERATING_RANGES = {
    1: {
        "material_sulfur_pct": (0.0, 0.028),
        "material_carbon_pct": (0.36, 0.44),
        "material_hardness_hb": (160.0, 200.0),
    },
    2: {"furnace_abs_offset_max_c": (0.0, 12.0)},
    3: {"cooling_abs_offset_max": (0.0, 1.5)},
    4: {"machining_wear_max_mm": (0.0, 0.18), "machining_vibration_max": (0.0, 2.35)},
    5: {"assembly_abs_offset_max": (0.0, 1.5)},
}


def threshold_stage(stage: StageFeatures) -> dict:
    deviations = []
    for feature, (lower, upper) in OPERATING_RANGES[stage.stage_id].items():
        value = stage.values[feature]
        if value is None:
            continue
        score = max(0.0, lower - value, value - upper) / (upper - lower)
        deviations.append(
            {
                "feature": feature,
                "value": value,
                "lower": lower,
                "upper": upper,
                "deviation_score": score,
            }
        )
    score = max((item["deviation_score"] for item in deviations), default=None)
    return {
        "score": score,
        "flagged": score > 0 if score is not None else None,
        "deviations": sorted(
            deviations, key=lambda item: (-item["deviation_score"], item["feature"])
        ),
    }
