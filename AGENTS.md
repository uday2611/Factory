# FactoryTrace AI project conventions

## Project scope

- Project: FactoryTrace AI, Team Nova, HACKDAY 2.0, IND06.
- Use synthetic manufacturing data exclusively. Never import real personal or proprietary
  factory records. Keep runtime artifacts and any local configuration out of version control.
- The application must run locally without API keys or external services.
- Work only on the explicitly authorized development phase. Update
  `IMPLEMENTATION_STATUS.md` after each change and verification. Begin subsequent phases
  only after user authorization.
- Never present mock, hardcoded, or unimplemented functionality as operational. Distinguish
  test fixtures, future workflows, and actual API-driven behavior in the UI and documents.

## Architecture and standards

- Keep React views and reusable shadcn/ui components in `frontend/src`. Use strict
  TypeScript, typed API contracts, accessible controls, clear loading and failure states,
  and semantic markup. Use Tailwind and the shared design tokens.
- Keep environment settings, database lifecycle, SQLAlchemy models, Pydantic response
  schemas, and FastAPI routes in their respective backend modules. As features grow,
  place business rules and analytics in dedicated service modules.
- Use SQLAlchemy 2-style models and transaction boundaries. Enforce relational constraints
  and preserve original record references. Store database timestamps as naive UTC by
  convention and convert to timezone-aware UTC at API boundaries.
- Use Pandas, NumPy, scikit-learn, and NetworkX for local analytics. Keep random generators
  seedable and results reproducible. Record thresholds, method versions, uncertainty, and
  supporting evidence. Scores express relative support unless calibration is implemented.
- Use synthetic dataset `observations/` files as manufacturing inputs. Reserve
  `ground_truth/` for evaluation, including scenario assignments, planted factors, and latent
  defect probabilities. Keep identifiers as relational join keys and exclude inspection
  outcome and defect counts from pre-inspection prediction features.
- Build lineage from persisted observations and explicit relationship records. Anchor
  defect investigations at their earliest observed defect, exclude later events, preserve
  directed edge semantics and source-record references, and return bounded graph views.
  Keep sensor threshold flags separate from future anomaly-model or root-cause assessments.
- Construct risk features from the allowlisted pre-inspection production observations only.
  Fit preprocessing and models exclusively on the chronological, material-lot-disjoint
  training partition. Reserve held-out inspection outcomes and simulation truth for
  reporting evaluations, and persist model configuration, data fingerprints, split
  manifests, measured metrics, and versioned local artifacts.
- Rank defect hypotheses using observed, cutoff-compatible evidence. Group correlated
  signals, use distinct historical cohorts, and record score components, uncertainty,
  original source IDs, model identity, and human verification steps. Persist immutable
  investigation snapshots and treat scores as relative evidence support. Read simulation
  cause labels only when evaluating completed rankings.
- Populate the enterprise workspace exclusively from typed manufacturing APIs. Clearly
  label synthetic observations, preserve metric denominators and observation timestamps,
  and represent absent telemetry or unavailable models with explicit UI states. Provide
  keyboard-accessible alternatives to graphical controls and responsive, scrollable tables.
- Use Python 3.12, uv's lockfile, Node.js 22.12+, and npm's lockfile. Commit lockfiles with
  dependency changes. Prefer small cohesive functions, descriptive names, and straightforward
  control flow. Avoid unused imports, unneeded abstractions, and speculative features.
- Use Ruff for Python lint and formatting (100-character lines), ESLint for TypeScript,
  and the root EditorConfig for indentation and line endings.

## Error handling and configuration

- Validate inputs and outputs using Pydantic and TypeScript contracts. Use appropriate
  HTTP status codes. Log internal exceptions server-side, return stable safe messages
  to clients, and omit sensitive payloads from logs.
- Treat availability failures as errors. Do not return a successful health response
  when the database connection probe fails.
- Close database connections and roll back failed transactions. Make ingestion idempotent
  using source record identity when that feature is implemented.
- Import observation files in an atomic transaction. Normalize timestamps before deduplicating
  typed source records, preserve the original payload, and reject same-identity conflicts.
  Enforce upload and row limits, validate required fields and references, and report rejected
  records without returning their complete payloads.
- Maintain versioned additive database migrations for existing installations. Paginate
  manufacturing list APIs and keep filtering and search parameterized.
- Configure settings through documented environment variables. Keep .env ignored and
  maintain .env.example without secrets. Never expose secrets via VITE_ variables.
- Keep local-development defaults bound to loopback interfaces.

## Verification and handoff

- Run the backend Pytest, Ruff lint/format, and frontend lint, typecheck, Vitest, and
  production build commands documented in README.md.
- Run Playwright when changes affect frontend-to-backend behavior. Use isolated databases
  and synthetic fixtures in tests.
- Validate Docker Compose when Docker is available. Record unavailable tooling and skipped
  checks explicitly.
- Before closing a phase, record results, known limitations, outstanding tasks, and
  architecture changes in IMPLEMENTATION_STATUS.md. Keep README.md and docs current.
