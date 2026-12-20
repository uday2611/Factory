# Manufacturing database and lineage APIs

FactoryTrace AI exposes the unified manufacturing database through FastAPI. The interactive
OpenAPI contract is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).
All manufacturing records originate from synthetic observation datasets.

## Importing data

Start the application using `start.bat` after setup. To import the bundled Phase 1 demo:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/demo/load
```

The demo loader reads the ten JSON files in the server-configured
`FACTORYTRACE_DEMO_DATA_DIR` (default `data/demo/observations`). A repeat import reports
duplicate observations and keeps database counts unchanged.

To upload files manually, submit multipart form data with one or more parts named `files`.
The filename stem must match a supported observation table, and the extension must be
`.csv` or `.json`.

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/data/import" -F "files=@data/demo/observations/material_lots.csv"
```

For a new complete dataset, upload the related tables together. They may arrive in any
order. The service resolves dependencies before committing the transaction.

| Filename stem | Normalized database table |
| --- | --- |
| `material_lots` | `material_lots` |
| `machines` | `machines` |
| `production_batches` | `production_batches` |
| `production_runs` | `production_runs` (process events) |
| `furnace_temperature_logs` | `process_readings` (sensor measurements) |
| `cooling_measurements` | `process_readings` |
| `machine_vibration_wear` | `process_readings` |
| `assembly_measurements` | `process_readings` |
| `maintenance_history` | `maintenance_events` |
| `inspection_results` | `quality_inspections` and observed nonconformance records in `defects` |

Each file follows the [Phase 1 data dictionary](../data/demo/data_dictionary.json). CSV files
use UTF-8 and a header. JSON files contain an array of objects. The allowlist contains only
observation tables and rejects unknown filenames and extra fields, including simulation-only
ground-truth labels. Ground truth remains available separately for offline evaluation.

### Validation and atomicity

- Primary/source identifiers, required references, timestamps, quantities, and inspection
  counts must be present and valid. Blank required values are reported as invalid. Optional
  material and inspection measurements, in-progress completion times, and individual sensor
  measurements accept blank/JSON null values. A sensor source row requires at least one
  measured value. Missing scalar readings are omitted from the normalized measurement table.
- Pydantic validates types and ranges. Numeric strings are normalized to typed numbers.
  Timestamps accept ISO 8601 date-times, including UTC offsets. Naive timestamps are
  interpreted as UTC. SQLite stores normalized naive UTC and APIs return UTC timestamps.
- Referential validation checks material and machine identities, equipment stage and operation,
  batch material consumption, event time boundaries, and inspection relationships. Foreign
  keys are also enforced by SQLite.
- Each source identity is the tuple of synthetic source system, table type, and its natural
  identifier. Canonical hashes of typed values recognize duplicates even across CSV/JSON
  encodings and equivalent timestamps. The original source payload remains in `source_records`.
  A conflicting identifier or a collision with unverifiable legacy data rejects the import.
- One transaction covers all submitted files. Any invalid record, conflicting duplicate,
  missing reference, or constraint failure rolls back every insertion in that transaction.
  Validation is staged by table dependencies, so a downstream record may require another
  attempt once an earlier required table is corrected. The SQLite writer lock prevents
  concurrent requests from both inserting the same identity.
- Imports support 20 files, an 8 MiB limit per file, a 32 MiB request-size limit (including
  multipart overhead), and 100,000 source rows by default. Byte and row limits are configurable
  in the backend environment. The Nginx proxy independently caps request bodies at 32 MiB.
- Reports retain up to 100 validation issues and indicate truncation. File-level problems
  report a null row number. JSON row numbers start at one and CSV record numbers start at
  two (after the header). No raw record payload is echoed in error reports.

### Import response schema

`POST /api/demo/load` and `POST /api/data/import` return an `ImportResponse` containing:

| Field | Type | Meaning |
| --- | --- | --- |
| `status` | imported / rejected | Transaction result |
| `received` | integer | Source rows parsed/attempted |
| `inserted` | integer | Newly committed source rows |
| `duplicates` | integer | Exact repeated source records recognized |
| `invalid` | integer | Invalid records or file errors |
| `tables` | object keyed by source table | Per-table received, inserted, duplicates, invalid |
| `errors` | array | File, table, row, field, code, message |
| `errors_truncated` | boolean | Whether additional issues were suppressed |

Success returns HTTP 200, including exact-repeat imports. Invalid data returns 422,
conflicting identities or constraints return 409, exceeded request/file/row limits return 413,
and unavailable demo files return 404. Temporary database unavailability returns 503.
Malformed multipart requests may return 400. Request-level errors use a safe `detail` message.
Rejected imports always report zero inserted rows.

## Read endpoints

All manufacturing list endpoints return the same paginated envelope
`{items, total, page, page_size, total_pages}`. Use `page` (default 1) and `page_size`
(default 50, maximum 200). Search is a case-insensitive literal substring search with
parameterized SQL. Filters are combined with AND where multiple filters are specified.

| Endpoint | Filters and behavior |
| --- | --- |
| `GET /api/health` | Database probe, 200 connected or 503 unavailable |
| `GET /api/data/status` | Stored row counts, observation counts, last import time, inspection/defect totals |
| `GET /api/batches` | `search` (batch/product/lot), `lot_code`, `product_code`, `outcome` (including uninspected), `released_from`, `released_to` |
| `GET /api/batches/{batch_id}` | Exact natural batch code or numeric SQLite ID. Returns complete direct record context, or 404. |
| `GET /api/factory/stages` | `search` (name/operation), actual machine and process-event counts |
| `GET /api/machines` | `search` (code/name), `stage_id` |
| `GET /api/inspections` | `search` (inspection/batch code), `batch_id`, `batch_code`, `outcome` |

Batch and inspection lists use deterministic timestamp/ID ordering. Stage and machine lists
use stage and ID ordering. Batch `outcome` filters against the latest inspection result.
The batch detail API returns direct relational records and their sensor measurements.

### Response record schemas

| Schema | Fields |
| --- | --- |
| `HealthResponse` | status, service, database |
| `DataStatus` | has_data, counts, observations, last_imported_at, passed_inspections, failed_inspections, inspected_units, defective_units |
| `BatchResponse` | id, batch_code, product_code, quantity, unit, lot_code, material_consumed_kg, released_at, completed_at, inspection_outcome |
| `BatchDetail` | All BatchResponse fields, source_record_id, material_lot, process_events, inspections |
| `MaterialResponse` | id, lot_code, material_code, received_at, received_mass_kg, sulfur_pct, carbon_pct, hardness_hb, source_record_id |
| `ProcessEventResponse` | id, run_code, stage_id, operation, machine_code, started_at, ended_at, source_record_id, measurements |
| `SensorResponse` | id, parameter, value, unit, observed_at, source_record_id |
| `StageResponse` | id, name, operation, machine_count, process_event_count |
| `MachineResponse` | id, machine_code, name, stage_id, stage_name, installed_at, maintenance_count, last_maintenance_at |
| `InspectionResponse` | id, inspection_code, batch_id, batch_code, run_code, inspected_at, outcome, inspected_units, defective_units, average_hardness_hv, max_dimension_error_mm, source_record_id |

The exact field types, nullable legacy fields, enumerations, query parameter bounds, and
HTTP response schemas are generated from Pydantic and available in `/openapi.json`.

Example queries:

```powershell
curl.exe "http://127.0.0.1:8000/api/batches?page=1&page_size=10&outcome=fail"
curl.exe "http://127.0.0.1:8000/api/machines?stage_id=4"
curl.exe "http://127.0.0.1:8000/api/inspections?outcome=fail"
curl.exe "http://127.0.0.1:8000/api/data/status"
```

## Storage and migration

SQLite retains the existing Phase 0 investigation model and adds manufacturing stages,
maintenance events, and fields linking batches, materials, process events, readings, and
inspections. The version-2 migration is additive and preserves earlier records. Legacy
rows may have null newly introduced fields. The six stages are seeded on startup.
One source observation may produce several scalar sensor measurements. Consequently
the verified 38,400 monitored source observations form 105,600 normalized sensor rows.
Observable nonconformance counts produce generic defect records. Phase 5 adds an additive
schema-version-3 migration for audited investigation, candidate and evidence snapshots.

The local verification database is populated at `data/runtime/factorytrace.db`. It is
ignored by Git and persists across local application restarts. Compose uses its own SQLite
volume and mounts the demo observations read-only. The same import can populate an empty
database through the demo endpoint.

## Phase 3 lineage endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /api/lineage/{batch_id}` | Backward, forward, or combined focused graph |
| `GET /api/batches/{batch_id}/related` | Paginated shared-resource, production-window, and explicit downstream relationships |
| `GET /api/graph/explore` | Bounded node neighborhood within a batch investigation cutoff |

Detailed query parameters, temporal rules, graph element schemas, evidence references,
and actual demo output are documented in [LINEAGE.md](LINEAGE.md). The endpoints are
included in the generated OpenAPI contract.

## Phase 4 machine-learning endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /api/anomalies/{batch_id}` | Threshold deviations, stage Isolation Forest scores, and feature contributions |
| `GET /api/defect-risk/{batch_id}` | Random Forest pre-inspection risk estimate and decision |
| `GET /api/evaluation/metrics` | Active model configuration, split summary and measured evaluation results |

The first two endpoints accept the batch code or numeric database ID and an optional ISO
date-time `as_of` parameter. Anomaly results can cover an earlier completed stage prefix.
Defect-risk predictions require the observed five-stage production chain. Risk and anomaly
values come from the active local model artifact. The endpoints respond with HTTP 503 when
a compatible artifact is unavailable, 404 for an unknown batch, and 409 for insufficient
completed production observations.

See [ML.md](ML.md) for the feature schema, response fields, training commands, split and
evaluation definitions, and actual metric values.

## Phase 5 investigation endpoints

| Endpoint | Response and behavior |
| --- | --- |
| `POST /api/investigations` | `InvestigationResponse`; body `{"batch_id":1987}` accepts an integer database ID or natural batch code. Creates a snapshot (201) or returns the existing identical snapshot (200). |
| `GET /api/investigations/{id}` | `InvestigationResponse`; stored analysis and evidence index, including the fingerprint |
| `GET /api/investigations/{id}/graph` | `InvestigationGraph`; stored focused graph with candidate ranks on process-event nodes |
| `GET /api/incidents` | `Page[Incident]`; recorded defects ordered by inspection time, with `page`, `page_size`, `search` (batch/defect code), and `investigated` (boolean) |

The API returns 404 for unknown identifiers, 409 for a batch without an observed defect
or a legacy investigation without an audit snapshot, 422 for invalid input, and 503 when
the active model artifact or database is unavailable. Creation is transactional and the
cutoff, model identity and checksum, observed evidence, scoring inputs, and graph are
archived with the investigation. GET requests retrieve the stored results.

Each candidate exposes its mechanism key, name, stage, origin batch, process event, rank,
score, actionable flag, score contributions, supporting/conflicting/context evidence,
source and related batch IDs, uncertainty, verification procedure, observed features,
signal audit and association cohort membership. The investigation includes source record
identities and explicit observational limitations. The score kind is `relative evidence support`.
See [RCA.md](RCA.md) for the scoring method, full evaluation and demo requests.

## Phase 6 enterprise workspace endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /api/factory/overview` | Consistent read snapshot with `DataStatus`, observed unit defect rate, machine range flags, saved investigation count, 14-day quality trend, stage snapshots and six recent incidents |
| `GET /api/data/templates` | Allowed observation filenames and required/all fields derived from the ingestion models |
| `GET /api/data/templates/{table}?format=csv` | Download a CSV header template using the exact allowed filename |
| `GET /api/data/templates/{table}?format=json` | Download a one-record synthetic JSON sample validated against the observation schema |

Each `StageSnapshot` includes the canonical stage ID/name and operation, machine count,
event count, latest recorded machine statuses, current recorded telemetry with source IDs,
and bounded recent anomalies and runs. Flags use existing operating ranges and include
the machine, run, batch, timestamp, parameter, value, unit, original source ID and rule.
The digital twin assesses latest observations, not continuously streamed live equipment.
JSON samples retain genuine demo references and require associated records when importing
into an empty database. Unknown templates and missing JSON examples return 404.

## Phase 7 investigation workspace and impact endpoints

- `GET /api/source-records/{record_id}` retrieves the original synthetic source payload.
- `GET /api/investigations/{id}/review` retrieves the human review state.
- `POST /api/investigations/{id}/review` saves a status and note independently of the audit.
- `GET /api/investigations/{id}/impact` returns cutoff-compatible batch and resource impact,
  inspection priorities, source evidence and simulated costs. Query parameters are
  `window_minutes`, `cost_per_unit`, `page` and `page_size`.

See [INVESTIGATION_WORKSPACE.md](INVESTIGATION_WORKSPACE.md) for scoring rules, reproducibility,
review behavior and financial assumptions.
