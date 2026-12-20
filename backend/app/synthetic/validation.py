"""Validate exported relational and temporal integrity before publication."""

from collections import Counter, defaultdict
from datetime import datetime
from itertools import pairwise
from math import isfinite

from app.synthetic.config import Scenario
from app.synthetic.generator import (
    ARTIFACT_CHANNELS,
    SINGLE_FACTORS,
    STAGES,
    Factor,
    Physics,
    Row,
    SyntheticDataset,
    dataset_namespace,
    unit_defect_probability,
)
from app.synthetic.schema import OBSERVATION_SCHEMA, TRUTH_SCHEMA, TableSpec

READING_STAGES = {
    "furnace_temperature_logs": 2,
    "cooling_measurements": 3,
    "machine_vibration_wear": 4,
    "assembly_measurements": 5,
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate_value(value: object, description: str, field_name: str) -> None:
    if description.startswith("UTC timestamp"):
        require(isinstance(value, str) and value.endswith("Z"), f"Invalid timestamp: {field_name}")
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"Invalid timestamp: {field_name}") from exc
        require(
            parsed.isoformat(timespec="seconds").replace("+00:00", "Z") == value,
            f"Noncanonical UTC timestamp: {field_name}",
        )
    elif description.startswith("Number"):
        require(
            type(value) in (int, float) and isfinite(value), f"Invalid numeric value: {field_name}"
        )
    elif description.startswith("Integer"):
        require(type(value) is int, f"Invalid integer: {field_name}")
    elif description.startswith("Array of strings"):
        require(
            isinstance(value, list) and all(isinstance(item, str) for item in value),
            f"Invalid string array: {field_name}",
        )
    elif description.startswith("Nullable string"):
        require(value is None or isinstance(value, str), f"Invalid nullable string: {field_name}")
    else:
        require(isinstance(value, str) and bool(value), f"Invalid string: {field_name}")


def index_tables(dataset: SyntheticDataset) -> dict[str, dict[str, Row]]:
    require(set(dataset.observations) == set(OBSERVATION_SCHEMA), "Unexpected observation tables")
    require(set(dataset.ground_truth) == set(TRUTH_SCHEMA), "Unexpected ground-truth tables")
    schema: dict[str, TableSpec] = {**OBSERVATION_SCHEMA, **TRUTH_SCHEMA}
    tables = {**dataset.observations, **dataset.ground_truth}
    indices: dict[str, dict[str, Row]] = {}
    for name, spec in schema.items():
        records = {}
        for row in tables[name]:
            require(set(row) == set(spec.columns), f"Unexpected fields in {name}")
            for column, description in spec.columns.items():
                validate_value(row[column], description, f"{name}.{column}")
            key = row[spec.primary_key]
            require(isinstance(key, str) and key not in records, f"Duplicate key in {name}: {key}")
            records[key] = row
        indices[name] = records
    for name, spec in schema.items():
        for row in tables[name]:
            for column, (target, target_column) in spec.foreign_keys.items():
                require(target_column == schema[target].primary_key, "Invalid foreign-key schema")
                require(row[column] in indices[target], f"Missing {target} for {name}.{column}")
    return indices


def validate_dataset(dataset: SyntheticDataset) -> None:
    """Raise a specific error when a generated dataset violates its contract."""
    require(
        dataset.dataset_id == str(dataset_namespace(dataset.config)), "Dataset identity mismatch"
    )
    indices = index_tables(dataset)
    batches = indices["production_batches"]
    runs = indices["production_runs"]
    machines = indices["machines"]
    lots = indices["material_lots"]
    batch_count = dataset.config.batch_count
    require(len(batches) == batch_count, "Unexpected batch count")
    require(len(runs) == batch_count * len(STAGES), "Unexpected production run count")
    require(len(indices["inspection_results"]) == batch_count, "Unexpected inspection count")
    require(set(indices["batch_truth"]) == set(batches), "Ground truth must cover every batch")

    runs_by_batch: dict[str, list[Row]] = defaultdict(list)
    machine_events: dict[str, list[tuple[str, str, str, Row]]] = defaultdict(list)
    for run in runs.values():
        stage = run["stage_number"]
        machine = machines[run["machine_code"]]
        require(1 <= stage <= len(STAGES), "Invalid run stage")
        require(stage == machine["stage_number"], "Run assigned to incompatible machine")
        require(run["operation"] == STAGES[stage - 1].name, "Operation does not match stage")
        require(
            machine["installed_at"] <= run["started_at"] < run["ended_at"], "Run timestamps invalid"
        )
        runs_by_batch[run["batch_code"]].append(run)
        machine_events[run["machine_code"]].append(
            (run["started_at"], run["ended_at"], "run", run),
        )

    lot_consumption: Counter[str] = Counter()
    for batch in batches.values():
        ordered = sorted(runs_by_batch[batch["batch_code"]], key=lambda row: row["stage_number"])
        require(
            [run["stage_number"] for run in ordered] == list(range(1, len(STAGES) + 1)),
            "Each batch must pass through all six stages in order",
        )
        lot = lots[batch["lot_code"]]
        require(
            lot["received_at"] <= batch["released_at"] <= ordered[0]["started_at"],
            "Material must be received before production",
        )
        for previous, following in pairwise(ordered):
            require(previous["ended_at"] <= following["started_at"], "Batch stages overlap")
        require(batch["completed_at"] == ordered[-1]["ended_at"], "Batch completion mismatch")
        require(
            batch["quantity"] > 0 and batch["material_consumed_kg"] > 0,
            "Nonpositive production quantities",
        )
        lot_consumption[batch["lot_code"]] += batch["material_consumed_kg"]
    for lot_code, mass in lot_consumption.items():
        require(mass <= lots[lot_code]["received_mass_kg"] + 1e-6, "Material lot overconsumed")

    for maintenance in indices["maintenance_history"].values():
        machine_code = maintenance["machine_code"]
        require(
            machines[machine_code]["installed_at"]
            <= maintenance["started_at"]
            < maintenance["completed_at"],
            "Invalid maintenance interval",
        )
        machine_events[machine_code].append(
            (maintenance["started_at"], maintenance["completed_at"], "maintenance", maintenance),
        )
    for machine_code, events in machine_events.items():
        runs_since_service = 0
        previous_end = machines[machine_code]["installed_at"]
        for index, (start, end, event_type, record) in enumerate(
            sorted(events, key=lambda item: item[0])
        ):
            require(
                previous_end <= start, f"Overlapping operations or maintenance on {machine_code}"
            )
            if event_type == "maintenance":
                require(
                    record["runs_since_previous_service"] == runs_since_service,
                    "Maintenance run count mismatch",
                )
                if index == 0:
                    require(record["maintenance_type"] == "commissioning", "Missing commissioning")
                else:
                    require(
                        record["maintenance_type"] == "preventive_service"
                        and runs_since_service == dataset.config.maintenance_every_runs,
                        "Maintenance cadence mismatch",
                    )
                runs_since_service = 0
            else:
                require(index > 0, "Equipment must be commissioned before production")
                runs_since_service += 1
                require(
                    runs_since_service <= dataset.config.maintenance_every_runs,
                    "Maintenance interval exceeded",
                )
            previous_end = end

    for table, stage in READING_STAGES.items():
        counts: Counter[str] = Counter()
        previous: dict[str, str] = {}
        for reading in indices[table].values():
            run = runs[reading["run_code"]]
            require(run["stage_number"] == stage, f"Reading in wrong production stage: {table}")
            observed = reading["observed_at"]
            require(
                run["started_at"] <= observed <= run["ended_at"], f"Reading outside run: {table}"
            )
            require(
                previous.get(run["run_code"], "") < observed,
                f"Duplicate or unordered reading: {table}",
            )
            counts[run["run_code"]] += 1
            previous[run["run_code"]] = observed
        expected = {run["run_code"] for run in runs.values() if run["stage_number"] == stage}
        require(set(counts) == expected, f"Missing readings in {table}")
        require(
            all(count == dataset.config.samples_per_stage for count in counts.values()),
            f"Unexpected number of readings in {table}",
        )

    validate_inspections_and_truth(dataset, indices)


def validate_inspections_and_truth(
    dataset: SyntheticDataset, indices: dict[str, dict[str, Row]]
) -> None:
    inspections = {}
    for inspection in indices["inspection_results"].values():
        code = inspection["batch_code"]
        batch = indices["production_batches"][code]
        run = indices["production_runs"][inspection["run_code"]]
        require(code not in inspections, "Duplicate final inspection")
        require(run["stage_number"] == 6 and run["batch_code"] == code, "Invalid inspection run")
        require(
            inspection["inspected_at"] == run["ended_at"] == batch["completed_at"],
            "Inspection timestamp mismatch",
        )
        require(
            inspection["inspected_units"] == batch["quantity"]
            and 0 <= inspection["defective_units"] <= inspection["inspected_units"],
            "Inspection quantities inconsistent",
        )
        expected_outcome = "fail" if inspection["defective_units"] else "pass"
        require(inspection["outcome"] == expected_outcome, "Inspection outcome inconsistent")
        inspections[code] = inspection
    require(set(inspections) == set(indices["production_batches"]), "Missing final inspections")

    lot_sulfur: dict[str, float] = {}
    counts: Counter[str] = Counter()
    for record in indices["batch_truth"].values():
        code = record["batch_code"]
        scenario = Scenario(record["scenario"])
        counts[scenario] += 1
        factors = record["planted_factors"]
        require(
            len(set(factors)) == len(factors) and set(factors) <= set(Factor),
            "Invalid planted factors",
        )
        require(
            record["defective_units"] == inspections[code]["defective_units"],
            "Ground-truth outcome mismatch",
        )
        if scenario in SINGLE_FACTORS:
            require(factors == [SINGLE_FACTORS[scenario]], "Incorrect single-factor scenario")
        elif scenario == Scenario.MULTIPLE:
            require(2 <= len(factors) <= 3, "Multiple-factor scenario requires distinct causes")
        else:
            require(not factors, "Normal and control records cannot have planted physical causes")
        require(
            (record["sensor_artifact_factor"] is not None)
            == (scenario == Scenario.NEGATIVE_CONTROL),
            "Artifact channel must belong to a negative control",
        )
        if scenario == Scenario.NEGATIVE_CONTROL:
            require(
                record["sensor_artifact_factor"] in ARTIFACT_CHANNELS, "Invalid artifact channel"
            )
            require(
                record["unit_defect_probability"] == 0 and record["defective_units"] == 0,
                "Negative control must be defect-free",
            )
        require(0 <= record["unit_defect_probability"] <= 1, "Invalid defect probability")
        physics = Physics(
            record["furnace_offset_c"],
            record["cooling_offset_c_per_min"],
            record["tool_wear_mm"],
            record["sulfur_pct"],
            record["assembly_offset_nm"],
        )
        stresses = physics.stresses()
        for name, stress in stresses.items():
            require(record[name] == stress, f"Incorrect stress: {name}")
        require(
            record["unit_defect_probability"] == unit_defect_probability(stresses),
            "Incorrect simulated defect probability",
        )
        lot_code = indices["production_batches"][code]["lot_code"]
        previous_sulfur = lot_sulfur.setdefault(lot_code, record["sulfur_pct"])
        require(
            previous_sulfur == record["sulfur_pct"], "Shared lot has inconsistent latent sulfur"
        )

    for scenario in Scenario:
        quota = dataset.config.batch_count * dataset.config.scenario_weights[scenario]
        require(abs(counts[scenario] - quota) < 1.000000001, "Scenario allocation mismatch")
