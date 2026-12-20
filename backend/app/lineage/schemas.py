"""Cytoscape-compatible public graph and related-batch contracts."""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas import UtcDateTime

NodeType = Literal[
    "material_lot",
    "production_batch",
    "machine",
    "manufacturing_stage",
    "process_event",
    "sensor_anomaly",
    "maintenance_event",
    "quality_inspection",
]
Relationship = Literal[
    "SUPPLIED_TO",
    "PROCESSED_BY",
    "PASSED_THROUGH",
    "RECORDED_EVENT",
    "INSPECTED_BY",
    "SHARED_RESOURCE",
    "FOLLOWED_BY",
    "CONSUMED_BY",
    "PRODUCED",
]
MatchKind = Literal[
    "material_lot",
    "machine",
    "production_window",
    "process_event",
    "downstream_batch",
]
Direction = Literal["backward", "forward", "both"]
CutoffReason = Literal[
    "first_defect_inspection",
    "requested_as_of",
    "latest_inspection",
    "batch_completed",
    "last_activity",
    "undated_batch",
]
Property = str | int | float | bool | None | list[str] | list[int]


class GraphNodeData(BaseModel):
    id: str
    type: NodeType
    record_id: int
    label: str
    source_record_ids: list[int]
    occurred_at: UtcDateTime | None = None
    ended_at: UtcDateTime | None = None
    attributes: dict[str, Property] = Field(default_factory=dict)


class GraphEdgeData(BaseModel):
    id: str
    source: str
    target: str
    relationship: Relationship
    source_record_ids: list[int]
    occurred_at: UtcDateTime | None = None
    attributes: dict[str, Property] = Field(default_factory=dict)


class GraphNode(BaseModel):
    data: GraphNodeData


class GraphEdge(BaseModel):
    data: GraphEdgeData


class GraphElements(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class SourceEvidence(BaseModel):
    id: int
    source_system: str
    record_type: str
    external_id: str


class TraceContext(BaseModel):
    batch_id: int
    batch_code: str
    as_of: UtcDateTime | None
    cutoff_reason: CutoffReason
    defect_inspection_id: int | None


class ResourceMatch(BaseModel):
    kind: MatchKind
    resource_node_id: str
    focus_event_id: str | None = None
    related_event_id: str | None = None
    gap_minutes: float | None = None
    path: list[str] = Field(default_factory=list)
    context_node_ids: list[str]
    source_record_ids: list[int]


class RelatedBatch(BaseModel):
    batch_id: int
    batch_code: str
    released_at: UtcDateTime | None
    completed_at: UtcDateTime | None
    inspection_outcome: Literal["pass", "fail", "inconclusive"] | None = None
    matches: list[ResourceMatch]
    source_record_ids: list[int]


class RelatedBatchesResponse(TraceContext):
    items: list[RelatedBatch]
    total: int
    page: int
    page_size: int
    total_pages: int
    window_minutes: int
    evidence: list[SourceEvidence]


class GraphResponse(TraceContext):
    focus_node: str
    elements: GraphElements
    node_count: int
    edge_count: int
    truncated: bool
    warnings: list[str] = Field(default_factory=list)
    evidence: list[SourceEvidence]


class LineageResponse(GraphResponse):
    direction: Direction
    ordered_process_events: list[str]
    upstream_batch_ids: list[int]
    related_batches: list[RelatedBatch]
    related_total: int
    window_minutes: int


class ExplorationResponse(GraphResponse):
    depth: int
