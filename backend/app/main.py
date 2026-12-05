import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from threading import Lock
from typing import Deque, Dict, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from backend.app.agents import run_triage_pipeline
from backend.app.config import get_settings
from backend.app.database import (
    AgentTrace,
    DispatchPlan,
    IncidentCluster,
    RawReport,
    ReliefPost,
    check_db_health,
    get_db,
    init_db,
)
from backend.app.dedup import accept_cluster_merge, unmerge_report_to_new_cluster
from backend.app.fallback import is_outage_mode, toggle_outage_mode
from backend.app.schemas import (
    DispatchPlanOut,
    IncidentClusterOut,
    OutageToggleResponse,
    ReportCreate,
    ReportIngestResponse,
    ResetResponse,
    StateResponse,
)
from backend.app.seed_data import ensure_session_seeded, reset_session

_rate_lock = Lock()
_rate_buckets: Dict[str, Deque[float]] = defaultdict(deque)


def _check_rate_limit(key: str) -> None:
    settings = get_settings()
    now = time.monotonic()
    window = settings.rate_limit_window_seconds
    limit = settings.rate_limit_requests

    with _rate_lock:
        bucket = _rate_buckets[key]
        while bucket and (now - bucket[0]) > window:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please wait before submitting more reports.",
            )
        bucket.append(now)


def get_session_id(x_session_id: Optional[str] = Header(default=None, alias="X-Session-ID")) -> str:
    cleaned = (x_session_id or "default-session").strip()
    return cleaned or "default-session"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        init_db()
    except Exception:
        # Allow app startup even if DB is temporarily unavailable; /health will report status.
        pass
    yield


app = FastAPI(
    title="AidRoute AI Backend",
    description="Human-approved disaster relief triage and resource allocation system.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    try:
        check_db_health(db)
        return {"status": "ok", "database": "connected"}
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database connection failed: {exc}",
        )


@app.get("/v1/state", response_model=StateResponse)
def get_state(
    session_id: str = Depends(get_session_id),
    db: Session = Depends(get_db),
):
    ensure_session_seeded(db, session_id)

    clusters = (
        db.query(IncidentCluster)
        .filter(IncidentCluster.session_id == session_id)
        .order_by(IncidentCluster.id.desc())
        .all()
    )
    reports = (
        db.query(RawReport)
        .filter(RawReport.session_id == session_id)
        .order_by(RawReport.id.desc())
        .all()
    )
    posts = (
        db.query(ReliefPost)
        .filter(ReliefPost.session_id == session_id)
        .order_by(ReliefPost.id.asc())
        .all()
    )
    plans = (
        db.query(DispatchPlan)
        .filter(DispatchPlan.session_id == session_id)
        .order_by(DispatchPlan.id.desc())
        .all()
    )
    traces = (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session_id)
        .order_by(AgentTrace.id.desc())
        .limit(50)
        .all()
    )

    return StateResponse(
        session_id=session_id,
        outage_mode=is_outage_mode(session_id),
        clusters=clusters,
        reports=reports,
        relief_posts=posts,
        dispatch_plans=plans,
        traces=traces,
    )


@app.post("/v1/reports", response_model=ReportIngestResponse, status_code=status.HTTP_201_CREATED)
def ingest_report(
    payload: ReportCreate,
    request: Request,
    session_id: str = Depends(get_session_id),
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"{client_ip}:{session_id}")
    ensure_session_seeded(db, session_id)

    report, cluster, plan, gate_result, traces = run_triage_pipeline(
        db=db,
        session_id=session_id,
        source=payload.source,
        text=payload.text,
    )
    return ReportIngestResponse(
        report=report,
        cluster=cluster,
        dispatch_plan=plan,
        gate_result=gate_result,
        traces=traces,
    )


@app.post("/v1/reports/{report_id}/unmerge")
def unmerge_report(
    report_id: int,
    session_id: str = Depends(get_session_id),
    db: Session = Depends(get_db),
):
    try:
        report, new_cluster, old_cluster = unmerge_report_to_new_cluster(
            db=db,
            session_id=session_id,
            report_id=report_id,
        )
        db.commit()
        db.refresh(report)
        db.refresh(new_cluster)
        if old_cluster is not None:
            db.refresh(old_cluster)
        return {
            "report_id": report.id,
            "new_cluster_id": new_cluster.id,
            "old_cluster_id": old_cluster.id if old_cluster else None,
            "merge_status": report.merge_status,
        }
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.post("/v1/clusters/{cluster_id}/accept-merge", response_model=IncidentClusterOut)
def accept_merge(
    cluster_id: int,
    session_id: str = Depends(get_session_id),
    db: Session = Depends(get_db),
):
    try:
        merged_cluster = accept_cluster_merge(db=db, session_id=session_id, cluster_id=cluster_id)
        db.commit()
        db.refresh(merged_cluster)
        return merged_cluster
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.post("/v1/outage/toggle", response_model=OutageToggleResponse)
def toggle_outage(session_id: str = Depends(get_session_id)):
    enabled = toggle_outage_mode(session_id)
    state_label = "ENABLED" if enabled else "DISABLED"
    return OutageToggleResponse(
        session_id=session_id,
        outage_mode=enabled,
        message=f"Simulated LLM outage mode {state_label} for session '{session_id}'.",
    )


@app.post("/v1/dispatch/{plan_id}/approve", response_model=DispatchPlanOut)
def approve_dispatch_plan(
    plan_id: int,
    session_id: str = Depends(get_session_id),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    # 1. Check idempotency key first so duplicate clicks return without modifying stock
    if idempotency_key:
        existing = (
            db.query(DispatchPlan)
            .filter(
                DispatchPlan.session_id == session_id,
                DispatchPlan.idempotency_key == idempotency_key,
            )
            .first()
        )
        if existing is not None:
            return existing

    # 2. Lock the dispatch plan and relief post atomically via SELECT ... FOR UPDATE
    plan = (
        db.query(DispatchPlan)
        .filter(DispatchPlan.session_id == session_id, DispatchPlan.id == plan_id)
        .with_for_update()
        .first()
    )
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispatch plan not found")

    if plan.decision_status == "APPROVED":
        return plan

    post = (
        db.query(ReliefPost)
        .filter(ReliefPost.session_id == session_id, ReliefPost.id == plan.post_id)
        .with_for_update()
        .first()
    )
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relief post not found")

    items = plan.allocated_items_json or {}
    req_food = int(items.get("food_packs", 0))
    req_water = int(items.get("water_liters", 0))
    req_med = int(items.get("medical_kits", 0))
    req_rescue = int(items.get("rescue_units", 0))

    if (
        post.food_packs < req_food
        or post.water_liters < req_water
        or post.medical_kits < req_med
        or post.rescue_units < req_rescue
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Insufficient stock at relief post to approve this dispatch plan.",
        )

    post.food_packs -= req_food
    post.water_liters -= req_water
    post.medical_kits -= req_med
    post.rescue_units -= req_rescue

    plan.decision_status = "APPROVED"
    if idempotency_key:
        plan.idempotency_key = idempotency_key

    db.commit()
    db.refresh(plan)
    return plan


@app.post("/v1/reset", response_model=ResetResponse)
def reset_caller_session(
    session_id: str = Depends(get_session_id),
    db: Session = Depends(get_db),
):
    reset_session(db, session_id)
    return ResetResponse(
        session_id=session_id,
        message=f"Session '{session_id}' has been reset and re-seeded.",
    )
