"""Seeded six-stage simulation with separate latent causes and observations."""

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import NAMESPACE_URL, UUID, uuid5

import numpy as np
from numpy.random import Generator, SeedSequence, default_rng

from app.synthetic.config import GENERATOR_VERSION, GeneratorConfig, Scenario
from app.synthetic.schema import OBSERVATION_SCHEMA, TRUTH_SCHEMA

Row = dict[str, object]
Tables = dict[str, list[Row]]

FACTORY_NAME = "NovaForge Components"
PRODUCT_CODE = "NFC-STEEL-BRACKET-01"
FURNACE_SETPOINT_C = 850.0
COOLING_TARGET_C_PER_MIN = 9.0
ASSEMBLY_TORQUE_NM = 24.0


@dataclass(frozen=True)
class Stage:
    name: str
    equipment: str
    machine_count: int
    duration_minutes: tuple[int, int]


STAGES = (
    Stage("raw_material_reception", "Reception station", 2, (12, 18)),
    Stage("furnace_heat_treatment", "Heat treatment furnace", 3, (52, 70)),
    Stage("controlled_cooling", "Cooling station", 3, (32, 43)),
    Stage("cnc_machining", "CNC machining center", 4, (25, 45)),
    Stage("assembly", "Assembly station", 3, (14, 24)),
    Stage("final_quality_inspection", "Inspection station", 2, (14, 20)),
)


class Factor(StrEnum):
    FURNACE = "furnace_temperature"
    COOLING = "cooling_rate"
    WEAR = "machine_wear"
    MATERIAL = "material_quality"
    ASSEMBLY = "assembly_deviation"


SINGLE_FACTORS = {
    Scenario.FURNACE: Factor.FURNACE,
    Scenario.COOLING: Factor.COOLING,
    Scenario.WEAR: Factor.WEAR,
    Scenario.MATERIAL: Factor.MATERIAL,
    Scenario.ASSEMBLY: Factor.ASSEMBLY,
}
ARTIFACT_CHANNELS = (Factor.FURNACE, Factor.COOLING, Factor.WEAR, Factor.ASSEMBLY)


@dataclass(frozen=True)
class Case:
    scenario: Scenario
    factors: tuple[Factor, ...] = ()
    artifact: Factor | None = None


@dataclass
class MachineState:
    code: str
    available_at: datetime
    runs_since_service: int = 0


@dataclass(frozen=True)
class Run:
    code: str
    machine_code: str
    stage_number: int
    started_at: datetime
    ended_at: datetime
    service_fraction: float


@dataclass(frozen=True)
class Batch:
    code: str
    quantity: int
    material_kg: float
    released_at: datetime
    runs: tuple[Run, ...]


@dataclass(frozen=True)
class Material:
    lot_code: str
    sulfur_pct: float


@dataclass(frozen=True)
class Physics:
    furnace_offset: float
    cooling_offset: float
    tool_wear: float
    sulfur: float
    assembly_offset: float

    def stresses(self) -> dict[str, float]:
        return {
            "furnace_stress": max(0.0, abs(self.furnace_offset) - 12.0) / 50.0,
            "cooling_stress": max(0.0, abs(self.cooling_offset) - 1.5) / 4.0,
            "wear_stress": max(0.0, self.tool_wear - 0.18) / 0.25,
            "material_stress": max(0.0, self.sulfur - 0.028) / 0.035,
            "assembly_stress": max(0.0, abs(self.assembly_offset) - 1.5) / 5.0,
        }


@dataclass(frozen=True)
class SyntheticDataset:
    config: GeneratorConfig
    dataset_id: str
    observations: Tables
    ground_truth: Tables


def timestamp(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def dataset_namespace(config: GeneratorConfig) -> UUID:
    canonical_config = json.dumps(config.model_dump(mode="json"), sort_keys=True)
    return uuid5(NAMESPACE_URL, f"factorytrace/{GENERATOR_VERSION}/{canonical_config}")


def identifier(namespace: UUID, prefix: str, sequence: int) -> str:
    return f"{prefix}-{uuid5(namespace, f'{prefix}/{sequence}').hex}"


def assign_cases(config: GeneratorConfig, rng: Generator) -> list[Case]:
    """Allocate exact integer quotas by largest remainder, then shuffle assignments."""
    quotas = {
        scenario: config.batch_count * config.scenario_weights[scenario] for scenario in Scenario
    }
    counts = {scenario: int(quota) for scenario, quota in quotas.items()}
    remaining = config.batch_count - sum(counts.values())
    remainder_order = sorted(Scenario, key=lambda s: quotas[s] - counts[s], reverse=True)
    for scenario in remainder_order[:remaining]:
        counts[scenario] += 1

    assignments = [scenario for scenario in Scenario for _ in range(counts[scenario])]
    cases = []
    for index in rng.permutation(len(assignments)):
        scenario = assignments[int(index)]
        if scenario in SINGLE_FACTORS:
            case = Case(scenario, (SINGLE_FACTORS[scenario],))
        elif scenario == Scenario.MULTIPLE:
            factors = tuple(
                Factor(value)
                for value in rng.choice(
                    list(Factor),
                    size=int(rng.integers(2, 4)),
                    replace=False,
                )
            )
            case = Case(scenario, factors)
        elif scenario == Scenario.NEGATIVE_CONTROL:
            case = Case(scenario, artifact=ARTIFACT_CHANNELS[int(rng.integers(4))])
        else:
            case = Case(scenario)
        cases.append(case)
    return cases


def add_maintenance(
    rows: list[Row],
    namespace: UUID,
    machine: MachineState,
    duration: timedelta,
    maintenance_type: str,
) -> None:
    completed_at = machine.available_at + duration
    rows.append(
        {
            "maintenance_id": identifier(namespace, "MNT", len(rows) + 1),
            "machine_code": machine.code,
            "started_at": timestamp(machine.available_at),
            "completed_at": timestamp(completed_at),
            "maintenance_type": maintenance_type,
            "runs_since_previous_service": machine.runs_since_service,
        }
    )
    machine.available_at = completed_at
    machine.runs_since_service = 0


def schedule_factory(
    config: GeneratorConfig,
    namespace: UUID,
    rng: Generator,
    observations: Tables,
) -> list[Batch]:
    """Schedule each stage on available equipment, including maintenance downtime."""
    machines_by_stage: dict[int, list[MachineState]] = defaultdict(list)
    maintenance = observations["maintenance_history"]
    maintenance_duration = timedelta(minutes=config.maintenance_duration_minutes)
    installed_at = config.start_at - timedelta(days=7)
    for stage_number, stage in enumerate(STAGES, 1):
        for local_index in range(1, stage.machine_count + 1):
            code = identifier(namespace, "MAC", len(observations["machines"]) + 1)
            machine = MachineState(code, installed_at)
            machines_by_stage[stage_number].append(machine)
            observations["machines"].append(
                {
                    "machine_code": code,
                    "name": f"{stage.equipment} {local_index:02d}",
                    "stage_number": stage_number,
                    "installed_at": timestamp(installed_at),
                }
            )
            add_maintenance(maintenance, namespace, machine, maintenance_duration, "commissioning")

    def ready_at(machine: MachineState) -> datetime:
        if machine.runs_since_service >= config.maintenance_every_runs:
            return machine.available_at + maintenance_duration
        return machine.available_at

    batches = []
    released_at = config.start_at
    for batch_number in range(1, config.batch_count + 1):
        batch_code = identifier(namespace, "BAT", batch_number)
        quantity = int(rng.integers(70, 161))
        material_kg = round(quantity * float(rng.uniform(0.72, 0.85)), 3)
        runs = []
        eligible_at = released_at
        for stage_number, stage in enumerate(STAGES, 1):
            machines = machines_by_stage[stage_number]
            earliest = min(ready_at(machine) for machine in machines)
            candidates = [
                machine for machine in machines if ready_at(machine) <= max(earliest, eligible_at)
            ]
            machine = candidates[int(rng.integers(len(candidates)))]
            if machine.runs_since_service >= config.maintenance_every_runs:
                add_maintenance(
                    maintenance,
                    namespace,
                    machine,
                    maintenance_duration,
                    "preventive_service",
                )
            started_at = max(eligible_at, machine.available_at)
            low, high = stage.duration_minutes
            ended_at = started_at + timedelta(minutes=int(rng.integers(low, high + 1)))
            run_code = identifier(namespace, "RUN", len(observations["production_runs"]) + 1)
            runs.append(
                Run(
                    run_code,
                    machine.code,
                    stage_number,
                    started_at,
                    ended_at,
                    machine.runs_since_service / config.maintenance_every_runs,
                )
            )
            observations["production_runs"].append(
                {
                    "run_code": run_code,
                    "batch_code": batch_code,
                    "machine_code": machine.code,
                    "stage_number": stage_number,
                    "operation": stage.name,
                    "started_at": timestamp(started_at),
                    "ended_at": timestamp(ended_at),
                }
            )
            machine.available_at = ended_at
            machine.runs_since_service += 1
            eligible_at = ended_at + timedelta(minutes=int(rng.integers(3, 11)))
        batches.append(Batch(batch_code, quantity, material_kg, released_at, tuple(runs)))
        released_at += timedelta(
            minutes=config.arrival_interval_minutes
            * float(
                rng.uniform(0.8, 1.2),
            )
        )
        released_at = released_at.replace(microsecond=0)
    return batches


def assign_materials(
    config: GeneratorConfig,
    namespace: UUID,
    batches: list[Batch],
    cases: list[Case],
    rng: Generator,
    sensor_rng: Generator,
    observations: Tables,
) -> dict[str, Material]:
    """Share lots among randomly grouped batches with compatible material exposure."""
    groups: list[tuple[bool, list[int]]] = []
    for elevated_sulfur in (False, True):
        indices = [
            index
            for index, case in enumerate(cases)
            if (Factor.MATERIAL in case.factors) == elevated_sulfur
        ]
        rng.shuffle(indices)
        for offset in range(0, len(indices), config.batches_per_lot):
            groups.append((elevated_sulfur, indices[offset : offset + config.batches_per_lot]))

    assignments = {}
    # Randomize lot ordering so the export order and identifiers are independent of exposure.
    for group_index in rng.permutation(len(groups)):
        elevated_sulfur, indices = groups[int(group_index)]
        lot = identifier(namespace, "LOT", len(observations["material_lots"]) + 1)
        sulfur = float(rng.uniform(0.039, 0.065) if elevated_sulfur else rng.uniform(0.014, 0.024))
        members = [batches[index] for index in indices]
        received_at = min(batch.released_at for batch in members) - timedelta(
            hours=int(rng.integers(12, 121)),
        )
        mass = sum(batch.material_kg for batch in members) * float(rng.uniform(1.03, 1.18))
        scale = config.sensor_noise_scale
        observations["material_lots"].append(
            {
                "lot_code": lot,
                "material_code": "SYN-STEEL-1040",
                "received_at": timestamp(received_at),
                "received_mass_kg": round(mass, 3),
                "sulfur_pct": round(max(0.001, sulfur + sensor_rng.normal(0, 0.0012 * scale)), 4),
                "carbon_pct": round(float(rng.normal(0.40, 0.012)), 4),
                "hardness_hb": round(float(rng.normal(180, 6)), 2),
            }
        )
        for batch in members:
            assignments[batch.code] = Material(lot, sulfur)
    return assignments


def signed_deviation(
    rng: Generator, active: bool, nominal_sd: float, magnitude: tuple[float, float]
) -> float:
    if active:
        sign = -1 if rng.integers(2) == 0 else 1
        return float(sign * rng.uniform(*magnitude))
    return float(rng.normal(0, nominal_sd))


def simulate_physics(case: Case, material: Material, cnc_run: Run, rng: Generator) -> Physics:
    furnace = signed_deviation(rng, Factor.FURNACE in case.factors, 5.0, (25.0, 55.0))
    cooling = signed_deviation(rng, Factor.COOLING in case.factors, 0.5, (2.5, 5.0))
    assembly = signed_deviation(rng, Factor.ASSEMBLY in case.factors, 0.65, (2.5, 6.0))
    wear = (
        float(rng.uniform(0.24, 0.48))
        if Factor.WEAR in case.factors
        else max(
            0.02,
            0.07 + 0.08 * cnc_run.service_fraction + float(rng.normal(0, 0.015)),
        )
    )
    if case.scenario == Scenario.NEGATIVE_CONTROL:
        # Nominal physical conditions are within safe tolerances. Only one sensor sample
        # will be perturbed, independently of physical quality.
        furnace = float(np.clip(furnace, -11.0, 11.0))
        cooling = float(np.clip(cooling, -1.4, 1.4))
        assembly = float(np.clip(assembly, -1.4, 1.4))
        wear = min(wear, 0.175)
    return Physics(furnace, cooling, wear, material.sulfur_pct, assembly)


def observation_times(run: Run, count: int) -> list[datetime]:
    duration_seconds = (run.ended_at - run.started_at).total_seconds()
    return [
        run.started_at + timedelta(seconds=int(duration_seconds * float(fraction)))
        for fraction in np.linspace(0.15, 0.85, count)
    ]


def add_measurements(
    config: GeneratorConfig,
    namespace: UUID,
    batch: Batch,
    physics: Physics,
    case: Case,
    rng: Generator,
    observations: Tables,
) -> None:
    scale = config.sensor_noise_scale
    artifact_index = int(rng.integers(config.samples_per_stage))
    artifact_sign = -1 if rng.integers(2) == 0 else 1
    for stage_number, table, prefix in (
        (2, "furnace_temperature_logs", "FUR"),
        (3, "cooling_measurements", "COL"),
        (4, "machine_vibration_wear", "CNC"),
        (5, "assembly_measurements", "ASM"),
    ):
        run = batch.runs[stage_number - 1]
        rows = observations[table]
        for index, observed_at in enumerate(observation_times(run, config.samples_per_stage)):
            artifact = case.artifact if index == artifact_index else None
            row: Row = {
                "reading_id": identifier(namespace, prefix, len(rows) + 1),
                "run_code": run.code,
                "observed_at": timestamp(observed_at),
            }
            if stage_number == 2:
                temperature = (
                    FURNACE_SETPOINT_C + physics.furnace_offset + rng.normal(0, 2.2 * scale)
                )
                if artifact == Factor.FURNACE:
                    temperature += artifact_sign * 55.0
                row.update(
                    temperature_c=round(float(temperature), 3), setpoint_c=FURNACE_SETPOINT_C
                )
            elif stage_number == 3:
                elapsed = (observed_at - run.started_at).total_seconds() / 60
                rate = COOLING_TARGET_C_PER_MIN + physics.cooling_offset
                temperature = FURNACE_SETPOINT_C + physics.furnace_offset - 25 - rate * elapsed
                measured_rate = rate + rng.normal(0, 0.24 * scale)
                if artifact == Factor.COOLING:
                    measured_rate += 5.5
                row.update(
                    temperature_c=round(float(temperature + rng.normal(0, 1.5 * scale)), 3),
                    cooling_rate_c_per_min=round(max(0.1, float(measured_rate)), 3),
                    coolant_flow_lpm=round(
                        max(
                            0.1,
                            float(24 + 1.2 * physics.cooling_offset + rng.normal(0, 0.8 * scale)),
                        ),
                        3,
                    ),
                )
            elif stage_number == 4:
                wear = physics.tool_wear + rng.normal(0, 0.009 * scale)
                vibration = 1.0 + 7.5 * physics.tool_wear + rng.normal(0, 0.18 * scale)
                if artifact == Factor.WEAR:
                    wear += 0.34
                    vibration += 2.55
                row.update(
                    tool_wear_mm=round(max(0.005, float(wear)), 4),
                    vibration_rms_mm_s=round(max(0.05, float(vibration)), 3),
                    spindle_speed_rpm=round(float(2200 + rng.normal(0, 45 * scale)), 2),
                )
            else:
                torque = ASSEMBLY_TORQUE_NM + physics.assembly_offset + rng.normal(0, 0.35 * scale)
                if artifact == Factor.ASSEMBLY:
                    torque += artifact_sign * 7.0
                row.update(
                    torque_nm=round(float(torque), 3),
                    target_torque_nm=ASSEMBLY_TORQUE_NM,
                    joint_gap_mm=round(
                        max(
                            0.005,
                            float(
                                0.06
                                + 0.018 * abs(physics.assembly_offset)
                                + rng.normal(0, 0.009 * scale)
                            ),
                        ),
                        4,
                    ),
                )
            rows.append(row)


def unit_defect_probability(stresses: dict[str, float]) -> float:
    total_stress = sum(stresses.values())
    # Additional simultaneous stressors increase the risk above the additive term.
    return min(0.30, 0.020 * (total_stress + 0.35 * (total_stress - max(stresses.values()))))


def inspect_batch(
    namespace: UUID,
    batch: Batch,
    physics: Physics,
    case: Case,
    rng: Generator,
    sensor_rng: Generator,
    scale: float,
    observations: Tables,
    truth: Tables,
) -> None:
    stresses = physics.stresses()
    probability = unit_defect_probability(stresses)
    defective_units = int(rng.binomial(batch.quantity, probability))
    run = batch.runs[-1]
    inspections = observations["inspection_results"]
    inspections.append(
        {
            "inspection_code": identifier(namespace, "QIN", len(inspections) + 1),
            "run_code": run.code,
            "batch_code": batch.code,
            "inspected_at": timestamp(run.ended_at),
            "inspected_units": batch.quantity,
            "defective_units": defective_units,
            "outcome": "fail" if defective_units else "pass",
            "average_hardness_hv": round(
                float(
                    260
                    + 0.2 * physics.furnace_offset
                    - 1.5 * physics.cooling_offset
                    + 75 * (physics.sulfur - 0.020)
                    + sensor_rng.normal(0, 3 * scale)
                ),
                3,
            ),
            "max_dimension_error_mm": round(
                max(
                    0.002,
                    float(
                        0.035
                        + 0.14 * physics.tool_wear
                        + 0.012 * abs(physics.assembly_offset)
                        + 0.002 * abs(physics.furnace_offset)
                        + sensor_rng.normal(0, 0.008 * scale)
                    ),
                ),
                4,
            ),
        }
    )
    truth["batch_truth"].append(
        {
            "batch_code": batch.code,
            "scenario": str(case.scenario),
            "planted_factors": [str(factor) for factor in case.factors],
            "sensor_artifact_factor": str(case.artifact) if case.artifact is not None else None,
            "furnace_offset_c": physics.furnace_offset,
            "cooling_offset_c_per_min": physics.cooling_offset,
            "tool_wear_mm": physics.tool_wear,
            "sulfur_pct": physics.sulfur,
            "assembly_offset_nm": physics.assembly_offset,
            **stresses,
            "unit_defect_probability": probability,
            "defective_units": defective_units,
        }
    )


def generate_dataset(config: GeneratorConfig) -> SyntheticDataset:
    """Generate a complete, reproducible set of linked synthetic records in memory."""
    namespace = dataset_namespace(config)
    schedule_rng, case_rng, material_rng, physical_rng, sensor_rng, inspection_rng = (
        default_rng(seed) for seed in SeedSequence(config.seed).spawn(6)
    )
    observations: Tables = {name: [] for name in OBSERVATION_SCHEMA}
    truth: Tables = {name: [] for name in TRUTH_SCHEMA}
    cases = assign_cases(config, case_rng)
    batches = schedule_factory(config, namespace, schedule_rng, observations)
    materials = assign_materials(
        config, namespace, batches, cases, material_rng, sensor_rng, observations
    )

    for batch, case in zip(batches, cases, strict=True):
        material = materials[batch.code]
        observations["production_batches"].append(
            {
                "batch_code": batch.code,
                "lot_code": material.lot_code,
                "product_code": PRODUCT_CODE,
                "quantity": batch.quantity,
                "unit": "pcs",
                "material_consumed_kg": batch.material_kg,
                "released_at": timestamp(batch.released_at),
                "completed_at": timestamp(batch.runs[-1].ended_at),
            }
        )
        physics = simulate_physics(case, material, batch.runs[3], physical_rng)
        add_measurements(config, namespace, batch, physics, case, sensor_rng, observations)
        inspect_batch(
            namespace,
            batch,
            physics,
            case,
            inspection_rng,
            sensor_rng,
            config.sensor_noise_scale,
            observations,
            truth,
        )
    return SyntheticDataset(config, str(namespace), observations, truth)
