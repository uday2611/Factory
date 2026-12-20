# Investigation workspace and cross-batch impact

Phase 7 adds a dedicated investigation workspace and impact page. Select an observed defect
from the incident picker, create or resume an audited investigation, inspect its stored
lineage graph and ranked candidates, and save a human review status and note. Graph node
selection resolves the attached source IDs to the original persisted synthetic payloads.
The original source payload is shown as stored, including any fields outside the analysis
cutoff. The ranking and impact calculations use the temporal graph's cutoff-filtered evidence.

## API contracts

| Endpoint | Purpose |
| --- | --- |
| `GET /api/source-records/{record_id}` | Original source payload, source system/type, external identity, import time and canonical hash |
| `GET /api/investigations/{id}/review` | Pending by default, or persisted review status, note and update timestamp |
| `POST /api/investigations/{id}/review` | Save `{"status":"in_review","note":"Review tooling evidence"}`. Allowed statuses are pending, in_review and reviewed. |
| `GET /api/investigations/{id}/impact` | Paginated related batches, explanations, flags, source IDs, aggregate priorities, shared resource counts and simulated exposure |

The additive schema-version-4 migration creates `investigation_reviews` with a foreign key
to the saved investigation. Human notes and status are separate from the immutable RCA
fingerprint. Status changes do not assert confirmed causation. The app remains local and
trusted; reviewer authentication and a full history of note edits are future capabilities.

## Impact method `impact-1.0.0`

The engine uses the saved investigation cutoff and the existing NetworkX upstream and
related-batch functions. The assessment includes actual shared material lots, machines,
production windows, common process events and explicit downstream paths. Relevant flags
are the original threshold anomalies on related matched events; the material check reuses
the documented material operating ranges. A match is candidate-related when it shares
the actionable hypothesis's focal process event or originating material lot.

| Priority | Rule |
| --- | --- |
| Higher inspection priority | An actionable focal mechanism has a matched related event with an observed threshold flag, or an associated lot has an observed material-range breach |
| Further investigation required | Other strong resources or actionable-mechanism links, matched flags, or missing/nonpassing observed inspection |
| Lower observed risk | Earlier inspection passed, matched events have no threshold flag, and only weaker resource connections are present |

An inspection outcome is always shown separately from the recommended priority. A shared
resource or anomaly does not establish a defect. The comparisons use all eligible
observations in the current database at the cutoff; late imported historical records can
change the input. The output is sorted by priority and stable batch ID. SHA-256 fingerprints
cover the saved investigation fingerprint, impact method, window, cost and all ordered
impact rows. Identical inputs and versions yield identical results across pages.

The default production-window gap is 60 minutes. Machine and material matches can span
the full available history at the cutoff, so the results may include many batches. Users
can adjust `window_minutes` (0–10080), `cost_per_unit` (0–100000) and pagination.

The simulated financial exposure estimates a hypothetical additional inspection budget.
For each higher-priority or further-review batch, multiply its recorded production quantity
by the user-supplied USD inspection cost per unit (default $5). Lower-risk batches have
zero incremental budget under this scenario. The total sums rounded row amounts, and the
unit totals are grouped by recorded unit. This calculation uses assumptions rather than
actual costs, scrap rates or calibrated loss probabilities.

## Frontend

The dedicated workspace preserves the existing batch-detail investigation panel. The
workspace includes incident summary, selected batch, stored graph, score contributions,
supporting/conflicting evidence, related process events, original source-record inspection
and editable review status. Graph zoom, pan, fit, type filtering and node selection support
mouse and keyboard controls. The impact page includes resource counts, actual inspection
outcomes, priority reasons, source inspection, and the configurable exposure calculation.
