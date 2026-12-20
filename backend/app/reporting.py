"""Local reporting and decision-support tools using observed records and saved audits."""

import csv
import io
import json
import textwrap
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from app.ml.routes import get_evaluation
from app.rca.routes import InvestigationId, read_graph, read_investigation
from app.rca.workspace import impact
from app.routes import SessionDep

router = APIRouter(prefix="/api", tags=["reporting"])
DEMO = Path(__file__).parent / "report_data" / "default_demo.json"


@router.get("/demo/scenarios")
def demo_scenarios():
    return {"scenarios": json.loads(DEMO.read_text(encoding="utf-8"))["scenarios"]}


@router.get("/evaluation/report")
def evaluation_report(request: Request):
    active = get_evaluation(request)
    measured = json.loads(DEMO.read_text(encoding="utf-8"))
    rca = measured["rca"]
    compatible = (
        rca["model_version"] == active.model_version
        and rca["dataset_version"] == active.dataset_version
    )
    return {
        "ml": active,
        "rca": rca if compatible else None,
        "default_demo_metadata": measured["dataset"] if compatible else None,
        "rca_status": "Measured default holdout" if compatible else "No matching RCA evaluation",
    }


@router.get("/investigations/{id}/simulation")
def simulation(
    id: InvestigationId,
    session: SessionDep,
    coverage: Annotated[float, Query(ge=0, le=1)] = 1.0,
    cost_per_unit: Annotated[float, Query(ge=0, le=100000)] = 5.0,
):
    report = impact(id, session, page_size=1, cost_per_unit=cost_per_unit)
    return {
        "investigation_id": id,
        "coverage": coverage,
        "cost_per_unit_usd": cost_per_unit,
        "eligible_units": report.exposure_units,
        "planned_units": {
            unit: round(count * coverage, 3) for unit, count in report.exposure_units.items()
        },
        "remaining_units": {
            unit: round(count * (1 - coverage), 3) for unit, count in report.exposure_units.items()
        },
        "full_budget_usd": report.simulated_exposure_usd,
        "scenario_budget_usd": round(report.simulated_exposure_usd * coverage, 2),
        "assumptions": [
            "Hypothetical proportional inspection coverage across eligible units.",
            "Fractional units are planning equivalents. Defect outcomes and rankings stay fixed.",
            "No causal effect, avoided loss or defect reduction is estimated.",
        ],
    }


@router.get("/investigations/{id}/copilot")
def copilot(
    id: InvestigationId,
    session: SessionDep,
    topic: Literal["summary", "evidence", "verification"] = "summary",
):
    audit = read_investigation(session, id)
    candidates = audit.candidates
    if topic == "verification":
        answer = [f"{row.name}: {row.verification_procedure}" for row in candidates]
    elif topic == "evidence":
        answer = [
            f"{row.name}: {item.summary}"
            for row in candidates
            for item in [*row.supporting_evidence, *row.conflicting_evidence]
        ]
    else:
        answer = [
            f"{row.rank}. {row.name}: relative support {row.score:.3f}. {row.explanation}"
            for row in candidates
        ]
    return {
        "investigation_id": id,
        "topic": topic,
        "mode": "local structured evidence assistant",
        "answer": answer or ["No supported candidate is available. Review original observations."],
        "source_record_ids": sorted(
            {source for row in candidates for source in row.source_record_ids}
        ),
        "limitations": audit.limitations,
    }


def pdf_document(lines: list[str]) -> bytes:
    """Write a paginated, text-only PDF using the standard Helvetica base font."""
    wrapped = [part for line in lines for part in textwrap.wrap(line, width=98) or [""]]
    pages = [wrapped[start : start + 46] for start in range(0, len(wrapped), 46)] or [[]]
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    page_ids = []
    for number, page in enumerate(pages, 1):
        page_id = len(objects) + 1
        page_ids.append(page_id)
        content = ["BT /F1 10 Tf 13 TL 42 760 Td"]
        for line in [
            f"FactoryTrace AI | Synthetic decision-support prototype | Page {number}",
            "",
            *page,
        ]:
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            content.append(f"({safe}) Tj T*")
        stream = ("\n".join(content) + "\nET").encode("cp1252", errors="replace")
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {page_id + 1} 0 R >>"
            ).encode()
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    objects[1] = (
        f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{i} 0 R' for i in page_ids)}] >>"
    ).encode()
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(output)


@router.get("/investigations/{id}/report.pdf")
def report_pdf(id: InvestigationId, session: SessionDep):
    audit = read_investigation(session, id)
    graph = read_graph(session, id).graph
    result = impact(id, session, page_size=20)
    lines = [
        f"INVESTIGATION {id} | {audit.batch_code}",
        f"Cutoff: {audit.cutoff_at}",
        f"Model: {audit.model_context.model_version}",
        f"Fingerprint: {audit.fingerprint}",
        "",
        "PRODUCTION HISTORY",
    ]
    by_id = {node.data.id: node.data for node in graph.elements.nodes}
    for key in graph.ordered_process_events:
        node = by_id[key]
        lines.append(
            f"{node.label} | {node.occurred_at} to {node.ended_at} | "
            f"source {node.source_record_ids}"
        )
    lines.extend(["", "RANKED PLAUSIBLE CAUSES", f"Decision: {audit.decision}"])
    for candidate in audit.candidates:
        lines.extend(
            [
                f"{candidate.rank}. {candidate.name} | relative support {candidate.score:.4f}",
                candidate.explanation,
                f"Verification: {candidate.verification_procedure}",
            ]
        )
        for label, items in (
            ("Supporting", candidate.supporting_evidence),
            ("Conflicting", candidate.conflicting_evidence),
        ):
            for item in items:
                lines.append(f"{label}: {item.summary} | source IDs {item.source_record_ids}")
    lines.extend(
        [
            "",
            "CROSS-BATCH IMPACT",
            f"Potentially related batches: {result.total}",
            str(result.priority_counts),
            f"Hypothetical inspection budget USD {result.simulated_exposure_usd:,.2f}",
            "First 20 priority-sorted batches (complete list in CSV):",
        ]
    )
    lines.extend(
        f"{row.batch_code}: {row.priority}; observed {row.inspection_outcome or 'unavailable'}"
        for row in result.items
    )
    lines.extend(
        [
            "",
            "ASSUMPTIONS AND LIMITATIONS",
            *audit.limitations,
            *result.assumptions,
            "",
            "SOURCE RECORD REFERENCES",
        ]
    )
    lines.extend(
        f"#{row.id} {row.source_system} {row.record_type} {row.external_id}"
        for row in audit.evidence
    )
    return Response(
        pdf_document(lines),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="investigation-{id}.pdf"'},
    )


def csv_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@router.get("/investigations/{id}/impact.csv")
def impact_csv(id: InvestigationId, session: SessionDep):
    result = impact(id, session, page_size=1_000_000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "batch_id",
            "batch_code",
            "priority",
            "observed_outcome",
            "quantity",
            "unit",
            "simulated_exposure_usd",
            "reasons",
            "source_record_ids",
        ]
    )
    for row in result.items:
        writer.writerow(
            map(
                csv_cell,
                [
                    row.batch_id,
                    row.batch_code,
                    row.priority,
                    row.inspection_outcome,
                    row.quantity,
                    row.unit,
                    row.simulated_exposure_usd,
                    " | ".join(row.reasons),
                    " ".join(map(str, row.source_record_ids)),
                ],
            )
        )
    return Response(
        buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="impact-{id}.csv"'},
    )
