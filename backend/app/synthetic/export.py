"""Publish validated CSV and JSON datasets with manifests and isolated labels."""

import csv
import hashlib
import json
import platform
import tempfile
from dataclasses import asdict
from pathlib import Path

import numpy as np

from app.synthetic.config import GENERATOR_VERSION, Scenario
from app.synthetic.generator import FACTORY_NAME, STAGES, SyntheticDataset, Tables
from app.synthetic.schema import OBSERVATION_SCHEMA, TRUTH_SCHEMA, TableSpec
from app.synthetic.validation import validate_dataset


def write_json(path: Path, data: object) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(data, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")


def write_table(directory: Path, name: str, spec: TableSpec, rows: list[dict[str, object]]) -> None:
    """CSV and line-formatted JSON arrays carry the same fields and record ordering."""
    with (directory / f"{name}.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=list(spec.columns), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value
                    for key, value in row.items()
                }
            )

    with (directory / f"{name}.json").open("w", newline="\n", encoding="utf-8") as output:
        output.write("[\n")
        for index, row in enumerate(rows):
            if index:
                output.write(",\n")
            ordered = {column: row[column] for column in spec.columns}
            output.write("  " + json.dumps(ordered, ensure_ascii=False, allow_nan=False))
        output.write("\n]\n")


def export_tables(directory: Path, tables: Tables, schema: dict[str, TableSpec]) -> None:
    directory.mkdir()
    for name, rows in tables.items():
        write_table(directory, name, schema[name], rows)


def scenario_summary(dataset: SyntheticDataset) -> dict[str, dict[str, int]]:
    summary = {
        str(scenario): {
            "batches": 0,
            "failed_batches": 0,
            "passed_batches": 0,
            "defective_units": 0,
        }
        for scenario in Scenario
    }
    for record in dataset.ground_truth["batch_truth"]:
        stats = summary[record["scenario"]]
        defective = record["defective_units"]
        stats["batches"] += 1
        stats["failed_batches" if defective else "passed_batches"] += 1
        stats["defective_units"] += defective
    return summary


def observation_summary(dataset: SyntheticDataset) -> dict[str, object]:
    inspections = dataset.observations["inspection_results"]
    batches = dataset.observations["production_batches"]
    failed_batches = sum(row["outcome"] == "fail" for row in inspections)
    return {
        "total_batches": len(batches),
        "passed_batches": len(batches) - failed_batches,
        "failed_batches": failed_batches,
        "failed_batch_rate": round(failed_batches / len(batches), 6),
        "inspected_units": sum(row["inspected_units"] for row in inspections),
        "defective_units": sum(row["defective_units"] for row in inspections),
        "released_from": min(row["released_at"] for row in batches),
        "completed_through": max(row["completed_at"] for row in batches),
    }


def file_hashes(directory: Path) -> dict[str, str]:
    hashes = {}
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            with path.open("rb") as handle:
                hashes[path.relative_to(directory).as_posix()] = hashlib.file_digest(
                    handle, "sha256"
                ).hexdigest()
    return hashes


def export_dataset(dataset: SyntheticDataset, destination: Path) -> dict[str, object]:
    """Validate and atomically publish a new dataset directory; never overwrite an existing one."""
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"Dataset destination already exists: {destination}")
    validate_dataset(dataset)
    destination.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".factorytrace-", dir=destination.parent) as temporary:
        staging = Path(temporary) / "dataset"
        staging.mkdir()
        export_tables(staging / "observations", dataset.observations, OBSERVATION_SCHEMA)
        export_tables(staging / "ground_truth", dataset.ground_truth, TRUTH_SCHEMA)
        write_json(staging / "ground_truth" / "summary.json", scenario_summary(dataset))
        write_json(
            staging / "data_dictionary.json",
            {
                "schema_version": GENERATOR_VERSION,
                "observations": {name: asdict(spec) for name, spec in OBSERVATION_SCHEMA.items()},
                "ground_truth": {name: asdict(spec) for name, spec in TRUTH_SCHEMA.items()},
                "csv_conventions": {
                    "encoding": "UTF-8",
                    "delimiter": ",",
                    "arrays": "JSON-encoded cells",
                    "null": "empty cell",
                },
                "timestamps": "ISO 8601 UTC, second precision",
            },
        )
        metadata = {
            "dataset_id": dataset.dataset_id,
            "generator_version": GENERATOR_VERSION,
            "factory": FACTORY_NAME,
            "synthetic": True,
            "python_version": platform.python_version(),
            "numpy_version": np.__version__,
            "config": dataset.config.model_dump(mode="json"),
            "stages": [
                {"stage_number": number, "operation": stage.name}
                for number, stage in enumerate(STAGES, 1)
            ],
            "observation_rows": {name: len(rows) for name, rows in dataset.observations.items()},
            "ground_truth_rows": {name: len(rows) for name, rows in dataset.ground_truth.items()},
            "observed_summary": observation_summary(dataset),
            "observation_directory": "observations",
            "ground_truth_directory": "ground_truth",
            "sha256": file_hashes(staging),
        }
        write_json(staging / "metadata.json", metadata)
        if destination.exists():
            raise FileExistsError(f"Dataset destination already exists: {destination}")
        staging.rename(destination)
    return metadata
