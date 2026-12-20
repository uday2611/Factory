# FactoryTrace AI

**Team Nova · HACKDAY 2.0 · IND06 · Industry 4.0 & Manufacturing**

![FactoryTrace AI responsive overview UI design preview](docs/assets/factorytrace-overview.gif)

*Responsive UI design preview (Figma wireframe: 1440 px desktop, 1200 px laptop, 768 px tablet, and 390 px mobile). Live running metrics, charts, stages, and incident rows are populated exclusively from the backend `/api/factory/overview` API.*

FactoryTrace AI will connect fragmented synthetic manufacturing records, reconstruct production
lineage, detect anomalous operating conditions, and rank plausible defect root causes with
traceable evidence.

Phases 0–7 provide the application foundation, seeded synthetic NovaForge Components dataset,
transactional CSV/JSON ingestion, a unified manufacturing database API, directed production
lineage, stage anomaly models, pre-inspection defect-risk predictions, and audited root-cause
investigations with ranked evidence-backed hypotheses, an interactive enterprise frontend,
human review and cross-batch impact analysis.
See
[implementation status](IMPLEMENTATION_STATUS.md) for verification results and planned phases.

## Quick start on Windows

Prerequisites are Node.js 22.12+ with npm and `uv` on PATH. uv can provision Python 3.12
automatically. An internet connection is needed for the first dependency installation.

From this project directory in Command Prompt or PowerShell:

```bat
setup.bat
start.bat
```

In PowerShell, use `.\setup.bat` and `.\start.bat`.

Open [the frontend](http://127.0.0.1:5173), [the health API](http://127.0.0.1:8000/api/health),
or [interactive API documentation](http://127.0.0.1:8000/docs). Press Ctrl+C in the launcher
to stop both local services and confirm with Y if Windows displays a batch termination prompt.

## Manual development setup

Copy `.env.example` to `.env` if it does not exist. Install the locked dependencies:

```sh
uv sync --project backend --locked --python 3.12
cd frontend
npm ci
```

From the repository root, run the following in separate terminals:

```sh
uv run --project backend --locked uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```sh
cd frontend
npm run dev
```

## Docker

With Docker Engine and Docker Compose v2 installed, run from the repository root:

```sh
docker compose up --build
```

Open [the containerized frontend](http://127.0.0.1:8080). The backend is published at
http://127.0.0.1:8000. SQLite persists in a named Docker volume across container restarts.
Use `docker compose down` to stop the services.

## Configuration

The root `.env.example` lists supported variables. Copy it to `.env` and edit local values
as needed. Process environment variables take precedence. Both services use local defaults.
There are no external API keys or runtime network services.

| Variable | Default | Purpose |
| --- | --- | --- |
| `FACTORYTRACE_DATABASE_URL` | `data/runtime/factorytrace.db` (absolute SQLite URL) | Backend database |
| `FACTORYTRACE_LOG_LEVEL` | `INFO` | Backend log severity |
| `FACTORYTRACE_CORS_ORIGINS` | Localhost and 127.0.0.1 on port 5173 | Allowed browser origins (JSON array) |
| `FACTORYTRACE_DEMO_DATA_DIR` | `data/demo/observations` | Directory of bundled demo input JSON files |
| `FACTORYTRACE_MODEL_DIR` | `data/runtime/models` | Locally trained versioned model artifacts |
| `FACTORYTRACE_IMPORT_MAX_FILE_BYTES` | `8388608` (8 MiB) | Per-file import limit |
| `FACTORYTRACE_IMPORT_MAX_REQUEST_BYTES` | `33554432` (32 MiB) | Combined upload limit including multipart overhead |
| `FACTORYTRACE_IMPORT_MAX_ROWS` | `100000` | Maximum source records per import |
| `BACKEND_HOST` | `127.0.0.1` | Local launcher bind address |
| `BACKEND_PORT` | `8000` | Local launcher and Compose host port |
| `FRONTEND_PORT` | `5173` | Local Vite port |
| `VITE_API_BASE_URL` | `/api` | Frontend HTTP API base |
| `VITE_PROXY_TARGET` | `http://127.0.0.1:8000` (uses BACKEND_PORT) | Vite development proxy target |
| `WEB_PORT` | `8080` | Compose frontend host port |

Docker fixes the backend database to the persistent volume path, mounts the demo observations
read-only, and serves the frontend with a same-origin Nginx proxy. Nginx has a 32 MiB upload
cap. Variables prefixed with `VITE_` are public client settings.

## Health API

`GET /api/health` executes a SQLite connection probe. With a working database it replies
with HTTP 200:

```json
{"status":"ok","service":"factorytrace-ai","database":"connected"}
```

When a running backend cannot connect to the database, it returns HTTP 503 with status
`degraded` and database `unavailable`. It logs the failure server-side. If database schema
initialization fails during startup, startup fails visibly.

## Synthetic manufacturing demo

The generated [demo dataset](data/demo/metadata.json) includes 2,400 batches across six
production stages, linked equipment, material, sensor, maintenance, and inspection records.
Planted cause labels and latent simulation values are available in the separate
`data/demo/ground_truth/` evaluation directory. The manufacturing observations are in
`data/demo/observations/` as CSV and JSON.

After setup, generate an equivalent dataset in a new directory:

```sh
uv run --project backend --locked python -m app.synthetic --config data/generator_config.example.json --output data/demo-copy
```

To change the seed and batch count:

```sh
uv run --project backend --locked python -m app.synthetic --seed 123 --batches 3000 --output data/demo-seed-123
```

Each output includes metadata, checksums, and a field-level data dictionary. The destination
must be a new directory. See [generation mechanism and configuration](docs/SYNTHETIC_DATA.md).
The generator is an offline CLI. Import the supplied default data with the application running:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/demo/load
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/data/status
```

The demo loader is idempotent. Repeated calls report duplicate source records instead of
inserting them. The current local verification database already contains the full default demo.
Fresh database installations can load it with the endpoint above.

## Manufacturing API

Open [Swagger UI](http://127.0.0.1:8000/docs) for interactive request and response schemas.

```powershell
curl.exe "http://127.0.0.1:8000/api/batches?page=1&page_size=20&outcome=fail"
curl.exe "http://127.0.0.1:8000/api/machines?stage_id=4"
curl.exe "http://127.0.0.1:8000/api/inspections?outcome=fail"
curl.exe -X POST "http://127.0.0.1:8000/api/data/import" -F "files=@data/demo/observations/material_lots.csv"
```

Upload multiple linked observation files in one multipart request for a new dataset. See
[the ingestion and API documentation](docs/API.md) for accepted filenames, missing-value and
duplicate behavior, limits, filters, pagination, and response contracts.

## Production lineage

Explore the demonstrated failed batch from the verified default demo database:

```powershell
curl.exe "http://127.0.0.1:8000/api/lineage/BAT-496d62e89cb45a33bb4fbf0d402eef40"
curl.exe "http://127.0.0.1:8000/api/lineage/BAT-496d62e89cb45a33bb4fbf0d402eef40?direction=both&related_limit=3"
curl.exe "http://127.0.0.1:8000/api/batches/BAT-496d62e89cb45a33bb4fbf0d402eef40/related?page_size=3"
curl.exe "http://127.0.0.1:8000/api/graph/explore?batch_id=1011&node_id=production_batch:1011&depth=1"
```

Lineage uses a NetworkX directed graph reconstructed from persisted observations at the
investigation cutoff. Graph responses contain Cytoscape-compatible node and edge
elements and references to original source records. See [lineage API and graph semantics](docs/LINEAGE.md)
and the [actual exported backward trace](docs/examples/lineage-demo.json).

## Machine learning and evaluation

The current local database has a trained, active model bundle. On a fresh installation,
load the synthetic demo, then train the models from the project root:

```powershell
uv run --project backend --locked python -m app.ml train --seed 42 --test-fraction 0.20
```

The training CLI saves preprocessing pipelines, Isolation Forest models, a Random Forest
classifier, model configuration, dataset fingerprint, split manifest and actual evaluation
metrics under `data/runtime/models/`. Each successful run atomically activates its artifacts.
The optional `--without-truth` argument omits simulation-label evaluation while retaining
observed inspection evaluation.

With the application running:

```powershell
curl.exe "http://127.0.0.1:8000/api/anomalies/BAT-e3ab4c8ab4c6535985cc71874b4d04d0"
curl.exe "http://127.0.0.1:8000/api/defect-risk/BAT-e3ab4c8ab4c6535985cc71874b4d04d0"
curl.exe "http://127.0.0.1:8000/api/evaluation/metrics"
```

See [machine learning and evaluation](docs/ML.md) for the feature contract, leakage prevention,
threshold definitions, measured held-out performance and inference explanation method.
The [exported evaluation response](docs/examples/ml-evaluation.json) contains the actual
metrics for the default trained bundle.

## Explainable defect investigations

With the synthetic demo loaded and the local model bundle trained, the investigation API
ranks observed upstream deviations and associations at the defective inspection cutoff.
It records score contributions, supporting and conflicting evidence, source identifiers,
uncertainty, and human verification procedures. Scores express relative evidence support.

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/incidents?page_size=5"
$investigation = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/investigations -ContentType 'application/json' -Body (@{batch_id=1987} | ConvertTo-Json)
$investigation.candidates | Select-Object rank, name, score, actionable
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/investigations/$($investigation.id)/graph"
```

Repeat the investigation for batches 1941 (material) and 1994 (multi-factor). Exact-repeat
requests return the existing persisted analysis. The investigation and graph are retrievable
by their assigned ID. See [root-cause method and evaluation](docs/RCA.md), the
[actual holdout report](docs/examples/rca-evaluation.json), and the
[three demonstrated investigations](docs/examples/rca-investigations.json).

To reproduce the RCA evaluation with the active demo model, choose a new filename for the report.

```powershell
uv run --project backend --locked python -m app.rca evaluate --output docs/examples/rca-evaluation-new.json
```

## Initial checks

Run these from the repository root:

```sh
uv run --project backend --locked pytest -c backend/pyproject.toml tests/backend
uv run --project backend --locked ruff check --config backend/pyproject.toml backend/app tests/backend scripts
uv run --project backend --locked ruff format --check --config backend/pyproject.toml backend/app tests/backend scripts
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

Playwright starts isolated services on ports 8001 and 5174 and uses an in-memory database.
The browser installation is required only for end-to-end tests.

To reuse a project-local Chromium installation on Windows, set
`$env:PLAYWRIGHT_BROWSERS_PATH = (Resolve-Path ..\.cache\ms-playwright).Path`
from the frontend directory before running `npm run test:e2e`.

## Enterprise workspace and digital twin

Open the frontend after starting the application. The global batch search accepts a numeric
database ID or an observation code. Load the demo using the top navigation or Data Management.
The Factory Overview uses the actual aggregate endpoint and plots the observed unit defect
rate across the 14 calendar days ending on the latest recorded inspection. Select any
manufacturing stage to view its latest recorded telemetry, associated machines, recent
threshold flags and run records. Production Explorer provides server-side filters and
pagination, a timeline, per-parameter charts and recorded quality results. Batch details
can retrieve directed lineage and create or read audited investigations when the model
bundle is available. Data Management accepts linked CSV/JSON files, displays the import
validation response and downloads CSV headers or synthetic JSON samples from the backend.

The workspace labels its data as simulated and shows recorded timestamps. It does not
generate a live sensor stream. The machine anomaly metric describes operating-range flags
on each machine's latest recorded run, and inspections display their observed outcomes.
See [frontend and digital twin](docs/FRONTEND.md) for precise metric definitions and workflows.

Open Investigation Workspace from the sidebar to select an incident and inspect the saved
graph, source records, hypotheses and review status. Open Impact Analysis from an investigation
to compare shared-resource batches and adjustable hypothetical inspection budgets.
See [investigation workspace and impact](docs/INVESTIGATION_WORKSPACE.md) for the priority rules and assumptions.

## Repository layout

| Directory | Responsibility |
| --- | --- |
| `frontend/` | React, TypeScript, Vite, Tailwind, shadcn/ui components, browser tests |
| `backend/` | FastAPI app, settings, SQLAlchemy schema, synthetic generator, package lock |
| `data/` | Synthetic demo datasets, generator configuration and ignored SQLite runtime data |
| `scripts/` | Local process launcher |
| `tests/` | Backend integration, schema and generator tests |
| `docs/` | System architecture, data model and simulation documentation |

Read [the architecture](docs/ARCHITECTURE.md), [project conventions](AGENTS.md), and
[implementation status](IMPLEMENTATION_STATUS.md) before beginning another phase.

## Reporting, guided demo and validation

Open **Model analytics** and **Guided investigation** from the sidebar. The three default cases use real synthetic batch identifiers, actual lineages, saved audits, impact and the what-if inspection-budget calculator. Download PDF and CSV outputs from the guided workflow or the investigation workspace. The local structured evidence copilot requires no credentials. See [demo walkthrough](docs/DEMO_WALKTHROUGH.md) and [complete verification report](docs/VALIDATION_REPORT.md).
