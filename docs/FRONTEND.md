# Enterprise frontend and manufacturing digital twin

Phase 6 connects the React/TypeScript workspace to the actual FastAPI database endpoints.
It uses the existing Vite proxy, Tailwind design tokens, shadcn/ui button and card
components, lucide-react icons, Recharts for the quality and telemetry plots, and
Cytoscape.js for interactive focused production lineage and investigation graphs.

## Workspace

- Factory Overview shows actual production counts, observed defect rate, machines with
  threshold anomalies, saved investigation records, recorded quality trends and incidents.
- Digital Twin shows the six canonical manufacturing stages. Selecting a stage exposes
  the latest simulated telemetry, associated machine assessment, recent flags and runs.
- Production Explorer offers search, exact product/lot filters, inspection outcome and
  release date filters, server-side pagination, chronological run records, sensor charts,
  quality inspections, linked lineage and actual investigation snapshots.
- Incidents & Investigations lists observed incidents and can filter by saved investigation.
  Opening a defect batch displays its audit and allows a real POST investigation request.
- Data Management imports the demo or selected linked observation CSV/JSON files using
  the existing transactional ingestion API, displays validation details and dataset counts,
  and offers generated CSV header templates and synthetic sample JSON downloads.

The navigation uses hash-based routes compatible with the existing development and static
container servers. The sidebar, keyboard-accessible controls, status badges with text,
responsive grids, horizontal tables, loading, error and empty views support narrow screens.
Chart data tables and the graph node selector provide keyboard-accessible alternatives
to pointer-based chart and graph interactions. The simulation label is visible on every page.

## Metric definitions

| UI metric | Definition |
| --- | --- |
| Production batches | `production_batches` count from unified database |
| Observed defect rate | Sum of recorded defective units divided by sum of inspected units; unavailable if denominator is zero |
| Machines with anomalies | Machines whose latest recorded run has at least one observed operating-range flag; stage 1 uses incoming material ranges, stages 2–5 use existing sensor rules |
| Active investigations | Saved investigation record count; the current backend has no close/resolution lifecycle |
| Quality trend | Observed daily defective-unit rate for the 14 UTC calendar days ending on the latest inspection date; missing-inspection days have null rate |
| Inspection outcomes | Actual pass/fail counts and remaining other outcomes; the ring represents pass/fail records |

The latest run is chosen per machine by recorded start time and run ID. A range flag
occurs when a recorded, comparable sensor/material value exceeds its documented limit.
The twin shows latest observed readings for the latest stage run, with source record IDs.
Recent flags are capped at 12 per stage from up to five recently started runs per machine,
and recent production records are capped at eight per stage. Anomaly counts use only the
latest run per machine. The inspection-stage status reflects observed quality results
instead of counting an inspection failure as a machine sensor anomaly. No assessment is
shown when there are no comparable records. The snapshot reports historical simulated
observations, not live PLC/SCADA equipment availability or generated real-time telemetry.

## Data source and API behavior

`GET /api/factory/overview` performs aggregate and bounded read queries in the existing
consistent SQLite read transaction. It does not open the simulation ground-truth files.
The source data remains in the unified manufacturing database. Other views call the
existing paginated batch, detail, incident, lineage and investigation endpoints. The
investigation graph is lazy-loaded on demand. A missing model bundle produces an explicit
backend error when running an investigation. The Phase 4 training CLI can prepare a model
on a fresh installation, using the command described in the README.

CSV and JSON upload validation is authoritative on the backend. Rejected imports leave
the database unchanged. Repeated demo imports report exact duplicates. Downloadable CSV
headers and JSON samples derive from the backend's accepted observation types. The JSON
samples contain one valid-shaped record from the bundled demo; linked records must also
exist before importing dependent data.
