from datetime import datetime, timedelta
from itertools import pairwise

import networkx as nx
import pytest
from app.config import Settings
from app.lineage.anomalies import evaluate_reading
from app.lineage.graph import build_graph, node_id
from app.main import create_app
from app.models import (
    Machine,
    MaintenanceEvent,
    MaterialLot,
    ProcessReading,
    ProductionBatch,
    ProductionRun,
    QualityInspection,
    RunBatchLink,
    RunMaterialInput,
    SourceRecord,
)
from app.synthetic.config import GeneratorConfig
from app.synthetic.export import export_dataset
from app.synthetic.generator import STAGES, generate_dataset
from fastapi.testclient import TestClient
from sqlalchemy import select

BASE_TIME = datetime(2025, 1, 1, 6)


def at(minutes):
    return BASE_TIME + timedelta(minutes=minutes)


def source(session, kind, code):
    record = SourceRecord(
        source_system="synthetic-lineage-test",
        record_type=kind,
        external_id=code,
        payload={"code": code},
    )
    session.add(record)
    session.flush()
    return record.id


def persist(session, record):
    session.add(record)
    session.flush()
    return record


def lot(session, code):
    return persist(
        session,
        MaterialLot(
            lot_code=code,
            material_code="SYN-STEEL",
            received_at=at(-3000),
            received_mass_kg=900,
            source_record_id=source(session, "material_lots", code),
        ),
    )


def machine(session, stage, code):
    return persist(
        session,
        Machine(
            machine_code=code,
            name=f"Synthetic machine {code}",
            stage_id=stage,
            installed_at=at(-3600),
            source_record_id=source(session, "machines", code),
        ),
    )


def batch(session, code, material, release, completion=None):
    return persist(
        session,
        ProductionBatch(
            batch_code=code,
            product_code="SYN-COMPONENT",
            quantity=20,
            unit="pcs",
            material_lot_id=material.id if material else None,
            material_consumed_kg=10 if material else None,
            released_at=at(release) if release is not None else None,
            completed_at=at(completion) if completion is not None else None,
            source_record_id=source(session, "production_batches", code),
        ),
    )


def run(session, code, equipment, batch_id, start, end):
    return persist(
        session,
        ProductionRun(
            run_code=code,
            operation=STAGES[equipment.stage_id - 1].name,
            machine_id=equipment.id,
            stage_id=equipment.stage_id,
            batch_id=batch_id,
            started_at=at(start),
            ended_at=at(end) if end is not None else None,
            source_record_id=source(session, "production_runs", code),
        ),
    )


def inspection(session, code, batch_id, run_id, minute, outcome):
    return persist(
        session,
        QualityInspection(
            inspection_code=code,
            batch_id=batch_id,
            run_id=run_id,
            inspected_at=at(minute),
            outcome=outcome,
            inspected_units=20,
            defective_units=1 if outcome == "fail" else 0,
            source_record_id=source(session, "inspection_results", code),
        ),
    )


def maintenance(session, code, equipment, start, end):
    return persist(
        session,
        MaintenanceEvent(
            maintenance_code=code,
            machine_id=equipment.id,
            started_at=at(start),
            completed_at=at(end),
            maintenance_type="preventive_service",
            runs_since_previous_service=5,
            source_record_id=source(session, "maintenance_history", code),
        ),
    )


def reading(session, code, event, minute, values):
    evidence = source(session, "sensor_observation", code)
    return [
        persist(
            session,
            ProcessReading(
                run_id=event.id,
                parameter=parameter,
                value=value,
                unit=unit,
                observed_at=at(minute),
                source_record_id=evidence,
            ),
        )
        for parameter, value, unit in values
    ]


def run_link(session, event, product, direction):
    code = f"{event.run_code}-{product.batch_code}-{direction}"
    return persist(
        session,
        RunBatchLink(
            run_id=event.id,
            batch_id=product.id,
            direction=direction,
            quantity=10,
            unit="pcs",
            source_record_id=source(session, "run_batch_links", code),
        ),
    )


@pytest.fixture
def factory():
    with TestClient(create_app(Settings(database_url="sqlite:///:memory:"))) as client:
        database = client.app.state.database
        with database.session_factory.begin() as session:
            lot_a = lot(session, "LOT-A")
            lot_b = lot(session, "LOT-B")
            machines = {stage: machine(session, stage, f"M-{stage}") for stage in range(1, 7)}
            alternative_furnace = machine(session, 2, "M-2-ALT")

            anchor = batch(session, "ANCHOR", lot_a, 10, 260)
            events = [
                run(session, f"RUN-{stage}", machines[stage], anchor.id, start, end)
                for stage, (start, end) in enumerate(
                    [(10, 20), (30, 90), (100, 140), (150, 185), (195, 220), (230, 240)],
                    1,
                )
            ]
            future_event = run(session, "FUTURE-RUN", machines[6], anchor.id, 250, 260)
            failed = inspection(session, "FAIL-INSPECTION", anchor.id, events[-1].id, 240, "fail")
            future_inspection = inspection(
                session, "LATER-INSPECTION", anchor.id, future_event.id, 260, "pass"
            )
            prior = maintenance(session, "PRIOR-SERVICE", machines[2], -100, -90)
            later = maintenance(session, "POST-OPERATION-SERVICE", machines[2], 95, 100)
            future_service = maintenance(session, "FUTURE-SERVICE", machines[2], 245, 250)
            hot = reading(
                session,
                "URGENT-TEMP",
                events[1],
                45,
                [
                    ("temperature_c", 880, "C"),
                    ("setpoint_c", 850, "C"),
                ],
            )[0]
            normal = reading(
                session,
                "NORMAL-TEMP",
                events[1],
                50,
                [
                    ("temperature_c", 851, "C"),
                    ("setpoint_c", 850, "C"),
                ],
            )[0]
            targetless = reading(
                session, "NO-TARGET", events[1], 55, [("temperature_c", 900, "C")]
            )[0]
            wear = reading(session, "WEAR-FLAG", events[3], 160, [("tool_wear_mm", 0.30, "mm")])[0]

            lot_match = batch(session, "LOT-MATCH", lot_a, -30, 0)
            machine_match = batch(session, "MACHINE-MATCH", lot_b, -30, 300)
            run(session, "EARLIER-FURNACE", machines[2], machine_match.id, 0, 20)
            inspection(session, "FUTURE-MATCH-INSPECTION", machine_match.id, None, 300, "fail")
            window_match = batch(session, "WINDOW-MATCH", lot_b, 35, 100)
            run(session, "WINDOW-RUN", alternative_furnace, window_match.id, 45, 75)
            future_batch = batch(session, "FUTURE-BATCH", lot_a, 241, 275)
            future_furnace = run(session, "FUTURE-FURNACE", machines[2], future_batch.id, 250, 260)
            after_cutoff = reading(
                session,
                "FUTURE-READING",
                future_furnace,
                255,
                [
                    ("temperature_c", 905, "C"),
                    ("setpoint_c", 850, "C"),
                ],
            )[0]
            distant = batch(session, "DISTANT", lot_b, -2000, -1900)
            run(session, "DISTANT-OPERATION", alternative_furnace, distant.id, -2000, -1980)
            disconnected = batch(session, "DISCONNECTED", None, None)
            ids = {
                "anchor": anchor.id,
                "lots": (lot_a.id, lot_b.id),
                "machines": {stage: equipment.id for stage, equipment in machines.items()},
                "events": [event.id for event in events],
                "failed": failed.id,
                "prior": prior.id,
                "later": later.id,
                "future_service": future_service.id,
                "hot": hot.id,
                "normal": normal.id,
                "targetless": targetless.id,
                "wear": wear.id,
                "future_event": future_event.id,
                "future_inspection": future_inspection.id,
                "future_batch": future_batch.id,
                "after_cutoff": after_cutoff.id,
                "lot_match": lot_match.id,
                "machine_match": machine_match.id,
                "window_match": window_match.id,
                "distant": distant.id,
                "disconnected": disconnected.id,
            }
        yield client, ids


def graph_nodes(response):
    return {node["data"]["id"]: node["data"] for node in response["elements"]["nodes"]}


def graph_edges(response):
    return [edge["data"] for edge in response["elements"]["edges"]]


def assert_valid_elements(response):
    nodes = graph_nodes(response)
    edges = graph_edges(response)
    assert len(nodes) == response["node_count"] == len(response["elements"]["nodes"])
    assert len(edges) == response["edge_count"] == len({edge["id"] for edge in edges})
    for edge in edges:
        assert edge["source"] in nodes and edge["target"] in nodes
        assert edge["source_record_ids"]
    evidence = {record["id"] for record in response["evidence"]}
    references = {
        source_id
        for element in [*nodes.values(), *edges]
        for source_id in element["source_record_ids"]
    }
    assert references <= evidence
    if response["as_of"] is not None:
        cutoff = datetime.fromisoformat(response["as_of"])
        for element in [*nodes.values(), *edges]:
            for field in ("occurred_at", "ended_at"):
                if element.get(field):
                    assert datetime.fromisoformat(element[field]) <= cutoff


def test_graph_is_directed_and_has_only_real_source_references(factory):
    client, ids = factory
    with client.app.state.database.session_factory() as session:
        graph = build_graph(session, at(240), session.get(ProductionBatch, ids["anchor"]))
        assert isinstance(graph, nx.MultiDiGraph)
        assert graph.is_directed()
        source_ids = set(session.scalars(select(SourceRecord.id)))
        for _, data in graph.nodes(data=True):
            assert data["type"] and set(data["source_record_ids"]) <= source_ids
        for _, _, data in graph.edges(data=True):
            assert data["source_record_ids"] and set(data["source_record_ids"]) <= source_ids
        assert node_id("production_batch", ids["future_batch"]) not in graph
        assert node_id("process_event", ids["future_event"]) not in graph


def test_backward_trace_reconstructs_six_stages_and_edge_direction(factory):
    client, ids = factory
    data = client.get("/api/lineage/ANCHOR").json()
    assert_valid_elements(data)
    nodes = graph_nodes(data)
    edges = graph_edges(data)
    assert data["as_of"] == "2025-01-01T10:00:00Z"
    assert data["cutoff_reason"] == "first_defect_inspection"
    assert data["defect_inspection_id"] == ids["failed"]
    assert data["ordered_process_events"] == [
        node_id("process_event", key) for key in ids["events"]
    ]
    assert {node["type"] for node in nodes.values()} == {
        "material_lot",
        "production_batch",
        "machine",
        "manufacturing_stage",
        "process_event",
        "sensor_anomaly",
        "maintenance_event",
        "quality_inspection",
    }
    assert {node["record_id"] for node in nodes.values() if node["type"] == "sensor_anomaly"} == {
        ids["hot"],
        ids["wear"],
    }
    assert {
        node["record_id"] for node in nodes.values() if node["type"] == "maintenance_event"
    } == {
        ids["prior"],
    }
    actual = {(edge["source"], edge["target"], edge["relationship"]) for edge in edges}
    anchor = node_id("production_batch", ids["anchor"])
    assert (node_id("material_lot", ids["lots"][0]), anchor, "SUPPLIED_TO") in actual
    for stage, event_id in enumerate(ids["events"], 1):
        event = node_id("process_event", event_id)
        assert (anchor, event, "RECORDED_EVENT") in actual
        assert (event, node_id("machine", ids["machines"][stage]), "PROCESSED_BY") in actual
        assert (event, node_id("manufacturing_stage", stage), "PASSED_THROUGH") in actual
    for first, second in pairwise(ids["events"]):
        assert (
            node_id("process_event", first),
            node_id("process_event", second),
            "FOLLOWED_BY",
        ) in actual
    assert (anchor, node_id("quality_inspection", ids["failed"]), "INSPECTED_BY") in actual
    assert nodes[anchor]["ended_at"] is None
    assert all(
        node["type"] != "production_batch" or node["id"] == anchor for node in nodes.values()
    )
    assert {row["id"] for row in data["evidence"]} == {
        source_id
        for element in [*nodes.values(), *edges]
        for source_id in element["source_record_ids"]
    }
    assert any(row["external_id"] == "URGENT-TEMP" for row in data["evidence"])


def test_cutoff_clamps_later_requests_and_masks_unfinished_events(factory):
    client, ids = factory
    later = client.get("/api/lineage/ANCHOR", params={"as_of": "2025-01-01T12:00:00Z"}).json()
    assert later == client.get("/api/lineage/ANCHOR").json()
    early = client.get("/api/lineage/ANCHOR", params={"as_of": "2025-01-01T08:00:00+01:00"}).json()
    assert_valid_elements(early)
    assert early["as_of"] == "2025-01-01T07:00:00Z"
    assert early["cutoff_reason"] == "requested_as_of"
    assert early["defect_inspection_id"] is None
    nodes = graph_nodes(early)
    furnace = nodes[node_id("process_event", ids["events"][1])]
    assert furnace["ended_at"] is None
    assert node_id("process_event", ids["events"][2]) not in nodes
    assert node_id("quality_inspection", ids["failed"]) not in nodes
    assert node_id("maintenance_event", ids["later"]) not in nodes
    assert (
        client.get("/api/lineage/ANCHOR", params={"as_of": "2025-01-01T05:00:00Z"}).status_code
        == 422
    )


def test_related_batches_match_actual_lots_machines_and_windows(factory):
    client, ids = factory
    response = client.get("/api/batches/ANCHOR/related", params={"page_size": 20})
    assert response.status_code == 200
    data = response.json()
    related = {item["batch_code"]: item for item in data["items"]}
    assert set(related) == {"LOT-MATCH", "MACHINE-MATCH", "WINDOW-MATCH"}
    assert {match["kind"] for match in related["LOT-MATCH"]["matches"]} == {"material_lot"}
    machine_matches = {match["kind"]: match for match in related["MACHINE-MATCH"]["matches"]}
    assert machine_matches["machine"]["resource_node_id"] == node_id("machine", ids["machines"][2])
    assert machine_matches["machine"]["gap_minutes"] == 10
    assert related["MACHINE-MATCH"]["inspection_outcome"] is None
    assert related["MACHINE-MATCH"]["completed_at"] is None
    assert {match["kind"] for match in related["WINDOW-MATCH"]["matches"]} == {"production_window"}
    assert related["WINDOW-MATCH"]["matches"][0]["gap_minutes"] == 0
    assert data["total"] == 3
    evidence = {row["id"] for row in data["evidence"]}
    assert all(
        set(match["source_record_ids"]) <= evidence
        for item in data["items"]
        for match in item["matches"]
    )
    page1 = client.get("/api/batches/ANCHOR/related?page=1&page_size=1").json()
    page2 = client.get("/api/batches/ANCHOR/related?page=2&page_size=1").json()
    assert page1["items"][0]["batch_code"] == "LOT-MATCH"
    assert page1["items"][0]["batch_id"] != page2["items"][0]["batch_id"]
    assert page1["total_pages"] == 3
    zero_window = client.get("/api/batches/ANCHOR/related?window_minutes=0").json()
    machine_item = next(
        item for item in zero_window["items"] if item["batch_code"] == "MACHINE-MATCH"
    )
    assert {match["kind"] for match in machine_item["matches"]} == {"machine"}


def test_forward_and_combined_graphs_are_focused_and_bounded(factory):
    client, ids = factory
    for direction in ("forward", "both"):
        data = client.get(f"/api/lineage/ANCHOR?direction={direction}&related_limit=2").json()
        assert_valid_elements(data)
        assert data["related_total"] == 3 and len(data["related_batches"]) == 2
        assert data["truncated"]
        nodes = graph_nodes(data)
        shared = [edge for edge in graph_edges(data) if edge["relationship"] == "SHARED_RESOURCE"]
        assert len(shared) == 2
        for edge in shared:
            assert edge["source"] == node_id("production_batch", ids["anchor"])
            assert nodes[edge["target"]]["type"] == "production_batch"
            assert all(resource in nodes for resource in edge["attributes"]["resource_node_ids"])
        assert node_id("production_batch", ids["future_batch"]) not in nodes
    combined = client.get("/api/lineage/ANCHOR?direction=both").json()
    assert len(combined["ordered_process_events"]) == 6
    limited = client.get("/api/lineage/ANCHOR?direction=both&max_nodes=2").json()
    assert_valid_elements(limited)
    assert limited["truncated"] and limited["node_count"] <= 2


def test_graph_exploration_has_bounded_depth_and_same_temporal_cutoff(factory):
    client, ids = factory
    params = {
        "batch_id": "ANCHOR",
        "node_id": node_id("machine", ids["machines"][2]),
        "depth": 1,
        "max_nodes": 2,
    }
    response = client.get("/api/graph/explore", params=params)
    assert response.status_code == 200
    data = response.json()
    assert_valid_elements(data)
    assert data["as_of"] == "2025-01-01T10:00:00Z"
    assert data["node_count"] == 2 and data["truncated"]
    assert data["focus_node"] in graph_nodes(data)
    zero = client.get("/api/graph/explore", params={**params, "depth": 0}).json()
    assert zero["node_count"] == 1 and zero["edge_count"] == 0 and not zero["truncated"]
    future = client.get(
        "/api/graph/explore",
        params={
            **params,
            "node_id": node_id("process_event", ids["future_event"]),
        },
    )
    assert future.status_code == 404


def test_disconnected_legacy_batch_returns_safe_isolated_graph(factory):
    client, ids = factory
    data = client.get("/api/lineage/DISCONNECTED").json()
    assert_valid_elements(data)
    assert data["as_of"] is None and data["cutoff_reason"] == "undated_batch"
    assert data["node_count"] == 1 and data["edge_count"] == 0
    assert data["warnings"] and data["ordered_process_events"] == []
    assert client.get("/api/batches/DISCONNECTED/related").json()["total"] == 0
    response = client.get(
        "/api/graph/explore",
        params={
            "batch_id": "DISCONNECTED",
            "node_id": node_id("production_batch", ids["disconnected"]),
        },
    ).json()
    assert response["node_count"] == 1
    assert client.get("/api/lineage/UNKNOWN").status_code == 404
    assert client.get("/api/batches/UNKNOWN/related").status_code == 404


def test_explicit_input_output_links_trace_upstream_and_multi_hop_downstream(factory):
    client, ids = factory
    database = client.app.state.database
    with database.session_factory.begin() as session:
        equipment = session.get(Machine, ids["machines"][1])
        anchor = session.get(ProductionBatch, ids["anchor"])
        material = session.get(MaterialLot, ids["lots"][1])
        upstream = batch(session, "UPSTREAM", material, -120, 5)
        producer = run(session, "PRODUCER", equipment, None, 0, 5)
        run_link(session, producer, upstream, "input")
        run_link(session, producer, anchor, "output")
        persist(
            session,
            RunMaterialInput(
                run_id=producer.id,
                material_lot_id=material.id,
                quantity=10,
                unit="kg",
                source_record_id=source(session, "run_material_inputs", "MATERIAL-INPUT"),
            ),
        )
        child = batch(session, "CHILD", None, 225, 225)
        downstream = run(session, "DOWNSTREAM", equipment, None, 220, 225)
        run_link(session, downstream, anchor, "input")
        run_link(session, downstream, child, "output")
        grandchild = batch(session, "GRANDCHILD", None, 235, 235)
        next_run = run(session, "NEXT-RUN", equipment, None, 225, 235)
        run_link(session, next_run, child, "input")
        run_link(session, next_run, grandchild, "output")
        future = batch(session, "FUTURE-CHILD", None, 260, 260)
        incomplete = run(session, "INCOMPLETE", equipment, None, 238, 260)
        run_link(session, incomplete, anchor, "input")
        run_link(session, incomplete, future, "output")
        upstream_id, producer_id = upstream.id, producer.id
        child_id, grandchild_id, future_id = child.id, grandchild.id, future.id
    backward = client.get("/api/lineage/ANCHOR").json()
    nodes = graph_nodes(backward)
    edges = {
        (edge["source"], edge["target"], edge["relationship"]) for edge in graph_edges(backward)
    }
    assert set(backward["upstream_batch_ids"]) == {ids["anchor"], upstream_id}
    assert (
        node_id("production_batch", upstream_id),
        node_id("process_event", producer_id),
        "CONSUMED_BY",
    ) in edges
    assert (
        node_id("process_event", producer_id),
        node_id("production_batch", ids["anchor"]),
        "PRODUCED",
    ) in edges
    assert node_id("production_batch", child_id) not in nodes
    related = client.get("/api/batches/ANCHOR/related").json()
    result = {row["batch_id"]: row for row in related["items"]}
    assert child_id in result and grandchild_id in result and future_id not in result
    match = next(
        match for match in result[grandchild_id]["matches"] if match["kind"] == "downstream_batch"
    )
    assert match["path"][0] == node_id("production_batch", ids["anchor"])
    assert match["path"][-1] == node_id("production_batch", grandchild_id)
    assert len(match["path"]) == 5
    assert match["source_record_ids"]
    # The full graph keeps the known consumption but excludes the unfinished output.
    with database.session_factory() as session:
        graph = build_graph(session, at(240), session.get(ProductionBatch, ids["anchor"]))
        assert node_id("production_batch", future_id) not in graph


def test_cyclic_explicit_links_do_not_repeat_nodes_or_loop(factory):
    client, ids = factory
    with client.app.state.database.session_factory.begin() as session:
        anchor = session.get(ProductionBatch, ids["anchor"])
        equipment = session.get(Machine, ids["machines"][1])
        event = run(session, "LEGACY-CYCLE", equipment, None, 5, 10)
        run_link(session, event, anchor, "input")
        run_link(session, event, anchor, "output")
        event_id = event.id
    result = client.get("/api/lineage/ANCHOR").json()
    assert_valid_elements(result)
    assert result["upstream_batch_ids"] == [ids["anchor"]]
    assert result["ordered_process_events"].count(node_id("process_event", event_id)) == 1


@pytest.mark.parametrize(
    ("parameter", "value", "unit", "stage", "targets", "flag"),
    [
        ("temperature_c", 863, "C", 2, {"setpoint_c": (850, "C")}, True),
        ("temperature_c", 862, "C", 2, {"setpoint_c": (850, "C")}, False),
        ("temperature_c", 900, "C", 2, {}, False),
        ("temperature_c", 900, "C", 3, {"setpoint_c": (850, "C")}, False),
        ("cooling_rate_c_per_min", 11, "C/min", 3, {}, True),
        ("tool_wear_mm", 0.20, "mm", 4, {}, True),
        ("tool_wear_mm", 0.50, "cm", 4, {}, False),
        ("torque_nm", 26, "N*m", 5, {"target_torque_nm": (24, "N*m")}, True),
    ],
)
def test_threshold_flags_only_use_compatible_observations(
    parameter, value, unit, stage, targets, flag
):
    assert (evaluate_reading(parameter, value, unit, stage, targets) is not None) == flag


def test_phase1_generated_observations_produce_real_lineage(tmp_path):
    dataset = generate_dataset(GeneratorConfig(batch_count=80))
    destination = tmp_path / "phase1"
    export_dataset(dataset, destination)
    settings = Settings(
        database_url="sqlite:///:memory:", demo_data_dir=destination / "observations"
    )
    with TestClient(create_app(settings)) as client:
        assert client.post("/api/demo/load").status_code == 200
        failed = client.get("/api/batches?outcome=fail&page_size=1").json()["items"][0]
        response = client.get(f"/api/lineage/{failed['batch_code']}")
        assert response.status_code == 200
        graph = response.json()
        assert_valid_elements(graph)
        assert len(graph["ordered_process_events"]) == 6
        assert any(node["data"]["type"] == "material_lot" for node in graph["elements"]["nodes"])
        assert all(row["record_type"] != "batch_truth" for row in graph["evidence"])
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/data/status").json()["counts"]["production_batches"] == 80
