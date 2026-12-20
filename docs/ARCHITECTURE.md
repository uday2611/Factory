# FactoryTrace AI architecture

**Team Nova · HACKDAY 2.0 · IND06**

## Scope and design

FactoryTrace AI is a local-first manufacturing investigation application. It is intended
to reconcile disconnected synthetic source-system records, reconstruct production lineage,
identify anomalous process behavior, and rank plausible causes of a recorded defect based
on reproducible evidence. Phase 0 established the runtime and relational model. Phase 1
added deterministic synthetic data generation. Phase 2 ingests these observation files
transactionally into SQLite and serves paginated manufacturing records. Phase 3 constructs
directed temporal lineage graphs and returns bounded investigation subgraphs. Phase 4 adds
pre-inspection feature extraction, range deviations, trained stage Isolation Forest models,
and Random Forest defect-risk assessment. Phase 5 ranks upstream hypotheses and persists
auditable investigations with score explanations, original evidence and focused graphs.
Phase 6 exposes the factory overview read model and connects the enterprise frontend to
actual data, digital-twin stage snapshots, production details, incident investigations and imports.
Phase 7 adds original-record inspection, persisted human review state and cutoff-compatible
impact analysis through the dedicated investigation and impact workspaces.

```mermaid
flowchart LR
    Browser["React + TypeScript UI"] --> Proxy["Vite proxy / Nginx"]
    Proxy --> API["FastAPI + Pydantic"]
    API --> DB["SQLAlchemy + SQLite"]
    Generator["Seeded NumPy simulation"] --> Synthetic["CSV / JSON observations"]
    Generator --> Truth["Separate ground truth"]
    Synthetic --> Ingest["Validation and normalization"]
    Ingest --> DB
    DB --> Lineage["NetworkX lineage snapshot"]
    Lineage --> API
    DB --> Features["Pre-inspection feature extraction"]
    Features --> Models["Thresholds + Isolation Forest + Random Forest"]
    DB --> Training["Offline chronological lot-disjoint training"]
    Training --> Artifacts["Versioned local model artifacts"]
    Artifacts --> Models
    Truth --> Evaluation["Held-out post-prediction evaluation"]
    Models --> Evaluation
    Models --> API
    Lineage --> RCA["Temporal evidence ranking"]
    Models --> RCA
    DB --> RCA
    RCA --> DB
    RCA --> API
    RCA --> Evaluation
    DB --> Dashboard["Factory overview and stage snapshots"]
    Dashboard --> API
    DB --> Impact["Cross-batch impact and human review"]
    RCA --> Impact
    Lineage --> Impact
    Impact --> API
    API --> Charts["Recharts + Cytoscape.js views"]
    Charts --> Browser
```

Solid arrows indicate the implemented Phase 0–7 runtime, generator, ingestion, lineage, ML,
investigation workflow, enterprise workspace and impact analysis.

## Architecture decisions

| Decision | Rationale |
| --- | --- |
| Modular monolith | One Python application and one browser frontend minimize deployment and integration overhead while allowing clear domain modules. |
| SQLite with SQLAlchemy | Single-file persistence suits a local synthetic dataset and hackathon deployment. Constraints, indexes, and ORM models establish integrity. |
| Source provenance | Each normalized manufacturing entity or event holds a foreign key to the original source record. Its original payload is retained for evidence. |
| Run-centered lineage | Material lots and batch inputs flow into production runs, which can produce several outputs. Machine, operator, readings, and quality outcomes supply investigation context. |
| Local analytics | Pandas and NumPy prepare data, NetworkX traverses lineage, and scikit-learn supports reproducible anomaly methods. No LLM or cloud inference dependency is needed. |
| Same-origin API | Vite proxies requests in development and Nginx proxies them in containers. The frontend uses a shared API base configuration. |
| Tests and reproducibility | Python and Node lockfiles pin resolved dependencies. Tests use independent databases and verify failure paths. |
| Synthetic source exports | Independent random streams, stable dataset-scoped UUIDs, validated relationships, and separate evaluation labels provide reproducible investigation benchmarks. |
| Transactional imports | Required schemas and typed records are validated before a SQLite writer transaction. Canonical hashes detect exact duplicates and reject conflicting identities while preserving source payloads. |
| Unified measurements | One sensor observation can contribute multiple scalar process readings, all sharing the same source record for evidence provenance. |
| Temporal lineage | Build a fresh directed NetworkX MultiDiGraph within the database read snapshot. Filter event visibility at the earliest observed defect, retain edge provenance, and construct bounded graph views for Cytoscape.js. |
| Pre-inspection models | Use an explicit numeric feature schema, the completed stages 1–5, chronological held-out data with shared material lots purged, and training-only preprocessing. Persist evaluated model bundles independently of the database. |
| Explainable investigations | Rank observed physical and maintenance mechanisms using grouped anomaly evidence and strictly earlier comparison cohorts. Persist immutable evidence and graph snapshots with method, model and content fingerprints. |
| Enterprise digital twin | Serve one consistent SQLite snapshot with aggregate quality counts, actual latest-run telemetry and bounded recent flags. Use the existing read APIs for paginated detail and lazy graph views. |

## Runtime modules

- `backend/app/config.py` resolves typed environment settings.
- `backend/app/database.py` owns the engine, session factory, SQLite foreign-key enforcement,
  busy timeout, initial schema creation, and connection probe.
- `backend/app/models.py` declares the relational schema.
- `backend/app/main.py` builds the FastAPI application, owns startup/shutdown, defines the
  health route, mounts the manufacturing routes, and maps errors to safe HTTP responses.
- `backend/app/schemas.py` defines typed public health, import, status, pagination, and record responses.
- `backend/app/migrations.py` upgrades the schema additively and seeds six manufacturing stages.
- `backend/app/ingestion/` provides upload limits, Pydantic input contracts, source-file parsing,
  duplicate detection and transactional normalization.
- `backend/app/queries.py` and `backend/app/routes.py` implement database-backed query APIs.
- `backend/app/lineage/` constructs the temporal graph, flags observed threshold deviations,
  performs directed upstream and explicit downstream tracing, finds shared resources, and
  serializes bounded Cytoscape-compatible graph responses with source-record references.
- `backend/app/ml/` extracts pre-inspection features, fits train-only preprocessing and
  stage-specific Isolation Forest and Random Forest models, measures holdout performance,
  persists validated local artifacts, and serves explained inference.
- `backend/app/rca/` constructs observed defect hypotheses, groups correlated evidence,
  calculates signed historical and shared-resource associations, persists investigations
  and serves incident and snapshot APIs. Its offline evaluator reads simulation truth
  after generating holdout rankings.
- `backend/app/dashboard.py` provides actual overview metrics, daily quality trends and
  bounded machine and stage snapshots from the existing relational schema.
- `frontend/src/pages/` contains the live overview, digital twin, production explorer,
  incidents and data management pages. `frontend/src/lib/api.ts` and `useResource.ts`
  centralize response contracts, fetch, cancellation, retries and import handling.
- `backend/app/synthetic/` implements scenario allocation, six-stage scheduling, synthetic
  physics and sensor observations, validated relational exports, and the generator CLI.
- `frontend/src/lib/health.ts` validates the real HTTP response and propagates network and
  contract failures. The React view presents loading, connected, degraded, and unreachable
  states. A timeout and cancellation prevent stale status responses.
- `frontend/src/components/ui/` contains local shadcn/ui-style components and shared styling.

## Database schema

```mermaid
erDiagram
    SOURCE_RECORDS ||--o{ MACHINES : describes
    SOURCE_RECORDS ||--o{ OPERATORS : describes
    SOURCE_RECORDS ||--o{ MATERIAL_LOTS : describes
    SOURCE_RECORDS ||--o{ MAINTENANCE_EVENTS : records
    SOURCE_RECORDS ||--o{ PRODUCTION_BATCHES : describes
    SOURCE_RECORDS ||--o{ PRODUCTION_RUNS : describes
    SOURCE_RECORDS ||--o{ RUN_BATCH_LINKS : substantiates
    SOURCE_RECORDS ||--o{ RUN_MATERIAL_INPUTS : substantiates
    SOURCE_RECORDS ||--o{ PROCESS_READINGS : substantiates
    SOURCE_RECORDS ||--o{ QUALITY_INSPECTIONS : substantiates
    SOURCE_RECORDS ||--o{ DEFECTS : records
    MACHINES ||--o{ PRODUCTION_RUNS : executes
    MANUFACTURING_STAGES ||--o{ MACHINES : assigns
    MANUFACTURING_STAGES ||--o{ PRODUCTION_RUNS : classifies
    MACHINES ||--o{ MAINTENANCE_EVENTS : serviced
    MATERIAL_LOTS ||--o{ PRODUCTION_BATCHES : supplies
    PRODUCTION_BATCHES ||--o{ PRODUCTION_RUNS : processed
    OPERATORS |o--o{ PRODUCTION_RUNS : operates
    PRODUCTION_RUNS ||--o{ RUN_BATCH_LINKS : consumes_or_produces
    PRODUCTION_BATCHES ||--o{ RUN_BATCH_LINKS : participates
    PRODUCTION_RUNS ||--o{ RUN_MATERIAL_INPUTS : consumes
    MATERIAL_LOTS ||--o{ RUN_MATERIAL_INPUTS : supplies
    PRODUCTION_RUNS ||--o{ PROCESS_READINGS : measures
    PRODUCTION_BATCHES ||--o{ QUALITY_INSPECTIONS : receives
    PRODUCTION_RUNS ||--o{ QUALITY_INSPECTIONS : records
    QUALITY_INSPECTIONS ||--o{ DEFECTS : reports
    DEFECTS ||--o{ INVESTIGATIONS : investigated
    INVESTIGATIONS ||--o{ ROOT_CAUSE_CANDIDATES : ranks
    ROOT_CAUSE_CANDIDATES ||--o{ CANDIDATE_EVIDENCE : supported_by
    SOURCE_RECORDS ||--o{ CANDIDATE_EVIDENCE : references
```

| Table | Main fields and constraints |
| --- | --- |
| `source_records` | Source system, record type, external ID (unique together), original JSON payload, canonical hash, import timestamp |
| `manufacturing_stages` | Six canonical stage IDs, operation codes and display names |
| `machines` | Unique machine code, name, stage, installation timestamp, source reference |
| `operators` | Unique synthetic operator code, source reference |
| `material_lots` | Unique lot code, material code, receipt time, mass, composition, hardness, source reference |
| `production_batches` | Unique batch code, product code, quantity, unit, material lot, consumed mass, release/completion, source reference |
| `production_runs` | Unique run code, batch and stage, operation, machine, optional operator, ordered timestamps, source reference |
| `run_batch_links` | Run, batch, input/output direction (unique together), positive quantity, unit, source reference |
| `run_material_inputs` | Run, material lot (unique together), positive quantity, unit, source reference |
| `process_readings` | Run, parameter, numeric value, unit, observation time, source reference |
| `maintenance_events` | Unique maintenance code, machine, service interval/type, runs since previous service, source reference |
| `quality_inspections` | Unique inspection code, batch, run, timestamp, outcome, inspected/defective units, measured hardness/dimension, source reference |
| `defects` | Unique defect code, inspection, defect type, positive affected-unit count, description, source reference |
| `investigations` | Defect, creation timestamp, method and model versions, cutoff, unique fingerprint, immutable analysis and graph JSON |
| `investigation_reviews` | Investigation foreign key, current manual review status, note and update timestamp |
| `root_cause_candidates` | Investigation, hypothesis, mechanism key, stage, positive rank (unique per investigation), bounded score, rationale and details |
| `candidate_evidence` | Candidate and source reference (unique together), evidence stance and explanation |

All tables use integer primary keys. Foreign-key checks are enabled on every SQLite
connection. Natural identifiers and query-path indexes support future source reconciliation
and traversal. Source data is retained with a stable identity to support deduplication
and investigation review. Application-generated timestamps use UTC.

Startup creates missing tables for a fresh database via SQLAlchemy metadata. An additive
schema-version-2 migration upgrades Phase 0 databases in a transaction and seeds stage
master records. The version-3 migration extends investigation audit storage. Legacy rows
retain their existing values and nullable newly added fields. Version 4 creates separate
review records, preserving saved investigation fingerprints and graphs.
Phase 2 imports use direct batch, lot and run foreign keys. Phase 3 also reads existing
directional run-link records when they contain explicit input/output lineage. SQLite
serializes writes, and import transactions reserve a writer lock before duplicate checks.

## Investigation flow

1. Ingest the validated synthetic manufacturing exports with source provenance and normalized
   timestamps. The generator is implemented in Phase 1 and this database/API step in Phase 2.
2. Construct a directed graph from relational records. Phase 3 implements this step,
   including upstream traces, explicit downstream paths, shared-resource analysis,
   temporal filtering, threshold-flag nodes, and evidence identifiers. See [LINEAGE.md](LINEAGE.md).
3. Derive comparable pre-inspection features and compute operating-range deviations,
   Isolation Forest scores and Random Forest defect risk. Phase 4 implements these
   models with a chronological material-lot-disjoint evaluation and persisted artifacts.
   See [ML.md](ML.md).
4. Phase 5 ranks root-cause hypotheses from defect-linked lineage, temporal context,
   observations, ML anomaly margins, maintenance and baseline comparisons. Scores express
   relative evidence support with grouped contributions, conflicting evidence and uncertainty.
   See [RCA.md](RCA.md).
5. Phase 5 exposes typed incident and investigation endpoints with persisted graph snapshots.
   Phase 6 renders interactive search results, lineage graphs (Cytoscape.js), process charts
   (Recharts), and the manufacturing digital twin in a responsive workspace.

## Operational boundaries

The Phase 0 health route returns 200 only after a successful SQL probe. An unavailable database
returns 503 and a safe response. Logging captures internal exceptions. FastAPI's default
validation errors and HTTP errors remain available for clients.

The Windows launcher starts the two services together. Container deployments use a non-root
backend, a persistent SQLite volume, health-dependent frontend startup, and loopback host
port bindings. Phase 0 assumes a trusted local environment. Authentication, authorization,
TLS termination, backup/restore procedures, schema migrations, and broader deployment
hardening need to be addressed before multi-user or internet-facing use.
