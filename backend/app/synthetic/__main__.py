"""Command-line entry point for generating a complete synthetic dataset."""

import argparse
import json
import sys
from pathlib import Path

from app.config import PROJECT_ROOT
from app.synthetic.config import GeneratorConfig
from app.synthetic.export import export_dataset
from app.synthetic.generator import generate_dataset


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a seeded NovaForge factory dataset.")
    parser.add_argument("--config", type=Path, help="JSON configuration file (optional).")
    parser.add_argument("--seed", type=int, help="Override the random seed.")
    parser.add_argument("--batches", type=int, help="Override the number of production batches.")
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "demo",
        help="New output directory (default: data/demo).",
    )
    args = parser.parse_args(argv)
    try:
        config = (
            GeneratorConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
            if args.config
            else GeneratorConfig()
        )
        values = config.model_dump()
        if args.seed is not None:
            values["seed"] = args.seed
        if args.batches is not None:
            values["batch_count"] = args.batches
        config = GeneratorConfig.model_validate(values)
        if args.output.exists():
            raise FileExistsError(f"Dataset destination already exists: {args.output.resolve()}")
        metadata = export_dataset(generate_dataset(config), args.output)
    except (OSError, ValueError, OverflowError) as exc:
        print(f"Dataset generation failed: {exc}", file=sys.stderr)
        return 1

    print(f"Generated synthetic dataset at {args.output.resolve()}")
    print(json.dumps(metadata["observed_summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
