"""Evaluate the fixed attribution method using only post-ranking simulation truth."""

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import text

from app.config import PROJECT_ROOT, Settings
from app.database import Database
from app.ml.artifacts import ModelRegistry
from app.rca.evaluation import evaluate


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate FactoryTrace RCA on the active holdout.")
    parser.add_argument("command", choices=["evaluate"])
    parser.add_argument(
        "--truth-file", type=Path, default=PROJECT_ROOT / "data/demo/ground_truth/batch_truth.json"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    settings = Settings()
    db = Database(settings.database_url)
    try:
        if args.output.exists():
            raise FileExistsError("Choose a new evaluation output path")
        artifact = ModelRegistry(settings.model_dir).active()
        db.initialize()
        with db.session_factory() as session:
            session.execute(text("BEGIN"))
            results = evaluate(
                session,
                artifact,
                settings.model_dir / artifact.metadata["artifact_id"] / "split.json",
                args.truth_file,
            )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(results, handle, indent=2, ensure_ascii=False, allow_nan=False)
            handle.write("\n")
        print(
            json.dumps(
                {key: value for key, value in results.items() if key != "predictions"}, indent=2
            ),
            flush=True,
        )
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"RCA evaluation failed: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
