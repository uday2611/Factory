"""Transparent candidate generation and relative evidence-support scoring."""

import hashlib
from dataclasses import dataclass

from app.lineage.tracing import Upstream
from app.ml.features import STAGE_NAMES, StageFeatures
from app.models import QualityInspection
from app.rca.catalog import Catalog, HistoricalBatch
from app.rca.schemas import (
    AssociationAudit,
    CandidateResult,
    CandidateUncertainty,
    CohortMember,
    EvidenceItem,
    InvestigationAnalysis,
    ModelContext,
    ScoreContribution,
)
from app.rca.signals import MECHANISMS, Mechanism, Signal

METHOD_VERSION = "rca-evidence-1.0.0"
WEIGHTS = {
    "anomaly_strength": 0.55,
    "temporal_compatibility": 0.10,
    "stage_relevance": 0.10,
    "cross_batch_association": 0.10,
    "historical_consistency": 0.10,
    "evidence_coverage": 0.05,
    "conflicting_evidence": -0.25,
}
ACTION_THRESHOLD = 0.35
SCORING_CONFIG = {
    "method_version": METHOD_VERSION,
    "weights": WEIGHTS,
    "action_threshold": ACTION_THRESHOLD,
    "requires_persistent_signal_or_service_gap": True,
    "direct_signal": "maximum normalized range excess, squashed x/(1+x). "
    "Correlated channels are grouped by maximum.",
    "anomaly_strength": "0.75 sustained + 0.15 peak + 0.10 clipped positive IF margin / 0.15; "
    "without time-eligible IF, 0.85 sustained + 0.15 peak",
    "association": "difference in Laplace-smoothed defect rates times n/(n+5) times m/(m+5)",
    "cohorts": "80 recent shared, 120 recent nonshared reference, 240 recent independent "
    "nonshared historical records, partitioned by stable batch-code hash parity",
    "conflict": "isolated peak with normal typical value, or normal direct wear "
    "with raised vibration. "
    "peer outcomes count only in association terms",
    "score": "clip(sum(weight * component), 0, 1); relative evidence support",
}


@dataclass(frozen=True)
class CandidateInput:
    batch_id: int
    stage: StageFeatures
    mechanism: Mechanism
    signal: Signal
    indirect: bool = False


def cohort_member(
    catalog: Catalog, row: HistoricalBatch, stage_id: int, indirect: bool
) -> CohortMember:
    stage = row.snapshot.stages[stage_id]
    if indirect:
        service = catalog.service_context(stage.run_id)
        exposed = (
            service.overdue
            if service.typical_runs is not None and service.completed_runs is not None
            else None
        )
        source_ids = service.source_ids
    else:
        signal = catalog.signals[(row.snapshot.batch_id, stage_id)]
        exposed = signal.persistent if signal.coverage > 0 else None
        source_ids = ()
    sources = set(stage.source_record_ids) | set(source_ids) | {row.inspection.source_record_id}
    return CohortMember(
        batch_id=row.snapshot.batch_id,
        inspection_id=row.inspection.id,
        inspected_at=row.inspection.inspected_at,
        defective=row.defective,
        persistent_deviation=exposed,
        source_record_ids=sorted(sources),
    )


def association(
    name: str, comparator: str, members: list[CohortMember], comparisons: list[CohortMember]
) -> AssociationAudit:
    n, m = len(members), len(comparisons)
    failures = sum(row.defective for row in members)
    other_failures = sum(row.defective for row in comparisons)
    first_rate = (failures + 1) / (n + 2) if n else None
    second_rate = (other_failures + 1) / (m + 2) if m else None
    reliability = n / (n + 5) * m / (m + 5)
    value = (first_rate - second_rate) * reliability if n and m else 0.0
    return AssociationAudit(
        cohort=name,
        comparison_cohort=comparator,
        members=members,
        comparison_members=comparisons,
        exposed_failures=failures,
        comparison_failures=other_failures,
        exposed_rate=first_rate,
        comparison_rate=second_rate,
        reliability=reliability,
        value=value,
    )


def association_cohorts(
    catalog: Catalog,
    candidate: CandidateInput,
    cutoff,
    excluded_batches: set[int],
) -> tuple[AssociationAudit, AssociationAudit]:
    stage_id = candidate.stage.stage_id
    run = catalog.runs[candidate.stage.run_id]
    focus_lot = catalog.snapshots[candidate.batch_id].lot_code
    shared, reference, historical = [], [], []
    for row in catalog.history:
        snapshot = row.snapshot
        if snapshot.batch_id in excluded_batches or row.inspection.inspected_at >= cutoff:
            continue
        if stage_id not in snapshot.stages:
            continue
        other_run = catalog.runs[snapshot.stages[stage_id].run_id]
        same = (
            snapshot.lot_code == focus_lot and focus_lot is not None
            if stage_id == 1 and not candidate.indirect
            else other_run.machine_id == run.machine_id
        )
        if same:
            if len(shared) < 80:
                shared.append(cohort_member(catalog, row, stage_id, candidate.indirect))
        elif hashlib.sha256(snapshot.batch_code.encode()).digest()[0] % 2 == 0:
            if len(reference) < 120:
                reference.append(cohort_member(catalog, row, stage_id, candidate.indirect))
        elif len(historical) < 240:
            historical.append(cohort_member(catalog, row, stage_id, candidate.indirect))
        if len(shared) >= 80 and len(reference) >= 120 and len(historical) >= 240:
            break
    cross = association(
        "shared material lot"
        if stage_id == 1 and not candidate.indirect
        else "shared stage machine",
        "nonshared reference",
        shared,
        reference,
    )
    history = association(
        "historical persistent deviation",
        "historical within-range",
        [row for row in historical if row.persistent_deviation is True],
        [row for row in historical if row.persistent_deviation is False],
    )
    return cross, history


def assessment_evidence(audit: AssociationAudit, kind: str) -> EvidenceItem:
    counts = (
        f"{audit.cohort}: {audit.exposed_failures}/{len(audit.members)} defective; "
        f"{audit.comparison_cohort}: {audit.comparison_failures}/{len(audit.comparison_members)} "
        f"defective. Shrunk rate difference {audit.value:+.3f}."
    )
    sources = {
        source_id
        for row in [*audit.members, *audit.comparison_members]
        for source_id in row.source_record_ids
    }
    return EvidenceItem(
        kind=kind,
        summary=counts,
        source_record_ids=sorted(sources),
        related_batch_ids=[row.batch_id for row in audit.members]
        if kind == "cross_batch_association"
        else [],
    )


def generate_inputs(catalog: Catalog, trace: Upstream, cutoff) -> list[CandidateInput]:
    """Keep the strongest observed event per physical mechanism, with no label lookup."""
    candidates: dict[str, CandidateInput] = {}
    for key in sorted(trace.batches):
        batch_id = int(key.split(":")[-1])
        snapshot = catalog.snapshots.get(batch_id)
        if snapshot is None:
            continue
        for stage_id, stage in snapshot.stages.items():
            if stage.completed_at > cutoff or f"process_event:{stage.run_id}" not in trace.runs:
                continue
            signal = catalog.signals[(batch_id, stage_id)]
            mechanism = MECHANISMS[stage_id]
            service = catalog.service_context(stage.run_id)
            indirect = signal.peak == 0 and service.overdue
            if indirect:
                mechanism = Mechanism(
                    f"maintenance_gap_stage_{stage_id}",
                    f"Maintenance interval deviation at {STAGE_NAMES[stage_id]}",
                    stage_id,
                    (),
                    "Ask maintenance personnel to reconcile the machine's service log and "
                    "completed-run counter with the approved service schedule "
                    "and inspect equipment condition.",
                )
                signal = Signal(
                    service.strength,
                    service.strength,
                    1.0,
                    0.0,
                    ("Completed operations exceed the observed prior preventive interval.",),
                )
            if signal.peak == 0:
                continue
            candidate = CandidateInput(batch_id, stage, mechanism, signal, indirect)
            previous = candidates.get(mechanism.key)
            if previous is None or (signal.sustained, signal.peak) > (
                previous.signal.sustained,
                previous.signal.peak,
            ):
                candidates[mechanism.key] = candidate
    # A service-gap hypothesis for the same stage is correlated with a direct
    # physical hypothesis. Keep the physical mechanism and service context together.
    physical_stages = {row.stage.stage_id for row in candidates.values() if not row.indirect}
    return [
        row
        for row in candidates.values()
        if not row.indirect or row.stage.stage_id not in physical_stages
    ]


def rank_candidate(
    catalog: Catalog,
    candidate: CandidateInput,
    inspection: QualityInspection,
    excluded_batches: set[int],
    model_eligible: bool,
) -> CandidateResult:
    stage, signal = candidate.stage, candidate.signal
    run = catalog.runs[stage.run_id]
    cutoff = inspection.inspected_at
    machine = catalog.machines.get(run.machine_id)
    direct_sources = set(stage.source_record_ids) | {inspection.source_record_id}
    if machine is not None:
        direct_sources.add(machine.source_record_id)
    service = catalog.service_context(stage.run_id)
    use_maintenance = stage.stage_id != 1 or candidate.indirect
    source_ids = direct_sources | (set(service.source_ids) if use_maintenance else set())
    ml_score = (
        catalog.stage_scores.get((candidate.batch_id, stage.stage_id))
        if model_eligible and not candidate.indirect
        else None
    )
    if_strength = min(1.0, max(0.0, ml_score / 0.15)) if ml_score is not None else 0.0
    anomaly = (
        (0.75 * signal.sustained + 0.15 * signal.peak + 0.10 * if_strength)
        if ml_score is not None
        else (0.85 * signal.sustained + 0.15 * signal.peak)
    )
    cross, history = association_cohorts(catalog, candidate, cutoff, excluded_batches)

    supporting = [
        EvidenceItem(
            kind="observed_deviation",
            summary=". ".join(signal.details),
            source_record_ids=sorted(direct_sources),
            observed_at=stage.completed_at,
        ),
        EvidenceItem(
            kind="temporal",
            summary=f"Stage completed {stage.completed_at.isoformat()} UTC, "
            f"before the investigation inspection at {cutoff.isoformat()} UTC.",
            source_record_ids=sorted(direct_sources),
            observed_at=stage.completed_at,
        ),
    ]
    conflicting = []
    contextual = []
    if signal.conflict:
        conflicting.append(
            EvidenceItem(
                kind="transient_or_inconsistent_signal",
                summary="Median measurements remain within range despite a peak deviation, "
                "or normal direct "
                "wear conflicts with the vibration-based tooling interpretation.",
                source_record_ids=sorted(direct_sources),
                observed_at=stage.completed_at,
            )
        )
    if ml_score is not None:
        evidence = EvidenceItem(
            kind="isolation_forest",
            summary=f"Time-eligible stage anomaly margin {ml_score:+.4f}. "
            "The model margin is grouped with the measured parameter evidence.",
            source_record_ids=sorted(stage.source_record_ids),
            observed_at=stage.completed_at,
        )
        (supporting if ml_score > 0 else conflicting).append(evidence)
    if use_maintenance and service.last_service is not None:
        evidence = EvidenceItem(
            kind="maintenance_context",
            summary=f"Prior service {service.last_service.maintenance_code} completed "
            f"{service.last_service.completed_at.isoformat()} UTC; "
            f"{service.completed_runs} completed runs since service; "
            f"median recorded preventive interval {service.typical_runs}.",
            source_record_ids=list(service.source_ids),
            observed_at=service.last_service.completed_at,
        )
        (supporting if service.overdue else contextual).append(evidence)
    for audit, kind in ((cross, "cross_batch_association"), (history, "historical_consistency")):
        source_ids.update(
            source
            for member in [*audit.members, *audit.comparison_members]
            for source in member.source_record_ids
        )
        if audit.members and audit.comparison_members:
            item = assessment_evidence(audit, kind)
            source_ids.update(item.source_record_ids)
            (supporting if audit.value > 0 else conflicting).append(item)
            passed = [row for row in audit.members if not row.defective][:3]
            if passed:
                conflicting.append(
                    EvidenceItem(
                        kind=f"{kind}_passing_examples",
                        summary="Earlier cohort members passed inspection; their outcomes already "
                        "contribute to the signed rate difference.",
                        source_record_ids=sorted(
                            {source for row in passed for source in row.source_record_ids}
                        ),
                        related_batch_ids=[row.batch_id for row in passed]
                        if audit is cross
                        else [],
                    )
                )
    if candidate.indirect:
        source_ids.update(service.source_ids)
    inputs = {
        "anomaly_strength": (
            anomaly,
            "Grouped sustained and peak normalized deviations plus "
            "time-eligible stage IF margin; correlated signals use maxima.",
        ),
        "temporal_compatibility": (1.0, "The recorded process completed before the defect cutoff."),
        "stage_relevance": (
            0.5 if candidate.indirect else 1.0,
            "Documented stage mechanism for generic nonconformance; service gap is indirect.",
        ),
        "cross_batch_association": (
            cross.value,
            "Signed, shrunk defect-rate difference of shared peers.",
        ),
        "historical_consistency": (
            history.value,
            "Signed exposure association on disjoint historical peers.",
        ),
        "evidence_coverage": (
            signal.coverage,
            "Fraction of distinct expected primary channels observed.",
        ),
        "conflicting_evidence": (
            signal.conflict,
            "Direct transient/proxy conflict only; cohort and ML "
            "conflicts are already represented in their grouped contributions.",
        ),
    }
    contributions = [
        ScoreContribution(
            component=name,
            value=value,
            weight=WEIGHTS[name],
            weighted_contribution=value * WEIGHTS[name],
            explanation=description,
        )
        for name, (value, description) in inputs.items()
    ]
    score = max(0.0, min(1.0, sum(item.weighted_contribution for item in contributions)))
    actionable = score >= ACTION_THRESHOLD and signal.persistent
    reasons = ["Observational evidence requires independent process and quality verification."]
    if not signal.persistent:
        reasons.append(
            "The deviation is isolated rather than sustained in the typical measurement."
        )
    if cross.reliability < 0.5:
        reasons.append("Shared-resource cohort evidence is sparse.")
    if history.reliability < 0.5:
        reasons.append("Limited prior comparable exposed and within-range batches.")
    if ml_score is None:
        reasons.append("No time-eligible stage model margin contributed.")
    if signal.coverage < 1:
        reasons.append("Some expected measurements are unavailable.")
    if candidate.indirect:
        reasons.append("A service-interval gap is indirect equipment evidence.")
    related_ids = sorted({row.batch_id for row in cross.members})
    return CandidateResult(
        candidate_key=candidate.mechanism.key,
        name=candidate.mechanism.name,
        stage_id=stage.stage_id,
        stage_name=STAGE_NAMES[stage.stage_id],
        process_event_id=stage.run_id,
        origin_batch_id=candidate.batch_id,
        rank=0,
        score=score,
        actionable=actionable,
        explanation=f"Relative evidence support {score:.3f}. "
        + (
            "Sustained measured evidence meets the investigation review threshold."
            if actionable
            else "Evidence does not meet the sustained-signal review threshold."
        ),
        score_contributions=contributions,
        supporting_evidence=supporting,
        conflicting_evidence=conflicting,
        contextual_evidence=contextual,
        source_record_ids=sorted(source_ids),
        related_batch_ids=related_ids,
        observed_features=stage.values,
        signal_audit={
            "sustained_strength": signal.sustained,
            "peak_strength": signal.peak,
            "isolation_margin": ml_score,
            "isolation_strength": if_strength,
            "persistent": signal.persistent,
            "coverage": signal.coverage,
            "direct_conflict": signal.conflict,
            "completed_runs_since_service": service.completed_runs if use_maintenance else None,
            "typical_service_interval": service.typical_runs if use_maintenance else None,
        },
        uncertainty=CandidateUncertainty(
            level="moderate"
            if actionable
            and not candidate.indirect
            and signal.coverage == 1
            and history.reliability >= 0.5
            and model_eligible
            else "high",
            reasons=reasons,
            evidence_coverage=signal.coverage,
        ),
        verification_procedure=candidate.mechanism.verification,
        association_audits=[cross, history],
    )


def analyze(
    catalog: Catalog,
    batch_id: int,
    batch_code: str,
    inspection: QualityInspection,
    defect_id: int | None,
    trace: Upstream,
) -> InvestigationAnalysis:
    cutoff = inspection.inspected_at
    eligible = cutoff >= catalog.training_boundary
    snapshot = catalog.snapshots.get(batch_id)
    stage_scores = {}
    risk = None
    if snapshot is not None and eligible:
        stage_scores = {
            stage_id: catalog.stage_scores[(batch_id, stage_id)]
            for stage_id, stage in snapshot.stages.items()
            if stage.completed_at <= cutoff and (batch_id, stage_id) in catalog.stage_scores
        }
        if snapshot.ready and snapshot.prediction_at <= cutoff:
            risk = catalog.risks.get(batch_id)
    excluded = {int(batch.split(":")[-1]) for batch in trace.batches}
    ranked = [
        rank_candidate(catalog, candidate, inspection, excluded, eligible)
        for candidate in generate_inputs(catalog, trace, cutoff)
    ]
    ranked.sort(key=lambda row: (-row.score, row.candidate_key))
    ranked = [row.model_copy(update={"rank": index}) for index, row in enumerate(ranked, 1)]
    limitations = [
        "Scores express relative support for hypotheses from observed manufacturing associations. "
        "They are not calibrated causal probabilities.",
        "Associations are observational and require human verification. "
        "The defect outcome is generic.",
        "The first completed pre-inspection stage chain supplies measured features; unsupported "
        "explicit transformation events can create partial analysis.",
    ]
    if not eligible:
        limitations.append(
            "The active model was trained using a later historical boundary. "
            "Its anomaly and risk outputs are excluded from this investigation."
        )
    if not ranked:
        limitations.append(
            "No measured operating-range breach or documented service gap supports a candidate."
        )
    return InvestigationAnalysis(
        batch_id=batch_id,
        batch_code=batch_code,
        inspection_id=inspection.id,
        cutoff_at=cutoff,
        defect_id=defect_id,
        method_version=METHOD_VERSION,
        score_kind="relative evidence support",
        decision="candidates_ranked"
        if any(row.actionable for row in ranked)
        else "insufficient_evidence",
        model_context=ModelContext(
            artifact_id=catalog.artifact.metadata["artifact_id"],
            artifact_sha256=catalog.artifact.metadata["files"]["models.joblib"],
            model_version=catalog.artifact.models.model_version,
            dataset_version=catalog.artifact.models.dataset_version,
            training_boundary=catalog.training_boundary,
            eligible_at_cutoff=eligible,
            defect_risk=risk,
            stage_anomaly_scores=stage_scores,
        ),
        candidates=ranked,
        scoring_configuration=SCORING_CONFIG,
        limitations=limitations,
    )
