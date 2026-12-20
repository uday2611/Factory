"""Offline root-cause benchmark on the active model's held-out batches."""

import json
from collections import Counter
from pathlib import Path

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.lineage.graph import build_graph, node_id
from app.lineage.tracing import upstream_trace
from app.ml.artifacts import LoadedArtifact, sha256_file
from app.ml.training import dataset_version, label_examples
from app.models import ProductionBatch
from app.rca.catalog import Catalog
from app.rca.ranking import METHOD_VERSION, analyze


def summarize(rows: list[dict]) -> dict:
    if not rows:
        return {
            "batches": 0,
            "top1_accuracy": None,
            "top3_recall": None,
            "mean_reciprocal_rank": None,
            "top3_all_factors": 0,
        }
    top1, recall, reciprocal, all_factors = [], [], [], []
    for row in rows:
        truth = set(row["planted_factors"])
        ranks = [item["candidate_key"] for item in row["ranking"]]
        top1.append(bool(ranks and ranks[0] in truth))
        recall.append(len(set(ranks[:3]) & truth) / len(truth))
        first = next((index for index, key in enumerate(ranks, 1) if key in truth), None)
        reciprocal.append(1 / first if first else 0.0)
        all_factors.append(truth <= set(ranks[:3]))
    return {
        "batches": len(rows),
        "top1_accuracy": sum(top1) / len(rows),
        "top3_recall": sum(recall) / len(rows),
        "mean_reciprocal_rank": sum(reciprocal) / len(rows),
        "top3_all_factors": sum(all_factors),
        "top3_all_factors_rate": sum(all_factors) / len(rows),
        "actionable_coverage": sum(
            any(item["actionable"] for item in row["ranking"]) for row in rows
        )
        / len(rows),
    }


def temporal_view(graph: nx.MultiDiGraph, cutoff) -> nx.MultiDiGraph:
    def visible_node(key):
        data = graph.nodes[key]
        observed = data["occurred_at"]
        return (observed is None or observed <= cutoff) and (
            data["type"] != "maintenance_event" or data["ended_at"] <= cutoff
        )

    def visible_edge(source, target, key):
        observed = graph.edges[source, target, key]["occurred_at"]
        return observed is None or observed <= cutoff

    return nx.subgraph_view(graph, filter_node=visible_node, filter_edge=visible_edge)


def evaluate(
    session: Session, artifact: LoadedArtifact, split_path: Path, truth_path: Path
) -> dict:
    if sha256_file(split_path) != artifact.metadata["files"]["split.json"]:
        raise ValueError("The model split manifest failed integrity validation")
    split = json.loads(split_path.read_text(encoding="utf-8"))
    catalog = Catalog(session, artifact)
    if (
        dataset_version(label_examples(session, list(catalog.snapshots.values())))
        != artifact.models.dataset_version
    ):
        raise ValueError(
            "Current observations no longer match the active model dataset; retrain first"
        )
    batch_by_code = {batch.batch_code: batch for batch in session.scalars(select(ProductionBatch))}
    heldout = [batch_by_code[row["batch_code"]] for row in split["test"]]
    latest = max(heldout, key=lambda batch: catalog.inspections[batch.id].inspected_at)
    full_graph = build_graph(session, catalog.inspections[latest.id].inspected_at, latest)

    # Run the same candidate analysis for every held-out case, including passing
    # inspections. No ground-truth file is opened until rankings are complete.
    predictions = []
    for batch in heldout:
        inspection = catalog.inspections[batch.id]
        graph = temporal_view(full_graph, inspection.inspected_at)
        trace = upstream_trace(graph, node_id("production_batch", batch.id))
        result = analyze(catalog, batch.id, batch.batch_code, inspection, None, trace)
        predictions.append(
            {
                "batch_id": batch.id,
                "batch_code": batch.batch_code,
                "observed_defect": inspection.outcome == "fail" or bool(inspection.defective_units),
                "cutoff_at": inspection.inspected_at.isoformat() + "Z",
                "ranking": [
                    {
                        "candidate_key": candidate.candidate_key,
                        "rank": candidate.rank,
                        "score": candidate.score,
                        "actionable": candidate.actionable,
                    }
                    for candidate in result.candidates
                ],
            }
        )

    truth_rows = json.loads(truth_path.read_text(encoding="utf-8"))
    truth = {row["batch_code"]: row for row in truth_rows}
    if len(truth) != len(truth_rows):
        raise ValueError("Evaluation truth contains duplicate batch identifiers")
    matched = []
    for row in predictions:
        actual = truth.get(row["batch_code"])
        if actual is not None:
            matched.append(
                {
                    **row,
                    "scenario": actual["scenario"],
                    "planted_factors": actual["planted_factors"],
                }
            )
    positives = [row for row in matched if row["observed_defect"] and row["planted_factors"]]
    controls = [
        row
        for row in matched
        if row["scenario"] == "negative_control" and not row["observed_defect"]
    ]
    multi = [row for row in positives if len(row["planted_factors"]) > 1]
    flagged = [row for row in controls if any(item["actionable"] for item in row["ranking"])]
    return {
        "method_version": METHOD_VERSION,
        "model_version": artifact.models.model_version,
        "dataset_version": artifact.models.dataset_version,
        "heldout_batches": len(predictions),
        "matched_truth_batches": len(matched),
        "observed_defects": sum(row["observed_defect"] for row in matched),
        "defects_without_planted_factors": sum(
            row["observed_defect"] and not row["planted_factors"] for row in matched
        ),
        "root_cause_metrics": summarize(positives),
        "by_scenario": {
            scenario: summarize([row for row in positives if row["scenario"] == scenario])
            for scenario in sorted(Counter(row["scenario"] for row in positives))
        },
        "multi_factor": {
            **summarize(multi),
            "at_least_two_planted_in_top3": sum(
                len(
                    set(row["planted_factors"])
                    & {item["candidate_key"] for item in row["ranking"][:3]}
                )
                >= 2
                for row in multi
            ),
        },
        "negative_controls": {
            "batches": len(controls),
            "any_hypothesis": sum(bool(row["ranking"]) for row in controls),
            "actionable_false_attributions": len(flagged),
            "actionable_false_attribution_rate": len(flagged) / len(controls) if controls else None,
        },
        "predictions": matched,
    }
