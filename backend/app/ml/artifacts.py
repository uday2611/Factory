"""Versioned local model artifacts and atomic activation."""

import hashlib
import json
import platform
import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from uuid import uuid4

import joblib
import numpy as np
import pandas as pd
import sklearn

from app.ml.baseline import OPERATING_RANGES
from app.ml.features import (
    FEATURE_DESCRIPTIONS,
    FEATURE_SCHEMA_VERSION,
    STAGE_FEATURES,
    STAGE_NAMES,
    SUPERVISED_FEATURES,
)
from app.ml.training import (
    MODEL_ALGORITHM_VERSION,
    MODEL_FORMAT_VERSION,
    DataSplit,
    LabeledBatch,
    TrainedModels,
)


class ModelUnavailable(RuntimeError):
    pass


def write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def split_records(examples: list[LabeledBatch]) -> list[dict]:
    return [
        {
            "batch_code": row.snapshot.batch_code,
            "material_lot": row.snapshot.lot_code,
            "prediction_at": row.snapshot.prediction_at.isoformat() + "Z",
            "inspection_at": row.inspection_at.isoformat() + "Z",
            "inspection_code": row.inspection_code,
            "observed_defect": row.label,
        }
        for row in examples
    ]


def summarize(examples: list[LabeledBatch]) -> dict:
    return {
        "batches": len(examples),
        "defects": sum(example.label for example in examples),
        "material_lots": len({example.snapshot.lot_code for example in examples}),
    }


def save_artifacts(
    directory: Path,
    models: TrainedModels,
    split: DataSplit,
    evaluation: dict,
    total_batches: int,
) -> dict:
    """Publish an immutable version directory, then atomically activate it."""
    directory.mkdir(parents=True, exist_ok=True)
    artifact_id = f"run-{uuid4().hex}"
    with tempfile.TemporaryDirectory(prefix=".training-", dir=directory) as temp:
        temporary = Path(temp)
        bundle = temporary / "bundle"
        bundle.mkdir()
        joblib.dump(models, bundle / "models.joblib", compress=3)
        write_json(bundle / "evaluation.json", evaluation)
        write_json(
            bundle / "split.json",
            {
                "train": split_records(split.train),
                "test": split_records(split.test),
                "purged": split_records(split.purged),
            },
        )
        metadata = {
            "artifact_id": artifact_id,
            "format_version": MODEL_FORMAT_VERSION,
            "algorithm_version": MODEL_ALGORITHM_VERSION,
            "model_version": models.model_version,
            "dataset_version": models.dataset_version,
            "trained_at": datetime.now(UTC).isoformat(),
            "training_config": models.config.model_dump(),
            "feature_schema": {
                "version": FEATURE_SCHEMA_VERSION,
                "stage_features": {
                    str(stage): {"name": STAGE_NAMES[stage], "features": fields}
                    for stage, fields in STAGE_FEATURES.items()
                },
                "supervised_features": list(SUPERVISED_FEATURES),
                "descriptions": FEATURE_DESCRIPTIONS,
                "operating_ranges": OPERATING_RANGES,
            },
            "split": {
                "strategy": "chronological prediction holdout, "
                "material-lot purge, label-time purge",
                "test_begins_at": split.boundary.isoformat() + "Z",
                "database_batches": total_batches,
                "eligible_batches": len(split.train) + len(split.test) + len(split.purged),
                "train": summarize(split.train),
                "test": summarize(split.test),
                "purged": summarize(split.purged),
            },
            "versions": {
                "python": platform.python_version(),
                "scikit_learn": sklearn.__version__,
                "numpy": np.__version__,
                "pandas": pd.__version__,
                "joblib": joblib.__version__,
            },
            "files": {
                name: sha256_file(bundle / name)
                for name in ("models.joblib", "evaluation.json", "split.json")
            },
        }
        write_json(bundle / "metadata.json", metadata)
        bundle.rename(directory / artifact_id)
        pointer = temporary / "active.json"
        write_json(pointer, {"artifact_id": artifact_id})
        pointer.replace(directory / "active.json")
    return metadata


@dataclass(frozen=True)
class LoadedArtifact:
    models: TrainedModels
    metadata: dict
    evaluation: dict


class ModelRegistry:
    """Load only the locally generated, active model bundle.

    Joblib files are trusted local artifacts created by the training CLI. API
    clients cannot upload artifacts or control artifact paths.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.lock = Lock()
        self.cached: LoadedArtifact | None = None

    def active(self) -> LoadedArtifact:
        with self.lock:
            try:
                pointer = read_json(self.directory / "active.json")
                artifact_id = pointer["artifact_id"]
                if (
                    not isinstance(artifact_id, str)
                    or re.fullmatch(r"run-[a-f0-9]{32}", artifact_id) is None
                ):
                    raise ModelUnavailable("Invalid active model reference")
                if self.cached is not None and self.cached.metadata["artifact_id"] == artifact_id:
                    return self.cached
                directory = self.directory / artifact_id
                metadata = read_json(directory / "metadata.json")
                if (
                    metadata["artifact_id"] != artifact_id
                    or metadata["format_version"] != MODEL_FORMAT_VERSION
                    or metadata["algorithm_version"] != MODEL_ALGORITHM_VERSION
                    or metadata["versions"]["scikit_learn"] != sklearn.__version__
                    or metadata["feature_schema"]["version"] != FEATURE_SCHEMA_VERSION
                    or metadata["feature_schema"]["supervised_features"]
                    != list(SUPERVISED_FEATURES)
                ):
                    raise ModelUnavailable(
                        "The active model is incompatible; retrain with this environment"
                    )
                for name in ("models.joblib", "evaluation.json", "split.json"):
                    if sha256_file(directory / name) != metadata["files"][name]:
                        raise ModelUnavailable(
                            "The active model artifact failed integrity validation"
                        )
                models = joblib.load(directory / "models.joblib")
                if (
                    not isinstance(models, TrainedModels)
                    or models.model_version != metadata["model_version"]
                    or models.dataset_version != metadata["dataset_version"]
                ):
                    raise ModelUnavailable("The active model does not match its metadata")
                self.cached = LoadedArtifact(
                    models, metadata, read_json(directory / "evaluation.json")
                )
                return self.cached
            except FileNotFoundError as exc:
                raise ModelUnavailable(
                    "No trained model is available. Run the Phase 4 training CLI."
                ) from exc
            except (OSError, ValueError, KeyError, TypeError, EOFError) as exc:
                raise ModelUnavailable("The active model bundle could not be loaded") from exc
