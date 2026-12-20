"""Train and activate an offline FactoryTrace model bundle."""

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import PROJECT_ROOT, Settings
from app.database import Database
from app.ml.artifacts import save_artifacts
from app.ml.evaluation import evaluate
from app.ml.features import extract_features
from app.ml.training import TrainingConfig, fit_models, label_examples, split_examples


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train FactoryTrace pre-inspection models.")
    parser.add_argument("command", choices=["train"])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--test-fraction", type=float, default=0.20)
    parser.add_argument("--contamination", type=float, default=0.12)
    parser.add_argument("--isolation-trees", type=int, default=100)
    parser.add_argument("--random-forest-trees", type=int, default=160)
    parser.add_argument("--risk-threshold", type=float, default=0.50)
    parser.add_argument("--latency-samples", type=int, default=32)
    parser.add_argument("--model-dir", type=Path, help="Override the configured artifact directory")
    truth = parser.add_mutually_exclusive_group()
    truth.add_argument(
        "--truth-file",
        type=Path,
        default=PROJECT_ROOT / "data/demo/ground_truth/batch_truth.json",
        help="Optional stage/negative-control labels for post-prediction evaluation",
    )
    truth.add_argument("--without-truth", action="store_true")
    args = parser.parse_args(argv)
    database = None
    try:
        config = TrainingConfig(
            seed=args.seed,
            test_fraction=args.test_fraction,
            contamination=args.contamination,
            isolation_trees=args.isolation_trees,
            random_forest_trees=args.random_forest_trees,
            risk_threshold=args.risk_threshold,
            latency_samples=args.latency_samples,
        )
        settings = Settings()
        database = Database(settings.database_url)
        database.initialize()
        with database.read_lock(), database.session_factory() as session:
            session.execute(text("BEGIN"))
            snapshots = extract_features(session)
            split = split_examples(label_examples(session, snapshots), config)
        print(
            f"Eligible batches: {len(split.train) + len(split.test) + len(split.purged)}; "
            f"train: {len(split.train)}; purged: {len(split.purged)}; held out: {len(split.test)}",
            flush=True,
        )
        models = fit_models(split, config)
        evaluation = evaluate(models, split, None if args.without_truth else args.truth_file)
        directory = (args.model_dir or settings.model_dir).resolve()
        metadata = save_artifacts(directory, models, split, evaluation, len(snapshots))
        print(f"Activated model {metadata['model_version'][:16]} in {directory}", flush=True)
        print(json.dumps(evaluation, indent=2), flush=True)
    except (ValueError, OSError, SQLAlchemyError, KeyError) as exc:
        print(f"Training failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if database is not None:
            database.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
