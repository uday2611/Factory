"""Versioned export contracts and field-level data dictionary."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TableSpec:
    primary_key: str
    description: str
    source_system: str
    columns: dict[str, str]
    foreign_keys: dict[str, tuple[str, str]] = field(default_factory=dict)


OBSERVATION_SCHEMA: dict[str, TableSpec] = {
    "material_lots": TableSpec(
        "lot_code",
        "Received steel feedstock lots; a lot may supply several batches.",
        "ERP",
        {
            "lot_code": "String: stable raw-material lot identifier.",
            "material_code": "String: fictional steel material grade.",
            "received_at": "UTC timestamp: material receipt time.",
            "received_mass_kg": "Number (kg): total received material.",
            "sulfur_pct": "Number (mass %): noisy measured sulfur concentration.",
            "carbon_pct": "Number (mass %): measured carbon concentration.",
            "hardness_hb": "Number (HB): incoming Brinell hardness measurement.",
        },
    ),
    "machines": TableSpec(
        "machine_code",
        "Fictional equipment inventory.",
        "CMMS",
        {
            "machine_code": "String: stable equipment identifier.",
            "name": "String: fictional equipment name.",
            "stage_number": "Integer (1-6): production stage served.",
            "installed_at": "UTC timestamp: equipment installation time.",
        },
    ),
    "production_batches": TableSpec(
        "batch_code",
        "Manufacturing order and completion records.",
        "MES",
        {
            "batch_code": "String: stable production batch identifier.",
            "lot_code": "String: input material lot.",
            "product_code": "String: fictional finished metal-component code.",
            "quantity": "Integer (pieces): batch quantity.",
            "unit": "String: quantity unit (pcs).",
            "material_consumed_kg": "Number (kg): mass allocated from the input lot.",
            "released_at": "UTC timestamp: manufacturing order release time.",
            "completed_at": "UTC timestamp: completion of final inspection.",
        },
        {"lot_code": ("material_lots", "lot_code")},
    ),
    "production_runs": TableSpec(
        "run_code",
        "Production timestamps for all six operations.",
        "MES",
        {
            "run_code": "String: stable operation execution identifier.",
            "batch_code": "String: production batch processed by this operation.",
            "machine_code": "String: machine executing the operation.",
            "stage_number": "Integer (1-6): ordered production stage.",
            "operation": "String: operation name.",
            "started_at": "UTC timestamp: operation start.",
            "ended_at": "UTC timestamp: operation end.",
        },
        {
            "batch_code": ("production_batches", "batch_code"),
            "machine_code": ("machines", "machine_code"),
        },
    ),
    "furnace_temperature_logs": TableSpec(
        "reading_id",
        "Heat-treatment temperature observations.",
        "SCADA",
        {
            "reading_id": "String: stable furnace reading identifier.",
            "run_code": "String: stage 2 operation.",
            "observed_at": "UTC timestamp: sensor observation time.",
            "temperature_c": "Number (°C): measured furnace temperature.",
            "setpoint_c": "Number (°C): target furnace temperature.",
        },
        {"run_code": ("production_runs", "run_code")},
    ),
    "cooling_measurements": TableSpec(
        "reading_id",
        "Controlled-cooling temperature and flow observations.",
        "SCADA",
        {
            "reading_id": "String: stable cooling reading identifier.",
            "run_code": "String: stage 3 operation.",
            "observed_at": "UTC timestamp: sensor observation time.",
            "temperature_c": "Number (°C): measured part temperature.",
            "cooling_rate_c_per_min": "Number (°C/min): measured cooling rate.",
            "coolant_flow_lpm": "Number (L/min): measured coolant flow.",
        },
        {"run_code": ("production_runs", "run_code")},
    ),
    "machine_vibration_wear": TableSpec(
        "reading_id",
        "CNC tooling and vibration observations.",
        "SCADA",
        {
            "reading_id": "String: stable machining reading identifier.",
            "run_code": "String: stage 4 operation.",
            "observed_at": "UTC timestamp: sensor observation time.",
            "vibration_rms_mm_s": "Number (mm/s): spindle vibration RMS velocity.",
            "tool_wear_mm": "Number (mm): measured effective tool flank wear.",
            "spindle_speed_rpm": "Number (rpm): measured spindle speed.",
        },
        {"run_code": ("production_runs", "run_code")},
    ),
    "assembly_measurements": TableSpec(
        "reading_id",
        "Assembly tightening and dimensional observations.",
        "SCADA",
        {
            "reading_id": "String: stable assembly reading identifier.",
            "run_code": "String: stage 5 operation.",
            "observed_at": "UTC timestamp: sensor observation time.",
            "torque_nm": "Number (N·m): measured tightening torque.",
            "target_torque_nm": "Number (N·m): target tightening torque.",
            "joint_gap_mm": "Number (mm): measured joint gap.",
        },
        {"run_code": ("production_runs", "run_code")},
    ),
    "maintenance_history": TableSpec(
        "maintenance_id",
        "Equipment commissioning and periodic maintenance records.",
        "CMMS",
        {
            "maintenance_id": "String: stable maintenance record identifier.",
            "machine_code": "String: serviced equipment.",
            "started_at": "UTC timestamp: maintenance start.",
            "completed_at": "UTC timestamp: maintenance completion.",
            "maintenance_type": "String: commissioning or preventive service.",
            "runs_since_previous_service": "Integer: operations since previous service.",
        },
        {"machine_code": ("machines", "machine_code")},
    ),
    "inspection_results": TableSpec(
        "inspection_code",
        "Final quality outcomes and inspection measurements.",
        "QMS",
        {
            "inspection_code": "String: stable inspection identifier.",
            "run_code": "String: stage 6 inspection operation.",
            "batch_code": "String: inspected production batch.",
            "inspected_at": "UTC timestamp: completed inspection.",
            "inspected_units": "Integer (pieces): units inspected.",
            "defective_units": "Integer (pieces): nonconforming units found.",
            "outcome": "String: pass when no defects, otherwise fail.",
            "average_hardness_hv": "Number (HV): measured average Vickers hardness.",
            "max_dimension_error_mm": "Number (mm): measured dimensional error.",
        },
        {
            "run_code": ("production_runs", "run_code"),
            "batch_code": ("production_batches", "batch_code"),
        },
    ),
}

TRUTH_SCHEMA: dict[str, TableSpec] = {
    "batch_truth": TableSpec(
        "batch_code",
        "Simulation-only ground truth for evaluation.",
        "SIMULATION",
        {
            "batch_code": "String: production batch join key.",
            "scenario": "String: normal, A-F, or negative_control.",
            "planted_factors": "Array of strings: intentional physical stressors.",
            "sensor_artifact_factor": "Nullable string: channel with a transient artifact.",
            "furnace_offset_c": "Number (°C): latent furnace deviation from setpoint.",
            "cooling_offset_c_per_min": "Number (°C/min): latent cooling-rate deviation.",
            "tool_wear_mm": "Number (mm): latent effective tool wear.",
            "sulfur_pct": "Number (mass %): latent lot sulfur concentration.",
            "assembly_offset_nm": "Number (N·m): latent torque deviation from target.",
            "furnace_stress": "Number: normalized furnace stress.",
            "cooling_stress": "Number: normalized cooling stress.",
            "wear_stress": "Number: normalized tooling stress.",
            "material_stress": "Number: normalized material stress.",
            "assembly_stress": "Number: normalized assembly stress.",
            "unit_defect_probability": "Number (0-1): simulated per-unit defect probability.",
            "defective_units": "Integer: sampled nonconforming units.",
        },
        {"batch_code": ("production_batches", "batch_code")},
    ),
}
