# Phase 3 — Production lineage graph

FactoryTrace AI builds a directed NetworkX `MultiDiGraph` from the normalized SQLite
observations in a consistent read transaction. Each request reconstructs its as-of
graph from persisted manufacturing records. The API returns a bounded view of the
investigation context for later use by Cytoscape.js.

## Temporal context

The investigated batch is resolved by natural batch code or numeric SQLite ID. For
a defective batch, the default cutoff is its earliest inspection reporting a failure,
positive defective-unit count, or recorded nonconformance. A caller's `as_of` date-time
can narrow the cutoff. A later date-time is clamped to that earliest defect.

For a batch with no observed defect, the default uses its latest inspection, completion,
or latest recorded production activity, in that order. An undated, disconnected legacy
batch returns its batch-only graph when no explicit cutoff is supplied.

- Released batches, received lots, and installed machines are eligible by the cutoff.
  Undated legacy resources may be present where their relationships are known.
- Process events are eligible from their start time. An event still underway at the
  cutoff has a null graph end time, even if its eventual completion exists in SQLite.
- Measurements and inspections must have been recorded at or before the cutoff.
  Completion timestamps and inspection outcomes after the cutoff are excluded.
- Completed maintenance is visible by the cutoff. The backward trace selects the
  most recent relevant maintenance completed before each machine's investigated run.
- Explicit output relationships become visible at run completion. Future output
  batches and events are excluded. Production-window comparisons use only intervals
  visible at the cutoff.

All timestamps are normalized to UTC. The response reports the effective `as_of`,
`cutoff_reason`, and the visible `defect_inspection_id`. A requested cutoff before
the batch release returns HTTP 422. An unknown batch or a graph node unavailable
at the cutoff returns HTTP 404.

## Node and relationship semantics

Node IDs are stable strings of the form `type:database_id`, such as
`production_batch:1011` or `process_event:6061`. A node references a real persisted
row (a flagged sensor node references a scalar process reading).

| Node type | Record |
| --- | --- |
| `material_lot` | Received material lot, composition, mass |
| `production_batch` | Batch identity, product, quantity, release and visible completion |
| `machine` | Machine identity and installed date |
| `manufacturing_stage` | Seeded canonical stage master record |
| `process_event` | Production run and visible timestamps |
| `sensor_anomaly` | Observed measurement crossing a documented threshold |
| `maintenance_event` | Completed service record and service type |
| `quality_inspection` | Observed inspection outcome and quality measurements |

Each edge is oriented from subject to object according to its recorded relationship.
Multiple directed relationship types between the same nodes are supported.

| Edge type | Direction and evidence |
| --- | --- |
| `SUPPLIED_TO` | Material lot → batch, or material lot → explicit consuming run. Material and batch/input records substantiate the link. |
| `RECORDED_EVENT` | Batch → run, run → sensor flag, machine → maintenance event. Source event and resource records support the link. |
| `PROCESSED_BY` | Run → machine. The run and equipment records identify the actual equipment. |
| `PASSED_THROUGH` | Run → manufacturing stage. The run record identifies its stage. |
| `INSPECTED_BY` | Batch/run → inspection. Inspection and batch/run records support the relationship. |
| `FOLLOWED_BY` | Earlier run → subsequent run of the same batch, where the earlier run ended before the next start. Both run records provide evidence. |
| `CONSUMED_BY` | Explicit input batch → run, supported by a persisted input link. |
| `PRODUCED` | Run → explicit output batch, supported by a persisted output link and completed run. |
| `SHARED_RESOURCE` | Investigated batch → displayed related batch. The edge is an association and its evidence identifies the shared material, equipment, event or production window. |

The backward traversal follows the incoming material and producer edges, outgoing
direct run and inspection edges, and producer input relationships recursively.
Each visited run supplies its stage, machine, sensor flags, inspection and relevant
prior maintenance. Visited sets prevent loops even for inconsistent explicit transformation
links. Machine and stage references are followed only for this targeted context.

The default Phase 1 dataset records six operations per single production batch.
Explicit split/merge input and output links are used when such records exist in
SQLite. Forward tracing follows those explicit links with NetworkX directed reachability
and uses shared-resource analysis to find associated batches.

## Shared-resource analysis

Related records are evaluated using the same as-of graph as the investigated batch.

| Match kind | Meaning |
| --- | --- |
| `material_lot` | Both batch contexts reference the same persisted input lot. |
| `machine` | Both have visible events using the same machine. The closest event pair and interval gap are returned. |
| `production_window` | Visible events in the same manufacturing stage overlap or fall within the configured interval gap (default 60 minutes). |
| `process_event` | Both batch contexts are explicitly associated with the same event. |
| `downstream_batch` | The batch is reachable by a sequence of recorded consumed/produced edges. The directed node path is returned. |

Machine sharing may span the entire recorded history up to the defect cutoff.
Production-window matching has its own configurable gap limit. Related records are
ordered by direct downstream transformation, shared event, shared lot, then
equipment/window proximity and stable batch ID. The relationships define investigation
context. Root-cause scoring belongs to a subsequent phase.

`SHARED_RESOURCE` edges are added only to the focused forward/combined response.
The graph avoids an unbounded all-to-all set of pairwise batch edges.

## Sensor flag rules

Each flag is derived from a real normalized `process_readings` record using an
interpretable observation-level rule. Furnace and assembly comparisons use the
measured target from the same run, source observation and timestamp. A missing
measured target cannot trigger such a flag. Stage and measurement units are validated
against the rule. Normal and negative-control batches can have threshold flags.

| Monitored value | Flag condition |
| --- | --- |
| Furnace temperature | Absolute deviation from recorded setpoint > 12°C |
| Cooling rate | Absolute deviation from synthetic nominal 9°C/min > 1.5°C/min |
| CNC tool wear | > 0.18 mm |
| CNC vibration | > 2.35 mm/s, derived from the synthetic wear/vibration relationship |
| Assembly torque | Absolute deviation from recorded target > 1.5 N·m |

These simple flags populate the sensor-anomaly nodes with observable evidence.
They use the documented Phase 1 simulation tolerances. Statistical anomaly detection,
evaluation and root-cause inference remain future work. The graph never accesses
the separate simulation ground-truth labels.

## REST endpoints

| Endpoint | Query parameters |
| --- | --- |
| `GET /api/lineage/{batch_id}` | `direction=backward\|forward\|both` (default backward), `as_of`, `max_nodes` (1–1000, default 300), `related_limit` (1–50, default 15), `window_minutes` (0–10080, default 60) |
| `GET /api/batches/{batch_id}/related` | `as_of`, `window_minutes`, `page`, `page_size` (maximum 200) |
| `GET /api/graph/explore` | Required `batch_id` and `node_id`, optional `as_of`, `depth` (0–4, default 1), `max_nodes` (1–1000, default 100) |

A backward trace shows the targeted upstream records. Forward mode shows the
related-batch associations and the actual graph records supporting them. Combined mode
adds the related associations to the backward trace. Graph exploration uses a bounded
breadth-first neighborhood with original edge directions and the same investigated
batch cutoff. Depth and node limits keep the response focused even when a machine
has many recorded batch events.

`LineageResponse` contains the investigation context, `focus_node`, `direction`,
`ordered_process_events`, `upstream_batch_ids`, `related_batches`, `related_total`,
`window_minutes`, `elements`, node/edge counts, `truncated`, warnings, and source
`evidence`. The ordered process-event list identifies displayed upstream runs in
chronological order. The related-batch endpoint returns an independent paginated
envelope and match evidence. Each match includes its resource node, optional focal and
related event IDs, interval gap, context node IDs, explicit production path when
applicable, and original source record IDs.

`truncated` indicates a node budget or related-batch count limit was reached. Each
returned edge has both endpoints present. Related pages report the full match count.

### Cytoscape.js contract and evidence

The response `elements` object has `nodes` and `edges` arrays. Each element has a
`data` object directly compatible with Cytoscape's element format:

```json
{
  "data": {
    "id": "process_event:6061",
    "type": "process_event",
    "record_id": 6061,
    "label": "RUN-f08911353cff5f7c827dd5276af9ec72",
    "source_record_ids": [9079],
    "occurred_at": "2025-01-22T08:28:23Z",
    "ended_at": "2025-01-22T08:43:23Z",
    "attributes": {
      "stage_id": 1,
      "operation": "raw_material_reception",
      "run_code": "RUN-f08911353cff5f7c827dd5276af9ec72"
    }
  }
}
```

Edge data includes a unique `id`, `source`, `target`, `relationship`,
`source_record_ids`, time and attributes. Graph evidence is an index of the referenced
`source_records` rows including their ID, source system, record type and original
external ID. Seeded stage nodes have no ingested source record. Their stage relationship
is supported by the ingested run. All material and event edges reference original
persisted records.

The completed example responses can be passed directly into
`cytoscape({ elements: response.elements })`. Both exported examples were successfully
loaded using the project's installed Cytoscape.js dependency in headless mode.

## Actual lineage demonstration

The verified local database contained 2,400 batches. This trace was obtained through the
API for actual failed batch `BAT-496d62e89cb45a33bb4fbf0d402eef40` (database ID 1011).
Its final inspection (ID 1011, source record 57317) occurred on **2025-01-22 at
12:15:23 UTC**, with 121 inspected units and 1 defective unit. That inspection is
the effective investigation cutoff.

| Stage | Actual machine | UTC interval, Jan 22 | Source record ID |
| --- | --- | --- | ---: |
| Raw material reception | Reception station 01 | 08:28:23–08:43:23 | 9079 |
| Furnace and heat treatment | Heat treatment furnace 02 | 08:49:23–09:59:23 | 9080 |
| Controlled cooling | Cooling station 03 | 10:05:23–10:37:23 | 9081 |
| CNC machining | CNC machining center 03 | 10:40:23–11:20:23 | 9082 |
| Assembly | Assembly station 01 | 11:30:23–11:52:23 | 9083 |
| Final quality inspection | Inspection station 02 | 12:01:23–12:15:23 | 9084 |

The raw material lot is `LOT-63dd60a8f9c352588da6317dee1ee8f4` (source record 223).
The furnace recorded four temperature measurements between 880.486°C and 882.578°C
against an 850°C recorded setpoint. Source records 21459–21462 support the four
temperature flags. These observed measurements provide evidence for subsequent
investigation and evaluation.

The complete backward graph has 31 nodes, 36 directed edges, and 25 original source
record references. It contains all eight node types and six prior maintenance events.
The paginated related query found 959 batches sharing eligible resources or production
windows at the defect cutoff. The combined graph with a three-batch display limit
contains 45 nodes, 76 edges, and 39 original source record references.

- [Complete backward API response](examples/lineage-demo.json)
- [Combined graph with three related batches](examples/lineage-shared-demo.json)

Reproduce the queries against the loaded default database:

```powershell
curl.exe "http://127.0.0.1:8000/api/lineage/BAT-496d62e89cb45a33bb4fbf0d402eef40"
curl.exe "http://127.0.0.1:8000/api/lineage/BAT-496d62e89cb45a33bb4fbf0d402eef40?direction=both&related_limit=3"
curl.exe "http://127.0.0.1:8000/api/batches/BAT-496d62e89cb45a33bb4fbf0d402eef40/related?page_size=3"
curl.exe "http://127.0.0.1:8000/api/graph/explore?batch_id=1011&node_id=production_batch:1011&depth=1"
```

The internal snapshot is built in memory on each request and is intended for the
local demo's dataset size. This provides fresh temporal data after imports. Larger
deployments may require indexed subgraph loading or versioned graph caching.
