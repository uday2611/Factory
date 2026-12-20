# FactoryTrace AI implementation status

Team Nova · HACKDAY 2.0 · IND06

## Phase tracker

| Phase | Scope | Status |
| --- | --- | --- |
| 0 | Project foundation, environment, database schema, health API, packaging, documentation, checks | Complete |
| 1 | Deterministic synthetic dataset generation, validation, exports, and documentation | Complete |
| 2 | Data ingestion, unified manufacturing database, and read APIs | Complete |
| 3 | Directed production lineage, temporal tracing, and graph APIs | Complete |
| 4 | Machine learning, threshold baselines, anomaly detection, and defect risk | Complete |
| 5 | Explainable root-cause ranking, audited investigations, and evaluation | Complete |
| 6 | Enterprise frontend and manufacturing digital twin | Complete |
| 7 | Investigation workspace and cross-batch impact analysis | Complete |
| 8 | Scoped what-if and credential-free copilot prerequisites from Phase 10 request | Implemented |
| 9 | Reporting and guided demo | Complete |
| 10 | Complete verification | Complete |

## Phase 0 deliverables

- React/TypeScript/Vite frontend, Tailwind CSS, local shadcn/ui components and presentation dependencies.
- FastAPI/Pydantic backend with a live SQLite health probe and SQLAlchemy schema.
- Locked Python and Node dependency sets including the analytics libraries.
- Environment example, Dockerfiles, Compose configuration, Windows launch scripts, coding conventions.
- Architecture and operating documentation, isolated Pytest, Vitest and Playwright test cases.

## Phase 0 verification results

Phase 0 was verified on Windows using Python 3.12.14, Node.js 24.13.0, and npm 11.6.2.
The project-local Python and Chromium installations and the dependency caches are ignored
by Git.

| Check | Result |
| --- | --- |
| Python and npm dependency installation, lockfiles | Passed |
| Pandas, NumPy, scikit-learn and NetworkX imports | Passed |
| Pytest | 9/9 passed (health 200 and 503, OpenAPI, schema, constraints, settings) |
| Ruff lint and formatter | Passed |
| ESLint | Passed |
| TypeScript typecheck | Passed |
| Vitest | 4/4 passed (healthy, degraded, failed/retry, malformed response) |
| Vite production build | Passed |
| Playwright Chromium | 1/1 passed (browser, Vite proxy, live API, in-memory SQLite) |
| Windows setup.bat | Passed using cached dependencies (offline) |
| Windows start.bat | Passed. Both services launched on alternate loopback ports; direct and proxied health returned HTTP 200, frontend returned HTTP 200, and the empty persistent database contained all 14 schema tables. |
| Docker image builds and Compose runtime | Unverified because Docker is not installed on the verification machine. Configuration files are present. |

Initial Pytest and Vite/Vitest runs encountered filesystem sandbox access restrictions.
The backend suite passed with a project-local temporary directory. Frontend checks passed
with approved access for esbuild to resolve its configuration. All functional checks
listed as passed above are based on completed reruns.

Dependency installation reported upstream deprecation warnings for ESLint 9 and a jsdom
transitive dependency. Pytest reported Starlette's HTTPX test-client deprecation warning.
These are dependency maintenance items. The completed checks succeeded.

## Phase 1 deliverables

- `backend/app/synthetic/` contains the seeded generation CLI, six-stage factory simulator,
  export contracts, integrity validation, and separate latent ground-truth generation.
- `data/generator_config.example.json` provides validated default configuration.
- `data/demo/` contains the complete default seed-42 CSV/JSON observation and ground-truth
  exports, field-level data dictionary, metadata, and file hashes.
- `docs/SYNTHETIC_DATA.md` documents the factory schedule, process distributions,
  risk formula, negative controls, reproducibility, and evaluation boundaries.
- `tests/backend/test_synthetic.py` contains 19 generator tests covering the new behavior.

### Actual demo dataset statistics

Generated using Python 3.12.14 and the locked NumPy dependency. Dataset ID
`3d229676-80cf-51b8-b996-7ece04a7cf05`, seed 42. Releases begin
2025-01-01 06:00 UTC and the final batch completes 2025-02-20 12:01:27 UTC.

| Observation table | Rows |
| --- | ---: |
| Material lots | 601 |
| Machines | 17 |
| Production batches | 2,400 |
| Production runs | 14,400 |
| Furnace temperature logs | 9,600 |
| Cooling measurements | 9,600 |
| Machine vibration and wear | 9,600 |
| Assembly measurements | 9,600 |
| Maintenance history | 488 |
| Inspection results | 2,400 |
| **Total observations** | **58,706** |
| Separate ground-truth rows | 2,400 |

| Scenario | Batches | Failed | Passed | Defective units |
| --- | ---: | ---: | ---: | ---: |
| Normal | 1,440 | 7 | 1,433 | 8 |
| A — Furnace | 120 | 86 | 34 | 163 |
| B — Cooling | 120 | 78 | 42 | 139 |
| C — Wear | 120 | 98 | 22 | 202 |
| D — Material | 120 | 92 | 28 | 187 |
| E — Assembly | 120 | 88 | 32 | 170 |
| F — Multiple factors | 120 | 116 | 4 | 511 |
| Negative controls | 240 | 0 | 240 | 0 |
| **Total** | **2,400** | **565** | **1,835** | **1,380** |

Batch failure rate is 23.54%. There are 277,393 inspected units. All negative controls
contain an unusual observed reading and passed inspection.

### Phase 1 verification results

| Check | Result |
| --- | --- |
| Default demo CLI generation | Passed; 25 files, 58,706 observations and 2,400 truth records |
| CLI configuration overrides | Passed; separate seed-314, 37-batch dataset generated using the example configuration and command-line overrides |
| Manifest verification | Passed; 24/24 SHA-256 checksums |
| CSV/JSON consistency | Passed; compared every exported record and field |
| Full default dataset regeneration | Passed; independently regenerated observations and truth match the persisted JSON records exactly |
| Pytest (Phase 0 and Phase 1) | 28/28 passed, including 19 new generator cases |
| Ruff lint and formatter | Passed; 17 Python files formatted |
| ESLint, TypeScript, Vite production build | Passed |
| Vitest | 4/4 passed |
| Playwright | Phase 0 smoke test passed; Phase 1 left frontend-to-backend behavior unchanged |
| Docker | Runtime remains unverified; Docker is unavailable |

The existing Starlette HTTPX test-client deprecation warning appeared during Pytest.
No dependencies, database schema, or service contracts changed.

## Phase 2 deliverables

- Additive schema-version-2 migration preserves the existing Phase 0 schema and records,
  seeds six manufacturing stages, adds maintenance events, introduces normalized
  manufacturing fields and foreign keys, and retains the investigation/provenance tables.
- `backend/app/ingestion/` implements bounded multipart upload handling, CSV/JSON schema
  validation, missing-value handling, timestamp normalization, source hashing, duplicate
  and missing-reference reporting, and all-or-nothing transactional imports.
- `backend/app/routes.py`, `queries.py`, and `schemas.py` provide the nine requested endpoints
  with typed responses, search, filtering, pagination, and direct batch details.
- `docs/API.md` documents the API, upload contracts, error handling, and database migration.
- `tests/backend/test_ingestion.py` adds 27 integration and unit test cases.
- `python-multipart` is included in the locked Python dependencies. Docker Compose mounts
  the observation directory read-only and the frontend proxy accepts up to 32 MiB requests.

### Actual Phase 2 local database statistics

The existing empty Phase 0 database at `data/runtime/factorytrace.db` was migrated and
populated through `POST /api/demo/load` with the Phase 1 seed-42 data.

| Database record type | Stored rows |
| --- | ---: |
| Material lots | 601 |
| Machines | 17 |
| Manufacturing stages | 6 |
| Production batches | 2,400 |
| Process events | 14,400 |
| Scalar sensor measurements | 105,600 |
| Maintenance events | 488 |
| Inspection results | 2,400 |
| Observed defect records | 565 |
| Investigations | 0 |
| Original source records | 58,706 |

There are 277,393 inspected units and 1,380 defective units, with 1,835 passing and
565 failing inspections. Ground-truth imports remain zero.

### Phase 2 verification results

| Check | Measured result |
| --- | --- |
| Initial persistent demo import | HTTP 200; 58,706 inserted, 0 duplicates, 0 invalid; 7.08 seconds |
| Repeat persistent demo import | HTTP 200; 0 inserted, 58,706 duplicates; 2.07 seconds |
| Full CSV multipart upload of the same demo | HTTP 200; 58,706 duplicates, 0 inserts, 0 invalid; unchanged database counts |
| All requested endpoints | HTTP 200 on the real imported database via TestClient, using the two POST endpoints and all seven GET endpoints |
| Batch detail | 6 process events, 44 sensor values, 1 inspection, material lot reference |
| SQLite integrity check and foreign keys | Schema version 2, 16 tables, `integrity_check=ok`, zero foreign-key violations |
| Application restart | Persistent counts and status verified |
| Pytest (Phases 0–2) | 55/55 passed, 27 new ingestion/API cases |
| Ruff lint and format | Passed; 26 Python files formatted |
| Python lockfile | `uv lock --check --offline` passed |
| ESLint, TypeScript, production build | Passed |
| Vitest | 4/4 passed |
| Playwright Chromium | 1/1 passed |
| Docker runtime | Unverified; Docker unavailable |

The existing Starlette HTTPX test-client deprecation warning remains. API latency above is
a local measured observation and will vary by hardware and database contents.

## Phase 3 deliverables

- `backend/app/lineage/` constructs a directed NetworkX MultiDiGraph from the existing
  ingested manufacturing database, with eight node types, source-record-backed relationships,
  explicit input/output transformations, and ordered production events.
- The graph provides backward tracing, directed explicit downstream paths, shared material,
  machine and production-window matches, evidence IDs, temporal cutoffs, and bounded subgraphs.
  Sensor-anomaly nodes are actual observed threshold flags that use documented synthetic
  process tolerances. Statistical anomaly modeling remains future work.
- `GET /api/lineage/{batch_id}`, `GET /api/batches/{batch_id}/related`, and
  `GET /api/graph/explore` expose typed read-only graph endpoints.
- `docs/LINEAGE.md` documents the graph, directions, temporal rules, API and actual lineage
  demonstration. `docs/examples/` contains two verified Cytoscape-compatible responses.
- `tests/backend/test_lineage.py` adds 18 test cases for graph direction, source integrity,
  temporal filtering, explicit downstream paths, shared resources, disconnections,
  cycle handling, bounded graph exploration, and synthetic-data integration.
- The frontend scope text reflects the available lineage API. No database schema or
  dependency changes were needed.

### Real Phase 3 demonstration

Demonstrated batch `BAT-496d62e89cb45a33bb4fbf0d402eef40` (ID 1011) from the persisted
Phase 1/2 synthetic database. Final inspection ID 1011 recorded one defective unit
out of 121 at 2025-01-22 12:15:23 UTC. The backward trace contains all six chronological
production stages, one material lot, six machines, six prior maintenance records, four
measured furnace threshold flags, and the failing inspection.

| Actual graph output | Measured result |
| --- | ---: |
| Backward nodes | 31 |
| Backward directed edges | 36 |
| Original source evidence records | 25 |
| Related batches at defect cutoff | 959 |
| Combined focused nodes (3 related batches displayed) | 45 |
| Combined directed edges | 76 |
| Combined source evidence records | 39 |

The complete backward response was not truncated. The combined response intentionally
limits related batches to three. Both graphs loaded successfully in headless Cytoscape.js.
Database counts, schema and import timestamps remained unchanged after tracing.

### Phase 3 verification results

| Check | Measured result |
| --- | --- |
| Pytest (Phases 0–3) | 73/73 passed, including 18 new lineage cases |
| Ruff lint and format | Passed; 34 Python files formatted |
| ESLint, TypeScript, Vite production build | Passed |
| Vitest | 4/4 passed |
| Playwright Chromium | 1/1 passed |
| Real database lineage/related/explore endpoints | HTTP 200; complete six-stage trace, paginated related batch results, bounded machine neighborhood |
| Temporal and source integrity | Passed; future records excluded, edges have existing endpoints and original source IDs |
| Cytoscape.js headless compatibility | Passed; both demo graphs loaded at exact node/edge counts |
| Docker runtime | Unverified; Docker unavailable |

The existing Starlette HTTPX test-client deprecation warning remains. The graph snapshot
is rebuilt per request from the local database and returned in bounded views.

## Phase 4 deliverables

- `backend/app/ml/` provides the pre-inspection feature extractor, transparent stage
  operating ranges, five trained stage Isolation Forest models, Random Forest binary
  defect-risk assessment, training-only preprocessing, held-out evaluation and
  per-feature median-replacement explanations.
- Chronological holdout with material-lot and label-time purging preserves temporal and
  shared-lot separation. Inspection outcomes supply the supervised label after prediction.
  Simulation labels are used only for supplemental evaluation after predictions.
- `GET /api/anomalies/{batch_id}`, `GET /api/defect-risk/{batch_id}`, and
  `GET /api/evaluation/metrics` return the actual active-bundle results.
- `data/runtime/models/run-ace432c3e60941149e0d24771fef7d94/` contains
  the fitted pipelines, metadata, per-batch split manifest, evaluation results and
  SHA-256 checksums. The active pointer references this version.
- `docs/ML.md` documents the features, thresholds, split, evaluation, explanations and APIs.
  `docs/examples/ml-evaluation.json` is the actual recorded evaluation response.
- `tests/backend/test_ml.py` adds 12 tests for preprocessing, leakage prevention,
  reproducibility, persisted models, inference, explanations and negative-control evaluation.
- Joblib is explicitly declared and locked. Model artifacts remain in the ignored runtime
  directory. The existing manufacturing database and Phase 0–3 APIs remain operational.

### Actual training and split

The active bundle was trained on the imported 2,400-batch Phase 1/2 demonstration dataset
with seed 42, Isolation Forest contamination 0.12, 100 Isolation Forest trees per stage,
160 Random Forest trees, and the fixed risk threshold 0.50.

- Dataset fingerprint: `d28cebcd8c4ef0297ad4f5317ca87fc7313a5c9d5a93d26be612250968296f95`.
- Model version: `10fb481fe55944736f1ecbd87592ca27f85fb106ea2dc6bae7aaa72bc6dc5e58`.
- First held-out prediction: 2025-02-10 12:18:45 UTC.

| Partition | Batches | Observed defects | Material lots |
| --- | ---: | ---: | ---: |
| Training | 954 | 226 | 239 |
| Held out | 480 | 111 | 362 |
| Purged | 966 | 228 | 362 |

Verified all 2,400 unique split identities, zero shared train/test material lots and
training label availability strictly before the holdout boundary.

### Actual batch outcome benchmark

| Model | Precision | Recall | F1 | False-positive rate | TN / FP / FN / TP | Median latency (ms) | P95 (ms) |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| Threshold baseline | 44.76% | 100.00% | 0.6184 | 37.13% | 232 / 137 / 0 / 111 | 0.0115 | 0.0125 |
| Isolation Forest | 50.92% | 100.00% | 0.6748 | 29.00% | 262 / 107 / 0 / 111 | 41.6859 | 75.3484 |
| Random Forest | 81.54% | 95.50% | 0.8797 | 6.50% | 345 / 24 / 5 / 106 | 9.9167 | 13.7221 |

All use the same 480 held-out observed inspections. The threshold and Isolation Forest
batch flags are defect proxies for the comparison. Latency measures warm single-batch
scoring on 32 deterministic held-out samples, excluding database access, feature extraction,
artifact loading and counterfactual explanations.

| Stage | Planted perturbations/artifacts | Baseline F1 | Isolation Forest F1 |
| --- | ---: | ---: | ---: |
| Raw material reception | 30 | 0.9836 | 0.6905 |
| Furnace | 42 | 0.7500 | 0.9130 |
| Cooling | 38 | 0.9383 | 0.8261 |
| CNC machining | 48 | 0.7328 | 0.9057 |
| Assembly | 47 | 0.7231 | 0.9592 |

Post-prediction simulation truth matched all 480 held-out batches. Of 43 negative
controls, the threshold and Isolation Forest batch flags each identified 43 unusual
batches. Random Forest predicted zero of the 43 defect-free controls as defective.

### Phase 4 verification results

| Check | Measured result |
| --- | --- |
| Pytest (Phases 0–4) | 85/85 passed, including 12 new ML cases |
| Ruff lint and format | Passed; 45 Python files formatted |
| ESLint, TypeScript, Vite production build | Passed |
| Vitest | 4/4 passed |
| Playwright Chromium | 1/1 passed |
| Full split manifest | Passed; 2,400 unique records, zero train/test material-lot overlap, no late training labels |
| Artifact integrity | Passed; 3/3 SHA-256 hashes and active-bundle loading |
| Actual ML APIs | HTTP 200 for the active evaluation, five-stage anomalies, and defect-risk responses from two held-out demo batches |
| Partial prediction | Completed-stage anomaly response HTTP 200; premature full risk HTTP 409 |
| Persistence and reproducibility | Verified saved-model inference and fixed-seed split/prediction tests. Independently retrained the full demo and reproduced the same dataset/model versions, every one of 480 held-out risk probabilities, and all 2,400 stage anomaly scores exactly. |
| Existing database state | Same manufacturing counts and import timestamp after training and inference |
| Docker runtime | Unverified; Docker unavailable |

The existing Starlette HTTPX test-client deprecation warning remains. The evaluation
JSON contains exact metric and confusion-matrix values for the active model bundle.

## Phase 5 deliverables

- `backend/app/rca/` ranks material, furnace, cooling, tooling wear, assembly and
  maintenance-gap hypotheses from cutoff-compatible upstream lineage and observed features.
- The transparent score combines grouped sustained/peak deviations, eligible Isolation
  Forest evidence, temporal and stage relevance, disjoint shared-resource and historical
  comparison cohorts, evidence coverage, and local conflicts. Each candidate includes
  component values and weights, observed readings, original source IDs, peer batch IDs,
  uncertainty, and a human verification procedure. Scores express relative evidence support.
- `POST /api/investigations`, `GET /api/investigations/{id}`,
  `GET /api/investigations/{id}/graph`, and `GET /api/incidents` serve the actual database.
  Creation persists candidates, evidence stances, complete source-record references, model
  identity, scoring inputs, and a focused Cytoscape-compatible graph. Exact-repeat requests
  return the same fingerprint and investigation record. GET retrieves archived snapshots.
- Schema version 3 adds audit and graph fields, candidate details and evidence stance
  through a backward-compatible migration. Existing manufacturing records are preserved.
- `python -m app.rca evaluate` verifies the current observation dataset against the active
  ML bundle and generates all holdout rankings before reading separate ground truth.
- `docs/RCA.md` documents the method, scoring formula, evidence grouping, API, evaluation and
  limitations. `docs/examples/rca-evaluation.json`, `rca-investigations.json`, and
  `rca-investigation-graph.json` contain the actual exported results.
- `tests/backend/test_rca.py` adds ten tests for sustained vs transient deviations, correlated
  evidence grouping, signed associations, ranking explanations, persistence, idempotency,
  graph immutability, temporal model eligibility, maintenance evidence, incidents, evaluation
  leakage prevention and multi-factor recall.

### Actual held-out RCA evaluation

Method `rca-evidence-1.0.0` used the same Phase 4 active dataset/model versions and the
480-batch chronological, material-lot-disjoint holdout. All 480 batches were ranked before
truth access; all matched truth. There were 111 observed defects, including one with no
planted factor. Root-cause metrics use the 110 observed defects with planted factors.

| Metric | Measured result |
| --- | ---: |
| Top-1 accuracy | 100% (110/110) |
| Top-3 recall (macro over planted factors per batch) | 100% |
| Mean reciprocal rank | 1.000 |
| All planted factors recovered in top 3 | 110/110 |
| All planted factors recovered in top 3 for multi-factor cases | 20/20 |
| At least two planted factors recovered for multi-factor cases | 20/20 |
| Planted defective cases with at least one actionable hypothesis | 110/110 |
| Passing negative controls with any hypothesis | 43/43 |
| Passing negative controls with actionable false attribution | 1/43 (2.33%) |

| Scenario | Observed defects with planted factors | Top-1 | Top-3 recall | MRR |
| --- | ---: | ---: | ---: | ---: |
| A, furnace | 17 | 100% | 100% | 1.000 |
| B, cooling | 17 | 100% | 100% | 1.000 |
| C, wear | 21 | 100% | 100% | 1.000 |
| D, material | 15 | 100% | 100% | 1.000 |
| E, assembly | 20 | 100% | 100% | 1.000 |
| F, multi-factor | 20 | 100% | 100% | 1.000 |

Passing controls were evaluated using the same ranker without the API's defective-inspection
gate. Batch 2203 produced the actionable cooling false attribution (0.4683), with observed
median cooling rate 10.751 above the configured upper bound 10.5. The unplanted defective
batch 2124 had a nonactionable furnace hypothesis (0.3438). All metrics are synthetic
holdout results and require independent validation before use in actual manufacturing.

### Persisted investigation demonstrations

| Scenario | Batch ID | Investigation ID | Actionable ranking (score) | Graph nodes/edges | Creation time (approx.) |
| --- | ---: | ---: | --- | ---: | ---: |
| A | 1987 | 1 | Furnace (0.6412) | 76/167 | 13.7 s |
| D | 1941 | 2 | Material (0.5984) | 65/144 | 12.1 s |
| F | 1994 | 3 | Furnace (0.6054), wear (0.5890), material (0.5359) | 85/177 | 12.7 s |

All three returned HTTP 201, exact-repeat POST returned 200 with the same ID, and saved
GET responses matched the original creation payloads. The 85-node, 177-edge multi-factor
graph loaded in headless Cytoscape.js. The local incident list contains 565 actual defects,
including three with persisted investigations. Schema version 3 passed SQLite foreign-key
checks with zero violations, and manufacturing row counts and last import timestamp were
preserved.

### Phase 5 verification results

| Check | Measured result |
| --- | --- |
| Pytest (Phases 0–5) | 95/95 passed, 10 new RCA tests, 76.60 s |
| Ruff lint and format | Passed, 55 Python files formatted |
| ESLint and TypeScript | Passed |
| Vitest | 4/4 passed |
| Vite production build | Passed |
| Playwright Chromium | 1/1 passed on rerun with 90 s timeout, actual test 1.1 s |
| API persistence | Three investigations, identical repeat requests and immutable graph retrieval verified |
| Actual held-out evaluation | 480/480 ranked and matched, all six scenarios evaluated |
| Cytoscape graph compatibility | 85 nodes and 177 edges loaded |
| SQLite referential integrity | Zero violations, schema version 3 |
| Docker runtime | Unverified, Docker unavailable |

The standard Pytest temp directory was inaccessible in this environment. The full suite
passed with an isolated project-local `--basetemp`. Vitest and Vite required normal
filesystem access due to esbuild's sandbox directory traversal failure. The first
Playwright run timed out on page navigation after 30 s; the rerun succeeded. The existing
Starlette HTTPX deprecation warning remains.

## Phase 6 deliverables

- `frontend/src/App.tsx` provides the responsive enterprise shell with deep-navy navigation,
  global batch search, visible simulation and dataset status, health check and demo import.
- `frontend/src/pages/` contains Factory Overview, Digital Twin, Production Explorer,
  Incidents & Investigations, and Data Management. Real API results populate all metrics,
  charts, tables and investigation views. The shell and stage controls support keyboard
  interaction, and the layouts adapt to desktop and mobile widths.
- `backend/app/dashboard.py` implements `GET /api/factory/overview`, a consistent SQLite
  read snapshot for real quality aggregates, machine assessments, six stage snapshots and
  recent incidents. The snapshot uses the latest recorded observations with their source IDs.
- The clickable six-stage digital twin exposes machine status, current recorded telemetry,
  recent threshold anomalies and links to production records. Recharts displays actual daily
  quality and per-run telemetry series. Cytoscape.js renders focused lineage and persisted
  investigation graphs with a keyboard-accessible node selector.
- The production explorer uses paginated, filtered batch read APIs. Batch detail displays
  the chronological process timeline, material and inspection records, and can create and
  retrieve actual audited investigations through the Phase 5 endpoints.
- The data management workflow submits CSV/JSON files using the existing ingestion API,
  displays inserted/duplicate/invalid counts and row validation errors, and downloads
  schema-derived CSV templates and validated synthetic JSON examples through
  `GET /api/data/templates` and `GET /api/data/templates/{table}`.
- Updated API, architecture, frontend, and operating documentation. No schema migration or
  additional external dependency is required.

### Actual default dataset overview

Verified against the current local database and its existing Phase 5 investigations.

| Metric | Actual result |
| --- | ---: |
| Production batches | 2,400 |
| Material lots | 601 |
| Inspected units | 277,393 |
| Defective units | 1,380 |
| Observed unit defect rate | 0.497489% |
| Passed / failed inspections | 1,835 / 565 |
| Machines with latest-run range anomalies | 3 of 15 assessed process machines |
| Saved investigation records | 3 |
| Latest recorded inspection | 2025-02-20 12:01:27 UTC |

The overview selects the latest run per machine, uses observed operating-range flags,
and keeps quality-inspection alerts distinct from sensor/material anomalies. The chart
aggregates the latest 14 UTC calendar days with no fabricated data for empty days. The
digital twin is a historical simulated observation snapshot. The current database has
no investigation closure workflow, so the active-investigation card counts saved records.

### Phase 6 verification results

| Check | Measured result |
| --- | --- |
| Pytest (Phases 0–6) | 97/97 passed, including API overview and template tests, 75.48 s |
| Ruff lint and format | Passed, 56 Python files formatted |
| ESLint and TypeScript | Passed |
| Vitest | 7/7 passed |
| Vite production build | Passed, 15.53 s; app, chart and graph bundles each under 500 kB minified |
| Playwright Chromium | 3/3 passed, 51.2 s total |
| Observation template downloads | 20/20 HTTP 200; all 10 JSON samples passed ingestion-schema validation |
| Existing default database | Schema version 3, zero foreign-key violations, all three existing investigations preserved |
| Docker runtime | Unverified, Docker unavailable |

The browser tests started an isolated in-memory SQLite API and Vite frontend. They verified
health and empty states, imported the actual 2,400-batch demo, compared dashboard counts to
the overview response, selected factory stages with the keyboard, filtered failed batches,
used global search, viewed production timelines and telemetry, rendered the API-backed
lineage graph, created and retrieved an actual investigation with the existing trained
artifact, rendered the saved investigation graph, rejected an invalid upload and downloaded
a CSV template. The 390 px mobile viewport passed navigation and stage interaction with
no document-level horizontal overflow. The captured desktop overview, investigation and
mobile twin screenshots are available locally under `frontend/test-results/`.

Initial browser attempts uncovered read permissions on the generated demo directory in
the browser-test execution environment, an ambiguous test locator, and Vite discovering
the lazy Cytoscape dependency during navigation. The final runs used byte-identical copies
of all ten demo observation files and four active model artifact files in the ignored
project cache, a table-specific locator, and Cytoscape prebundling. No existing production
database records or demo source files were modified. The Starlette HTTPX deprecation
warning remains. Docker was unavailable for runtime verification.

## Phase 7 deliverables

- Dedicated investigation workspace with recorded incident/selected batch, interactive saved
  lineage graph, rankings, individual contributions, supporting/conflicting evidence,
  related process events, original-record payload inspection and manual review status.
- Cytoscape graph type filters, keyboard pan and zoom, fit and node selector. Selecting
  a node retrieves its actual persisted source record where one exists.
- `GET /api/source-records/{record_id}`, `GET` and `POST /api/investigations/{id}/review`,
  `GET /api/investigations/{id}/impact`. Schema version 4 adds the review table separately
  from the immutable audit snapshot. The existing Phase 5 ranking semantics are preserved.
- The impact method uses the saved cutoff, existing shared-resource graph, actionable focal
  hypotheses and observed related-event flags. It returns three inspection-priority classes,
  actual observed outcomes, evidence, resource counts and deterministic content fingerprints.
- The Impact Analysis page uses actual API results and permits changing the production-window
  gap and hypothetical per-unit inspection cost. The exposure estimate sums recorded
  quantities times the assumed cost for higher-priority and further-review batches.
- `docs/INVESTIGATION_WORKSPACE.md` documents the method, API and assumptions.

### Actual demo impact results

Investigation #3 (multi-factor batch 1994), 60-minute production-window gap and assumed
USD 5 per recorded production unit. Machine and material associations can span the full
historical dataset at the cutoff. These are related batches requiring review, and the
separate inspection outcome records describe observed defects.

| Metric | Actual result |
| --- | ---: |
| Potentially affected batches | 1,891 |
| Higher inspection priority | 175 |
| Further investigation required | 1,449 |
| Lower observed risk | 267 |
| Simulated inspection budget | USD 941,995.00 |
| Recorded units included in budget | 188,399 pcs |
| Distinct relationship/resource groups | 13 |

The impact fingerprint `19645fd3fe6e8d27402b85605da942c594182d73142b9476452fe1524bad0685`
matched across repeated page requests. The existing database retained all three saved
investigations, with zero foreign-key violations and schema version 4. Human-review
mutations during verification used the isolated test databases.

### Phase 7 verification results

| Check | Measured result |
| --- | --- |
| Backend Pytest | 98/98 passed, 74.99 s |
| Ruff lint and format | Passed, 57 files formatted |
| ESLint and TypeScript | Passed |
| Vitest | 7/7 passed |
| Vite production build | Passed, 17.78 s |
| Playwright Chromium | 3/3 passed, 1.1 min |

The browser checks used the isolated Phase 6 demo/model copies and actual FastAPI
responses. They selected a defective batch, ran an investigation, opened the dedicated
workspace, inspected a graph node's source payload, persisted a review note/status,
opened the impact page, and compared the displayed total with the actual impact API.
The existing import, health and mobile workflows passed. The schema table inventory test
was updated for the additive review table and the complete regression suite passed on rerun.
The existing Starlette HTTPX deprecation warning remains. Docker remains unavailable.

## Outstanding work and limitations

- Phase 2 ingestion supports the Phase 1 observation contracts and direct relational links.
  Advanced reconciliation across inconsistent source identifiers remains outstanding.
- The simulator uses fictional, documented process and risk relationships. It has yet to be
  evaluated against an external benchmark.
- Phases 5–7 expose audited investigations, evidence-backed rankings, manual review status
  and impact analysis through real APIs and UI. Owner assignment, authentication and full
  review-history tracking remain outstanding.
- Impact analysis estimates hypothetical inspection budgets with user-defined costs. Its
  priorities are observational review recommendations and historical machine associations
  can be broad. Later imported observations at the saved cutoff may change the impact inputs.
- The digital twin uses the latest recorded synthetic observations and refreshes by request;
  it has no live PLC/SCADA integration or continuous sensor stream.
- RCA results depend on the simulator's physical relationships and observed ranges. The
  associations are observational, uncertainty is qualitative, and human verification is
  required. One of 43 passing controls received an actionable hypothesis. The comparison
  uses disjoint batches but dependencies across shared resources may remain.
- Earliest defects preceding the active model's training boundary receive threshold-only
  evidence. The current approach rebuilds a catalog and lineage graph per investigation,
  and the three default demo creations took approximately 12–14 seconds each.
- The measured metrics are for the documented synthetic holdout. Risk calibration,
  independent factory validation, and production model monitoring remain outstanding.
  The current models require a completed observed stages 1-5 chain for full risk assessment.
- Larger workloads may require indexed subgraph loading or graph caching. Legacy undated
  records and missing relationships yield partial traces.
- The Phase 2 and Phase 5 additive migrations are implemented. Broader migration management, backup and
  recovery procedures, and multi-user deployment controls remain future work.
- Docker image builds, container startup and health dependencies remain to be verified on
  a machine with Docker Engine and Compose v2.
- Review dependency lifecycle warnings and perform dependency vulnerability auditing before
  external deployment.
- Broad performance/load testing, operational hardening and packaging validation remain
  outstanding.

Phases 0–7, 9 and 10 complete. Scoped Phase 8 prerequisites (inspection budget simulation and structured local copilot) implemented for the authorized Phase 10 verification; a separate Phase 8 specification was not available. Phase 11 requires explicit authorization.


## Phase 9 and Phase 10 deliverables and verification

- Model Analytics uses the active measured ML artifact and only exposes the matching measured RCA report by model and dataset version. Metadata is from the actual bundled generator. Guided Investigation provides three observed batch cases (1987, 1941, 1994), idempotent demo load, lineage, actual RCA, impact, what-if and export.
- Downloadable PDF reports contain the audit, production history, ranked hypotheses, evidence, model version, source IDs, assumptions and impact summary. CSV includes every related batch. The proportional inspection budget simulation and local structured evidence copilot require no API keys.
- Reused the existing cutoff graph during RCA graph serialization. Repeat investigation #3 was 14,505.5 ms before and 7,536.7 ms after in single developer-machine measurements, with the existing ID retained.
- Actual results: all three guided cases performed actual lineage, investigation, impact, simulation, copilot and PDF/CSV export; 1,872, 1,839 and 1,891 related batches respectively. PDF signatures/xref and CSV counts verified. The browser exercised guided workflow, actual export, desktop/mobile, review and previous flows.
- Backend Pytest 99/99, Vitest 7/7, Playwright 3/3; TypeScript, ESLint, Ruff and production build passed. Existing Starlette warning persists. The prior actual RCA holdout is version matched and retained. Local secret-pattern scan found no matches. No Docker available; external vulnerability advisories, rigorous load testing and independent real-factory validation remain outstanding.
- See `docs/DEMO_WALKTHROUGH.md` and `docs/VALIDATION_REPORT.md` for reproducible walkthrough, actual metrics, benchmark results and limitations. The scoped prototype is synthetic decision support only. Phase 11 has not been started.

## UI redesign from Figma (Overview shell)

- Updated [Overview.tsx](frontend/src/pages/Overview.tsx), [App.tsx](frontend/src/App.tsx), [DigitalTwin.tsx](frontend/src/components/DigitalTwin.tsx), [workspace.tsx](frontend/src/components/workspace.tsx), and [index.css](frontend/src/index.css) to match the redesigned responsive Figma layouts (`1440px`, `1200px`, `768px`, `390px`) in `FactoryTrace AI - Overview`.
- Grouped sidebar navigation (`OPERATIONS`, `INVESTIGATIONS`, `ANALYTICS & DATA`), clean 58px topbar with mobile `Menu` bar on `≤ 760px`, unified 4-column `OPERATIONAL METRICS` strip (`Defect rate` highlighted, `Not reported` scope line), inline `INSPECTION OUTCOMES` inside `Production quality trend`, live `Needs attention` panel derived from flagged stages (`anomaly` / `quality_alert`), numbered 6-stage `Digital twin` tiles (`01`–`06`), and responsive `Recent incidents` cards on mobile.
- All values remain driven by existing typed APIs; standalone `.metric-grid` styles were preserved for `ImpactAnalysis.tsx` and `Reporting.tsx`.
- Verification: `eslint .` passed, `tsc --noEmit` passed, `vitest run` 7/7 passed, `vite build` passed. Playwright Chromium smoke test 1 (`shows health and an empty database from the actual API`) passed in the sandbox; the full demo-import E2E test hung during execution inside the sandbox and was canceled, so full E2E and visual screenshot verification remain pending.
