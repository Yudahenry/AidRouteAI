from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


UrgencyLevel = Literal["P0_CRITICAL", "P1_HIGH", "P2_STANDARD"]
VerificationStatus = Literal[
    "CORROBORATED",
    "SINGLE_SOURCE_READY",
    "NEEDS_FIELD_CHECK",
    "UNVERIFIED_DRAFT",
]
DecisionStatus = Literal["PENDING_APPROVAL", "APPROVED", "REJECTED"]


class ReportCreate(BaseModel):
    source: str = Field(..., min_length=1, max_length=100, description="Reporting channel or witness source")
    text: str = Field(..., min_length=3, max_length=4000, description="Raw disaster field report in English")


class GateResult(BaseModel):
    urgency_level: UrgencyLevel
    normalized_region: str
    normalized_need: str
    min_people: int = Field(..., ge=0)
    max_people: int = Field(..., ge=0)
    completeness_score: float = Field(..., ge=0.0, le=1.0)
    has_location: bool
    has_need: bool
    has_headcount: bool
    negation_detected: bool
    matched_negations: List[str] = Field(default_factory=list)
    matched_p0_keywords: List[str] = Field(default_factory=list)
    is_incomplete: bool


class AgentVerificationOutput(BaseModel):
    """Strict Pydantic schema for LLM JSON output and validation."""

    title: str = Field(..., min_length=3, max_length=140)
    verification_status: VerificationStatus
    clarification_question: Optional[str] = None
    recommended_items: Dict[str, int] = Field(
        default_factory=lambda: {
            "food_packs": 0,
            "water_liters": 0,
            "medical_kits": 0,
            "rescue_units": 0,
        }
    )
    reasoning: str = Field(..., min_length=3, max_length=600)


class RawReportOut(BaseModel):
    id: int
    session_id: str
    source: str
    text: str
    normalized_region: str
    normalized_need: str
    extracted_min_people: int
    extracted_max_people: int
    urgency_level: str
    cluster_id: Optional[int]
    merge_status: str
    merge_reason: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class IncidentClusterOut(BaseModel):
    id: int
    session_id: str
    title: str
    region: str
    need_type: str
    urgency_level: str
    min_people: int
    max_people: int
    independent_source_count: int
    verification_status: str
    clarification_question: Optional[str]
    suggested_merge_cluster_id: Optional[int]
    suggested_merge_reason: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class ReliefPostOut(BaseModel):
    id: int
    session_id: str
    name: str
    region: str
    food_packs: int
    water_liters: int
    medical_kits: int
    rescue_units: int

    model_config = {"from_attributes": True}


class DispatchPlanOut(BaseModel):
    id: int
    session_id: str
    cluster_id: int
    post_id: int
    allocated_items_json: Dict[str, Any]
    decision_status: str
    idempotency_key: Optional[str]
    trace_id: str
    used_fallback: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class AgentTraceOut(BaseModel):
    id: int
    session_id: str
    trace_id: str
    report_id: Optional[int]
    stage: str
    input_summary: str
    output_summary: str
    duration_ms: float
    fallback_used: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class StateResponse(BaseModel):
    session_id: str
    outage_mode: bool
    clusters: List[IncidentClusterOut]
    reports: List[RawReportOut]
    relief_posts: List[ReliefPostOut]
    dispatch_plans: List[DispatchPlanOut]
    traces: List[AgentTraceOut]


class ReportIngestResponse(BaseModel):
    report: RawReportOut
    cluster: IncidentClusterOut
    dispatch_plan: Optional[DispatchPlanOut]
    gate_result: GateResult
    traces: List[AgentTraceOut]


class OutageToggleResponse(BaseModel):
    session_id: str
    outage_mode: bool
    message: str


class ResetResponse(BaseModel):
    session_id: str
    message: str
