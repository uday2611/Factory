# Explainable root-cause analysis

Phase 5 implements FactoryTrace AI's evidence-based investigation workflow for IND06.
The method `rca-evidence-1.0.0` ranks physically plausible hypotheses from observed
manufacturing records, upstream lineage, and eligible pre-inspection ML outputs.
Scores are relative evidence support. These are observational associations and require
human verification before any conclusion about causation.

## Investigation and candidate generation

An investigation is anchored at the earliest recorded defective inspection for the selected
batch. NetworkX traces explicit upstream production relationships. Only completed upstream
events and readings visible at the cutoff are eligible. Prior inspections used for comparison
must be strictly earlier than the cutoff. The observed target inspection establishes the incident.
It supplies no pre-inspection predictive features. No scenario, planted cause, latent risk,
or other simulation truth is used by the runtime ranker.

| Candidate | Stage | Observational mechanism |
| --- | --- | --- |
| Material quality variation | Raw material reception | Material composition and hardness outside the operating envelope |
| Furnace temperature deviation | Heat treatment | Sustained or peak deviation from target temperature |
| Cooling rate variation | Controlled cooling | Rate and offset deviations |
| Machine wear | CNC machining | Tool wear and vibration evidence |
| Assembly deviation | Assembly | Torque deviations |
| Maintenance gap | Applicable upstream stage | Completed runs since service exceed the median of up to five preceding preventive intervals |

The direct mechanisms reuse the Phase 4 feature schema and operating ranges. A candidate
requires an observed range exceedance or an observed maintenance gap. A service-gap hypothesis
is included when there is no direct mechanism candidate at that stage, avoiding a separate
duplicate explanation from the same equipment evidence. Prior maintenance is available as
context for direct hypotheses. Candidate identities are linked to original process runs and
their origin batches, including explicit upstream batches when present. Empty or incomplete
traces can yield insufficient evidence.

Stage Isolation Forest margins contribute to anomaly strength if the active model's training
boundary precedes the investigated inspection. Earlier investigations use threshold evidence
only. Random Forest risk is displayed as context because it uses overlapping features.
This prevents later-trained models from contributing retrospectively to earlier defects.

## Scoring formula

For each observed feature, divide the distance outside its documented operating range by the
feature deviation scale to obtain nonnegative `d`. Transform it through `d/(1+d)`. Group
correlated feature channels by their maximum (for example, wear and vibration). `S` represents
the sustained typical deviation and `P` the peak deviation, with `P >= S`. The positive
Isolation Forest margin `M` is clipped to [0, 1] after division by 0.15.

The mechanism-specific bounds and normalization scales are defined in
[`signals.py`](../backend/app/rca/signals.py). For an indirect service-gap candidate,
`S = P = d/(1+d)`, where `d` is the excess completed-run count divided by the median
prior service interval. These candidates use the threshold-only anomaly formula.

```text
A = 0.75*S + 0.15*P + 0.10*M   (time-eligible ML)
A = 0.85*S + 0.15*P            (threshold-only)

score = clip(0.55*A + 0.10*T + 0.10*R + 0.10*C + 0.10*H + 0.05*E - 0.25*K, 0, 1)
```

| Term | Definition |
| --- | --- |
| A | Grouped anomaly strength as above |
| T | Temporal compatibility, 1 for a completed upstream run at or before the cutoff |
| R | Stage relevance, 1 for a direct physical mechanism, 0.5 for an indirect service-gap mechanism |
| C | Signed shared-resource association compared with nonshared reference batches |
| H | Signed association between historical persistent deviations and within-range histories |
| E | Fraction of primary mechanism feature channels observed |
| K | Conflicting local evidence, 1 for an isolated peak with normal typical values, 0.35 for elevated vibration with normal typical direct wear, combined by maximum |

All weights and observed component values are returned in the response. An actionable
hypothesis requires a score of at least 0.35 and a persistent deviation or maintenance gap.
Lower-scoring hypotheses remain visible for review. There is no fitted causal probability
or assumption that a large association proves a root cause.

### Comparison cohorts and evidence grouping

Shared-resource comparisons use up to 80 recent earlier-inspected batches with the same
material lot for a material candidate or the same stage machine for other mechanisms.
Nonshared batches are deterministically assigned by batch-code SHA-256 parity to the
reference cohort (up to 120) or historical cohort (up to 240). The historical cohort is
subdivided into persistent-deviation and within-range cases. The investigated and explicit
upstream batches are excluded from comparisons. Each comparator batch appears in at most
one cohort. All memberships, inspection timestamps, defect outcomes and source IDs are
retained in the audit.

For exposures with `f` failures among `n` batches and reference exposures with `g` failures
among `m` batches, C and H each use the signed and sample-size-shrunk difference in rates.

```text
association = ((f+1)/(n+2) - (g+1)/(m+2)) * n/(n+5) * m/(m+5)
```

If either cohort is empty, the association is zero and uncertainty is reported. Passing
peer outcomes are shown as conflicting evidence and are accounted for once in the signed
association. They do not receive an additional conflict penalty. A negative Isolation
Forest margin is contextualized within the anomaly group. Local discordant readings
are penalized by K once, and Random Forest risk has no separate ranking weight.
Resource-linked batch observations can remain statistically dependent at the lot or machine
level even when cohort batch identities are disjoint. The modest association weights and
shrinkage limit their influence, but the method does not perform causal adjustment.

## Audit and REST contract

The database transaction persists the investigation, ranked candidates, evidence links and
immutable focused lineage graph. The response includes the method, weights, complete
candidate score terms, observed feature values, signal details, cohort audit, uncertainty,
suggested verification procedures, source record IDs, and a source identity index. The
active model identity, artifact checksum, dataset version, training boundary, and eligibility
are recorded. A SHA-256 fingerprint over canonical analysis and graph JSON makes exact-repeat
snapshots identifiable. Repeating the same investigation with identical inputs returns the
existing record. Changes in the available evidence can produce a new record. Retrieval uses
the stored snapshots even if source observations or the active model later change.

| Endpoint | Response |
| --- | --- |
| `POST /api/investigations` | JSON body `{"batch_id":1987}` or a natural batch code. Returns `InvestigationResponse`, 201 for creation and 200 for an identical saved analysis. |
| `GET /api/investigations/{id}` | Complete persisted analysis, evidence index, fingerprint and creation time |
| `GET /api/investigations/{id}/graph` | Investigation ID, fingerprint and Cytoscape-compatible `graph.elements`; process event nodes include candidate ranks |
| `GET /api/incidents` | Paginated recorded defects, with inspection timestamp and latest associated investigation ID; query `page`, `page_size`, `search`, `investigated` |

An unknown record returns 404. A batch with no observed defect or a legacy investigation
without Phase 5 snapshots returns 409. An unavailable active model bundle or temporary
database failure returns 503. Invalid inputs return 422. Generated contract details are
available in `/docs` and `/openapi.json`. The graph uses the Phase 3 bounded lineage
response rather than loading the whole factory in the client.

## Evaluation

Run the offline evaluation from the project root after importing the demo and training
the Phase 4 bundle. Choose a new output path to preserve the prior recorded report.

```powershell
uv run --project backend --locked python -m app.rca evaluate --output docs/examples/rca-evaluation-new.json
```

The evaluator checks the imported observation dataset fingerprint and ranks every batch in
the active model's 480-batch chronological material-lot-disjoint holdout before reading
the separate ground-truth file. Top-1 measures whether the first hypothesis matches any
planted factor. Top-3 recall is the mean fraction of planted factors recovered in the
first three distinct hypotheses. MRR is the mean reciprocal rank of the first matching
hypothesis, using zero when no match exists. The primary denominator includes observed
defects with at least one planted factor. The one observed defect without a planted
factor is reported separately. Passing negative controls use the same ranking method
without the defective-inspection API gate, so spurious actionable attribution is measurable.

| Measured result | Value |
| --- | ---: |
| Held-out batches with matched truth | 480/480 |
| Observed defects | 111 |
| Defects with planted factors | 110 |
| Top-1 accuracy | 110/110 (100%) |
| Top-3 macro recall | 100% |
| Mean reciprocal rank | 1.000 |
| Multi-factor cases with all factors in top three | 20/20 |
| Defective planted cases with actionable hypothesis | 110/110 |
| Negative controls with any hypothesis | 43/43 |
| Negative controls with actionable false attribution | 1/43 (2.33%) |

| Scenario | Defective labeled cases | Top-1 | Top-3 recall | MRR |
| --- | ---: | ---: | ---: | ---: |
| A, furnace | 17 | 100% | 100% | 1.000 |
| B, cooling | 17 | 100% | 100% | 1.000 |
| C, wear | 21 | 100% | 100% | 1.000 |
| D, material | 15 | 100% | 100% | 1.000 |
| E, assembly | 20 | 100% | 100% | 1.000 |
| F, multi-factor | 20 | 100% | 100% | 1.000 |

The false attribution was cooling variation on passing batch 2203, score 0.4683. Its
observed median cooling rate was 10.751 against the configured upper limit of 10.5.
The normal defective batch 2124 with no planted cause had a nonactionable furnace
hypothesis at 0.3438. These results reflect the fictional simulator's detectable planted
relationships. The evaluation does not establish accuracy on industrial records, and
the comparison cohorts are not randomized experiments. The full recorded evaluation,
including per-batch rankings and evaluation-only labels, is in
[rca-evaluation.json](examples/rca-evaluation.json).

## Demonstrated investigations

Three investigations were created against the actual default SQLite demo. Exact-repeat
POST and persisted GET results were verified. Scenario labels below were joined after
ranking for demonstration. Numeric investigation IDs apply to the current local database.

| Scenario | Batch ID | Investigation | Ranked actionable hypotheses | Graph nodes/edges |
| --- | ---: | ---: | --- | ---: |
| A | 1987 | 1 | Furnace temperature 0.6412 | 76/167 |
| D | 1941 | 2 | Material quality 0.5984 | 65/144 |
| F | 1994 | 3 | Furnace 0.6054, wear 0.5890, material 0.5359 | 85/177 |

See [actual investigation summaries](examples/rca-investigations.json) and the
[saved multi-factor graph](examples/rca-investigation-graph.json). The latter loaded
successfully in headless Cytoscape.js with all 85 nodes and 177 edges.

The observed API creation times for these demonstrations were approximately 12–14 seconds
on the development machine. Investigation creation rebuilds the observation catalog and
focused lineage graph. Large-data optimization, interactive investigation UI, independent
factory validation and production deployment hardening are future work.
