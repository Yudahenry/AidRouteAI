import uuid
from sqlalchemy.orm import Session

from backend.app.database import (
    AgentTrace,
    DispatchPlan,
    IncidentCluster,
    RawReport,
    ReliefPost,
)
from backend.app.dedup import deduplicate_and_assign_cluster
from backend.app.fallback import (
    run_deterministic_fallback,
    select_best_relief_post,
    set_outage_mode,
)
from backend.app.gate import evaluate_safety_gate

DEFAULT_POSTS = [
    {
        "name": "North Command Post",
        "region": "North District",
        "food_packs": 300,
        "water_liters": 1200,
        "medical_kits": 60,
        "rescue_units": 8,
    },
    {
        "name": "East Harbor Depot",
        "region": "East Harbor",
        "food_packs": 250,
        "water_liters": 900,
        "medical_kits": 45,
        "rescue_units": 6,
    },
    {
        "name": "Central Logistics Hub",
        "region": "Central Hub",
        "food_packs": 500,
        "water_liters": 2000,
        "medical_kits": 100,
        "rescue_units": 10,
    },
]

SAMPLE_REPORTS = [
    (
        "SMS-Hotline",
        "Flash flood in North District near the bridge, 12 elderly residents trapped on second floor needing immediate rescue.",
    ),
    (
        "Radio-Volunteer",
        "East Harbor shelter needs clean drinking water for 15 people after main pipe burst.",
    ),
    (
        "WhatsApp-Community",
        "East Harbor shelter needs clean drinking water for 40 people after main pipe burst.",
    ),
    (
        "Field-Scout",
        "Central Hub warehouse checked: no one trapped, everyone is safe, requesting 20 food packs for volunteers.",
    ),
]


def seed_session_data(db: Session, session_id: str) -> None:
    """Seed default relief posts and initial sample reports for a single isolated session."""
    posts = []
    for post_data in DEFAULT_POSTS:
        post = ReliefPost(session_id=session_id, **post_data)
        db.add(post)
        posts.append(post)
    db.flush()

    for source, text in SAMPLE_REPORTS:
        gate_result = evaluate_safety_gate(text)
        report = RawReport(
            session_id=session_id,
            source=source,
            text=text,
            normalized_region=gate_result.normalized_region,
            normalized_need=gate_result.normalized_need,
            extracted_min_people=gate_result.min_people,
            extracted_max_people=gate_result.max_people,
            urgency_level=gate_result.urgency_level,
            merge_status="PENDING",
        )
        db.add(report)
        db.flush()

        default_title = f"[{gate_result.urgency_level}] {gate_result.normalized_need.title()} - {gate_result.normalized_region}"
        cluster, was_auto_merged = deduplicate_and_assign_cluster(
            db=db,
            session_id=session_id,
            report=report,
            gate_result=gate_result,
            default_title=default_title,
        )

        if not was_auto_merged:
            fallback_out = run_deterministic_fallback(cluster, gate_result, posts)
            cluster.title = fallback_out.title
            cluster.clarification_question = fallback_out.clarification_question
            if cluster.independent_source_count >= 2:
                cluster.verification_status = "CORROBORATED"
            elif gate_result.is_incomplete:
                cluster.verification_status = "NEEDS_FIELD_CHECK"
            else:
                cluster.verification_status = "SINGLE_SOURCE_READY"

            best_post, allocated = select_best_relief_post(
                posts, cluster.region, fallback_out.recommended_items
            )
            if best_post is not None:
                plan = DispatchPlan(
                    session_id=session_id,
                    cluster_id=cluster.id,
                    post_id=best_post.id,
                    allocated_items_json=allocated,
                    decision_status="PENDING_APPROVAL",
                    trace_id=f"seed-{uuid.uuid4().hex[:8]}",
                    used_fallback=False,
                )
                db.add(plan)

    db.commit()


def ensure_session_seeded(db: Session, session_id: str) -> None:
    """Auto-seed the session on first visit if it has no relief posts yet."""
    exists = (
        db.query(ReliefPost.id)
        .filter(ReliefPost.session_id == session_id)
        .first()
    )
    if exists is None:
        seed_session_data(db, session_id)


def reset_session(db: Session, session_id: str) -> None:
    """Reset all data and stock for the caller's session_id only, then re-seed."""
    db.query(AgentTrace).filter(AgentTrace.session_id == session_id).delete()
    db.query(DispatchPlan).filter(DispatchPlan.session_id == session_id).delete()
    db.query(RawReport).filter(RawReport.session_id == session_id).delete()
    db.query(IncidentCluster).filter(IncidentCluster.session_id == session_id).delete()
    db.query(ReliefPost).filter(ReliefPost.session_id == session_id).delete()
    db.commit()

    set_outage_mode(session_id, False)
    seed_session_data(db, session_id)
