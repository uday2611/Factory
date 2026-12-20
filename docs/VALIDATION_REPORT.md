# FactoryTrace AI complete verification — Phase 10

Synthetic industrial decision-support prototype, Team Nova / HACKDAY 2.0 / IND06.

## Scope and gap analysis

The starting repository completed Phases 0–7. Phase 9 reporting/guided demo and the explicitly requested what-if and credential-free copilot were missing. Added version-matched model analytics, a three-case guided workflow, original-record-backed PDF and impact CSV exports, a proportional inspection budget simulation, and a local structured evidence assistant. No live equipment control, calibrated causal or financial-loss claims are made. No Phase 11 work was begun.

## Verification matrix

| Scope | Verification |
| --- | --- |
| Initialization, idempotency, CSV/JSON validation, migrations | Existing Pytest ingestion/database integration suite |
| Lineage direction, temporal filters, disconnected records, source IDs | Existing lineage tests |
| Inference, chronological lot-disjoint split, leakage and negative controls | Existing ML tests, artifact report and RCA evaluation |
| Root cause, persistence, impact, source provenance, review | Existing RCA tests plus reporting integration |
| Simulation, copilot, PDF and CSV | New backend reporting integration, guided case API checks and browser workflows |
| Desktop/mobile, keyboard, error/empty states | Vitest and Chromium workflows |
| Security | Local source scan for common credential signatures, input validation and local trust model review |

## Performance

Baseline measured with TestClient on the actual default SQLite database, warm process, single call per route, including HTTP serialization and database/graph processing. These are local developer-machine observations; load and network benchmarking remain outstanding.

| Endpoint | Baseline ms |
| --- | ---: |
| Health | 7.62 |
| Factory overview | 323.90 |
| Batch detail | 41.90 |
| Combined lineage, batch 1994 | 4181.14 |
| Impact, investigation 3, 15 rows | 4396.03 |
| Defect risk, batch 1994 | 538.21 |
| Repeat investigation 1994 | 14505.50 |

Investigation creation previously built the same cutoff graph twice. The Phase 10 optimization passes the already constructed graph into focused lineage serialization. Tests verify the audit result remains reproducible. Graph construction and related-batch scanning are still the principal costs. The frontend keeps Cytoscape lazy-loaded and fetches the copilot/simulation only when requested. No unused production runtime dependency was identified in the declared stack.

## Reproduction

From project root, use the README test commands (`pytest`, Ruff, npm lint, typecheck, test, build, Playwright). On this Windows environment use a fresh project-local pytest `--basetemp`, and set `PLAYWRIGHT_BROWSERS_PATH` to the project cache. The Chromium run uses copies of the unchanged demo observations and active model bundle in the ignored `.cache` directory with an isolated SQLite database. Use the guided page to reproduce each scenario, and `/api/evaluation/report`, `/api/investigations/{id}/impact`, `/simulation`, `/copilot`, `/report.pdf` and `/impact.csv` to verify the report data.

## Known limitations

- The measured RCA report applies to the recorded synthetic holdout and model/dataset fingerprints. There was one actionable false attribution among 43 passing negative controls. Metrics do not establish industrial accuracy.
- The what-if tool calculates proportional inspection coverage and budget only. The copilot is a deterministic structured evidence assistant with preset topics.
- The default dataset demo cases depend on the bundled observation identifiers. A fresh installation needs model training before RCA. JSON/PDF exports are synthetic local reports.
- Local trust model without authentication, authorization or multi-user audit history. Joblib artifacts are trusted local files; never accept untrusted bundles. No credential strings matched the source signature scan; comprehensive secret scanning and external dependency advisory review remain outstanding.
- Docker is unavailable on this machine. No Docker runtime or external security certification is claimed. Accessibility checks cover browser keyboard/navigation/mobile workflows, not a complete WCAG conformance audit.

## Final measured results

| Check | Actual result |
| --- | --- |
| Pytest | 99 passed, 0 failures, 55.50 s (one existing Starlette HTTPX deprecation warning) |
| Ruff | Passed |
| TypeScript and ESLint | Passed |
| Vitest | 7 passed, 0 failures |
| Vite production build | Passed, 11.39 s |
| Playwright Chromium | 3 passed, 0 failures, 1.1 minutes |
| Guided scenarios API | All 3 passed; each lineage, RCA, impact, simulation, copilot, PDF and full CSV returned 200 |

### Guided scenario verification (actual default observations)

| Batch | Ranked first hypothesis | Related batches | Hypothetical $5/unit budget |
| --- | --- | ---: | ---: |
| 1987 | Furnace temperature, 0.641 | 1872 | $604,725 |
| 1941 | Material quality, 0.598 | 1839 | $722,830 |
| 1994 | Furnace temperature, 0.605 (wear 0.589, material 0.536 also recovered) | 1891 | $941,995 |

Each scenario was traced and re-investigated against the actual 2,400-batch database; all returned existing investigation IDs with HTTP 200. PDF signature and xref offsets passed, and full CSV row counts equalled actual impact totals. Scenario coverage 50% matched half the full simulated budget. The browser guided workflow also imported the demo, displayed the lineage and candidates, calculated impact and simulation, used the offline copilot and downloaded the PDF.

### Post-change measured API timings (ms, single calls)

| Health | Overview | Batch detail | Combined lineage | Risk | Analytics | Repeat investigation #3 | Impact #3 (5 rows) | PDF #3 | CSV #3 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 13.1 | 330.2 | 29.4 | 3410.4 | 482.0 | 25.1 | 7536.7 | 3429.9 | 4526.6 | 4032.1 |

The single observed repeat-investigation latency decreased from 14.51 s to 7.54 s while retaining the same investigation ID. These timings are directional developer measurements (other tests ran concurrently during the post-change run), not statistically rigorous latency percentiles. Large impact queries and large evidence responses remain costly. The 99-test suite includes the actual small-fixture post-ranking truth evaluation, leakage controls, artifact checks, repeat imports and deterministic audits. The existing full 480-batch holdout RCA report is version-matched; it records Top-1 100%, Top-3 recall 100%, MRR 1.0 for 110 planted defective batches, 20/20 multi-factor recovery, and 1/43 actionable negative-control false attributions. The full default holdout was not retrained or reranked in Phase 10.

Recomputed the root-cause summary directly from the archived per-batch rankings and post-ranking evaluation labels; the reported Top-1, Top-3, MRR and negative-control counts matched. The default database after repeated demo loading and the three guided case runs retained exactly 2,400 batches, 58,706 source records and three investigations, with zero SQLite foreign-key violations.
