import csv
import hashlib
import json
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import pairwise
from pathlib import Path

import pytest
from app.synthetic.config import GeneratorConfig, Scenario, default_weights
from app.synthetic.export import export_dataset, scenario_summary
from app.synthetic.generator import ARTIFACT_CHANNELS, SINGLE_FACTORS, Factor, generate_dataset
from app.synthetic.schema import OBSERVATION_SCHEMA, TRUTH_SCHEMA
from app.synthetic.validation import READING_STAGES, validate_dataset
from pydantic import ValidationError


@pytest.fixture(scope="module")
def demo():
    return generate_dataset(GeneratorConfig())


@pytest.fixture(scope="module")
def small_dataset():
    return generate_dataset(GeneratorConfig(batch_count=80, maintenance_every_runs=4))


def test_default_demo_integrity_and_unique_foreign_keys(demo):
    validate_dataset(demo)
    assert demo.config.batch_count >= 2000
    tables = {**demo.observations, **demo.ground_truth}
    schema = {**OBSERVATION_SCHEMA, **TRUTH_SCHEMA}
    identifiers = {}
    for name, spec in schema.items():
        records = tables[name]
        identifiers[name] = {row[spec.primary_key] for row in records}
        assert len(identifiers[name]) == len(records)
        assert all(set(row) == set(spec.columns) for row in records)
    for name, spec in schema.items():
        for field, (target, _) in spec.foreign_keys.items():
            assert {row[field] for row in tables[name]} <= identifiers[target]
    assert identifiers["batch_truth"] == identifiers["production_batches"]
    assert len(tables["production_runs"]) == 6 * demo.config.batch_count
    assert len(tables["inspection_results"]) == demo.config.batch_count
    assert sum(len(rows) for rows in demo.observations.values()) > 50_000


def test_batches_material_and_production_timestamps_are_consistent(demo):
    records = demo.observations
    lots = {row["lot_code"]: row for row in records["material_lots"]}
    machines = {row["machine_code"]: row for row in records["machines"]}
    runs_by_batch = defaultdict(list)
    runs = {}
    for run in records["production_runs"]:
        runs[run["run_code"]] = run
        runs_by_batch[run["batch_code"]].append(run)
        assert run["started_at"] < run["ended_at"]
        assert run["stage_number"] == machines[run["machine_code"]]["stage_number"]
    consumed = Counter()
    lot_use_counts = Counter()
    for batch in records["production_batches"]:
        ordered = sorted(runs_by_batch[batch["batch_code"]], key=lambda run: run["stage_number"])
        assert [run["stage_number"] for run in ordered] == list(range(1, 7))
        assert all(first["ended_at"] <= second["started_at"] for first, second in pairwise(ordered))
        assert (
            lots[batch["lot_code"]]["received_at"]
            <= batch["released_at"]
            <= ordered[0]["started_at"]
        )
        assert batch["completed_at"] == ordered[-1]["ended_at"]
        consumed[batch["lot_code"]] += batch["material_consumed_kg"]
        lot_use_counts[batch["lot_code"]] += 1
    assert all(quantity <= lots[lot]["received_mass_kg"] for lot, quantity in consumed.items())
    assert max(lot_use_counts.values()) == demo.config.batches_per_lot
    assert any(count > 1 for count in lot_use_counts.values())

    for table, stage in READING_STAGES.items():
        counts = Counter()
        for reading in records[table]:
            run = runs[reading["run_code"]]
            assert run["stage_number"] == stage
            assert run["started_at"] < reading["observed_at"] < run["ended_at"]
            counts[run["run_code"]] += 1
        assert len(counts) == demo.config.batch_count
        assert set(counts.values()) == {demo.config.samples_per_stage}


def test_maintenance_respects_equipment_availability(small_dataset):
    events = defaultdict(list)
    config = small_dataset.config
    for run in small_dataset.observations["production_runs"]:
        events[run["machine_code"]].append((run["started_at"], run["ended_at"], "run", None))
    for event in small_dataset.observations["maintenance_history"]:
        events[event["machine_code"]].append(
            (
                event["started_at"],
                event["completed_at"],
                event["maintenance_type"],
                event["runs_since_previous_service"],
            ),
        )
    preventive_count = 0
    for machine_events in events.values():
        ordered = sorted(machine_events, key=lambda event: event[0])
        assert ordered[0][2:] == ("commissioning", 0)
        assert all(first[1] <= second[0] for first, second in pairwise(ordered))
        runs_since_service = 0
        for _, _, kind, run_count in ordered:
            if kind == "run":
                runs_since_service += 1
                assert runs_since_service <= config.maintenance_every_runs
            elif kind == "preventive_service":
                assert run_count == runs_since_service == config.maintenance_every_runs
                preventive_count += 1
                runs_since_service = 0
    assert preventive_count > 0


def test_scenarios_have_stochastic_defects_and_contributing_factors(demo):
    summary = scenario_summary(demo)
    assert summary["normal"]["batches"] == 1440
    assert summary["negative_control"]["batches"] == 240
    for scenario in (
        Scenario.FURNACE,
        Scenario.COOLING,
        Scenario.WEAR,
        Scenario.MATERIAL,
        Scenario.ASSEMBLY,
        Scenario.MULTIPLE,
    ):
        assert summary[scenario]["batches"] == 120
        assert 0 < summary[scenario]["failed_batches"] < 120
    assert summary["normal"]["failed_batches"] < 20
    assert summary["F"]["failed_batches"] > max(
        summary[scenario]["failed_batches"] for scenario in SINGLE_FACTORS
    )

    stress_columns = {
        Factor.FURNACE: "furnace_stress",
        Factor.COOLING: "cooling_stress",
        Factor.WEAR: "wear_stress",
        Factor.MATERIAL: "material_stress",
        Factor.ASSEMBLY: "assembly_stress",
    }
    for record in demo.ground_truth["batch_truth"]:
        scenario = Scenario(record["scenario"])
        factors = record["planted_factors"]
        if scenario in SINGLE_FACTORS:
            assert factors == [SINGLE_FACTORS[scenario]]
        elif scenario == Scenario.MULTIPLE:
            assert len(set(factors)) == len(factors) and len(factors) in (2, 3)
        else:
            assert factors == []
        assert all(record[stress_columns[factor]] > 0 for factor in factors)
        stresses = [record[column] for column in stress_columns.values()]
        total = sum(stresses)
        expected_risk = min(0.30, 0.020 * (total + 0.35 * (total - max(stresses))))
        assert record["unit_defect_probability"] == pytest.approx(expected_risk)


def test_negative_controls_have_unusual_readings_without_defects(demo):
    run_lookup = {
        (run["batch_code"], run["stage_number"]): run["run_code"]
        for run in demo.observations["production_runs"]
    }
    inspections = {row["batch_code"]: row for row in demo.observations["inspection_results"]}
    readings_by_table = {}
    for table in READING_STAGES:
        per_run = defaultdict(list)
        for row in demo.observations[table]:
            per_run[row["run_code"]].append(row)
        readings_by_table[table] = per_run

    channels = set()
    for record in demo.ground_truth["batch_truth"]:
        if record["scenario"] != "negative_control":
            assert record["sensor_artifact_factor"] is None
            continue
        batch_code = record["batch_code"]
        factor = Factor(record["sensor_artifact_factor"])
        channels.add(factor)
        assert inspections[batch_code]["outcome"] == "pass"
        assert record["unit_defect_probability"] == record["defective_units"] == 0
        if factor == Factor.FURNACE:
            rows = readings_by_table["furnace_temperature_logs"][run_lookup[batch_code, 2]]
            assert max(abs(row["temperature_c"] - row["setpoint_c"]) for row in rows) > 30
        elif factor == Factor.COOLING:
            rows = readings_by_table["cooling_measurements"][run_lookup[batch_code, 3]]
            assert max(abs(row["cooling_rate_c_per_min"] - 9) for row in rows) > 3
        elif factor == Factor.WEAR:
            rows = readings_by_table["machine_vibration_wear"][run_lookup[batch_code, 4]]
            assert max(row["tool_wear_mm"] for row in rows) > 0.3
        else:
            rows = readings_by_table["assembly_measurements"][run_lookup[batch_code, 5]]
            assert max(abs(row["torque_nm"] - row["target_torque_nm"]) for row in rows) > 4
    assert channels == set(ARTIFACT_CHANNELS)


def test_inspections_consistent_with_batches_and_ground_truth(demo):
    batches = {batch["batch_code"]: batch for batch in demo.observations["production_batches"]}
    truth = {record["batch_code"]: record for record in demo.ground_truth["batch_truth"]}
    material_truth = defaultdict(set)
    for inspection in demo.observations["inspection_results"]:
        batch = batches[inspection["batch_code"]]
        record = truth[inspection["batch_code"]]
        assert inspection["inspected_at"] == batch["completed_at"]
        assert inspection["inspected_units"] == batch["quantity"]
        assert 0 <= inspection["defective_units"] <= inspection["inspected_units"]
        assert inspection["defective_units"] == record["defective_units"]
        assert inspection["outcome"] == ("fail" if inspection["defective_units"] else "pass")
        material_truth[batch["lot_code"]].add(record["sulfur_pct"])
    assert all(len(values) == 1 for values in material_truth.values())


def test_same_seed_reproducible_and_other_seed_changes_records(small_dataset):
    config = small_dataset.config
    duplicate = generate_dataset(config)
    assert duplicate == small_dataset
    different = generate_dataset(
        GeneratorConfig.model_validate({**config.model_dump(), "seed": 43})
    )
    assert different.dataset_id != small_dataset.dataset_id
    assert different.observations != small_dataset.observations
    original_sequence = [record["scenario"] for record in small_dataset.ground_truth["batch_truth"]]
    different_sequence = [record["scenario"] for record in different.ground_truth["batch_truth"]]
    assert original_sequence != different_sequence
    assert {row["batch_code"] for row in different.observations["production_batches"]}.isdisjoint(
        {row["batch_code"] for row in small_dataset.observations["production_batches"]},
    )


def test_sensor_noise_does_not_change_latent_physics_or_quality(small_dataset):
    config = small_dataset.config
    noiseless = generate_dataset(
        GeneratorConfig.model_validate(
            {**config.model_dump(), "sensor_noise_scale": 0},
        )
    )
    for noisy, clean in zip(
        small_dataset.ground_truth["batch_truth"],
        noiseless.ground_truth["batch_truth"],
        strict=True,
    ):
        assert {key: value for key, value in noisy.items() if key != "batch_code"} == {
            key: value for key, value in clean.items() if key != "batch_code"
        }
    noisy_temperatures = [
        row["temperature_c"] for row in small_dataset.observations["furnace_temperature_logs"]
    ]
    clean_temperatures = [
        row["temperature_c"] for row in noiseless.observations["furnace_temperature_logs"]
    ]
    assert noisy_temperatures != clean_temperatures


def test_exports_are_identical_and_keep_ground_truth_separate(tmp_path, small_dataset):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first_manifest = export_dataset(small_dataset, first)
    second_manifest = export_dataset(generate_dataset(small_dataset.config), second)
    assert first_manifest == second_manifest
    assert (first / "metadata.json").read_bytes() == (second / "metadata.json").read_bytes()
    for relative_path, digest in first_manifest["sha256"].items():
        first_bytes = (first / relative_path).read_bytes()
        assert first_bytes == (second / relative_path).read_bytes()
        assert hashlib.sha256(first_bytes).hexdigest() == digest
    assert not (first / "observations" / "batch_truth.csv").exists()
    label_only_fields = set(TRUTH_SCHEMA["batch_truth"].columns) - {
        "batch_code",
        "tool_wear_mm",
        "sulfur_pct",
        "defective_units",
    }
    for name, spec in OBSERVATION_SCHEMA.items():
        assert not (label_only_fields & set(spec.columns))
        assert (first / "observations" / f"{name}.csv").exists()
    assert (first / "ground_truth" / "batch_truth.json").exists()
    assert set(
        json.loads((first / "data_dictionary.json").read_text(encoding="utf-8"))["observations"]
    ) == set(OBSERVATION_SCHEMA)


def test_csv_and_json_exports_have_equivalent_records(tmp_path, small_dataset):
    destination = tmp_path / "dataset"
    export_dataset(small_dataset, destination)
    for scope, schema in (("observations", OBSERVATION_SCHEMA), ("ground_truth", TRUTH_SCHEMA)):
        for name, spec in schema.items():
            rows = json.loads((destination / scope / f"{name}.json").read_text(encoding="utf-8"))
            with (destination / scope / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                assert reader.fieldnames == list(spec.columns)
                for csv_row, json_row in zip(reader, rows, strict=True):
                    for field, value in json_row.items():
                        if value is None:
                            assert csv_row[field] == ""
                        elif isinstance(value, list):
                            assert json.loads(csv_row[field]) == value
                        else:
                            assert csv_row[field] == str(value)


def test_invalid_foreign_key_prevents_export(tmp_path, small_dataset):
    dataset = deepcopy(small_dataset)
    dataset.observations["production_runs"][0]["batch_code"] = "missing"
    destination = tmp_path / "invalid"
    with pytest.raises(ValueError, match="Missing production_batches"):
        export_dataset(dataset, destination)
    assert not destination.exists()


def test_existing_destination_is_preserved(tmp_path, small_dataset):
    destination = tmp_path / "existing"
    destination.mkdir()
    sentinel = destination / "keep.txt"
    sentinel.write_text("existing data", encoding="utf-8")
    with pytest.raises(FileExistsError):
        export_dataset(small_dataset, destination)
    assert sentinel.read_text(encoding="utf-8") == "existing data"


@pytest.mark.parametrize(
    "overrides",
    [
        {"batch_count": 0},
        {"seed": -1},
        {"samples_per_stage": 1},
        {"sensor_noise_scale": -1},
        {"start_at": "2025-01-01T06:00:00"},
        {"scenario_weights": {**default_weights(), Scenario.NORMAL: 0.90}},
    ],
)
def test_config_rejects_invalid_settings(overrides):
    with pytest.raises(ValidationError):
        GeneratorConfig.model_validate(overrides)


def test_example_configuration_matches_defaults():
    config_path = Path(__file__).resolve().parents[2] / "data" / "generator_config.example.json"
    assert (
        GeneratorConfig.model_validate_json(config_path.read_text(encoding="utf-8"))
        == GeneratorConfig()
    )
