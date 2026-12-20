# Synthetic manufacturing data

All manufacturing records used by this project must be synthetic. Do not put real
operator identities, confidential factory logs, customer data, or credentials here.

- `runtime/` holds the local SQLite database and is ignored by Git.
- Phase 2 imports the demo observations into the normalized SQLite database. With the backend
  running, call `POST /api/demo/load` to populate a fresh database. The endpoint safely
  recognizes previously imported records.
- `demo/` is the default reproducible, synthetic NovaForge Components dataset (seed 42,
  2,400 production batches). Its `observations/` directory contains ten linked tables as
  CSV and JSON. The `ground_truth/` directory contains simulation-only labels.
- `demo/metadata.json` contains seed, configuration, observed statistics, record counts,
  dataset identity and SHA-256 checksums.
- `demo/data_dictionary.json` describes every field, unit, primary key and foreign key.
- `generator_config.example.json` is a complete editable generator configuration.

Run `uv run --project backend --locked python -m app.synthetic --config data/generator_config.example.json --output data/demo-copy`
from the project root to regenerate the default dataset into a new directory. See
[the generation mechanism](../docs/SYNTHETIC_DATA.md) for the simulated relationships,
scenario definitions, export structure, and evaluation boundaries.
See [the ingestion API](../docs/API.md) for uploading CSV/JSON files.
