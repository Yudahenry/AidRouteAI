import json
import re
import time
import uuid
from typing import List, Optional, Tuple

import httpx
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import AgentTrace, DispatchPlan, IncidentCluster, RawReport, ReliefPost
from backend.app.dedup import deduplicate_and_assign_cluster
from backend.app.fallback import (
    is_outage_mode,
    run_deterministic_fallback,
    select_best_relief_post,
)
from backend.app.gate import evaluate_safety_gate
from backend.app.schemas import AgentVerificationOutput, GateResult

SYSTEM_PROMPT = (
    "You are AidRoute AI, a human-approved disaster relief verification and dispatch planning agent. "
    "Never erase or downplay potential victims. Respond ONLY with a valid JSON object matching this schema:\n"
    "{\n"
    '  "title": "concise incident title",\n'
    '  "verification_status": "CORROBORATED | SINGLE_SOURCE_READY | NEEDS_FIELD_CHECK | UNVERIFIED_DRAFT",\n'
    '  "clarification_question": "question for field team or null",\n'
    '  "recommended_items": {"food_packs": int, "water_liters": int, "medical_kits": int, "rescue_units": int},\n'
    '  "reasoning": "brief evidence-based justification"\n'
    "}"
)


def _extract_json_block(raw: str) -> str:
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        return fence_match.group(1)
    brace_match = re.search(r"(\{.*\})", cleaned, re.DOTALL)
    if brace_match:
        return brace_match.group(1)
    return cleaned


def _call_groq_chat(model: str, messages: List[dict]) -> str:
    settings = get_settings()
    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not configured")

    headers = {
        "Authorization": f"Bearer {settings.groq_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 500,
    }
    with httpx.Client(timeout=settings.groq_timeout_seconds) as client:
        resp = client.post(
            f"{settings.groq_base_url}/chat/completions",
            headers=headers,
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]


def _invoke_model_with_repair(model: str, user_prompt: str) -> AgentVerificationOutput:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    raw_content = _call_groq_chat(model, messages)
    try:
        return AgentVerificationOutput.model_validate_json(_extract_json_block(raw_content))
    except (ValidationError, json.JSONDecodeError) as first_err:
        # 1 JSON-repair retry
        repair_messages = messages + [
            {"role": "assistant", "content": raw_content},
            {
                "role": "user",
                "content": (
                    f"Your previous response failed JSON/schema validation ({first_err}). "
                    "Return ONLY a valid JSON object matching the exact schema."
                ),
            },
        ]
        repaired_content = _call_groq_chat(model, repair_messages)
        return AgentVerificationOutput.model_validate_json(_extract_json_block(repaired_content))


def run_triage_pipeline(
    db: Session,
    session_id: str,
    source: str,
    text: str,
) -> Tuple[RawReport, IncidentCluster, Optional[DispatchPlan], GateResult, List[AgentTrace]]:
    """
    Execute the 4-stage AidRoute AI pipeline:
    1. Negation-Aware P0 Safety & Normalization Gate
    2. Victim-Safe Deduplication & Range Aggregation
    3. Evidence-Based Verification & Model Fallback + Circuit Breaker
    4. Human-Approved Draft Dispatch Plan Creation
    """
    settings = get_settings()
    trace_id = f"tr-{uuid.uuid4().hex[:12]}"
    traces: List[AgentTrace] = []

    # Stage 1: Safety Gate
    t0 = time.perf_counter()
    gate_result = evaluate_safety_gate(text)
    gate_ms = round((time.perf_counter() - t0) * 1000, 2)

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

    gate_trace = AgentTrace(
        session_id=session_id,
        trace_id=trace_id,
        report_id=report.id,
        stage="SAFETY_GATE",
        input_summary=f"source={source}; text_len={len(text)}",
        output_summary=(
            f"urgency={gate_result.urgency_level}, region={gate_result.normalized_region}, "
            f"need={gate_result.normalized_need}, people={gate_result.min_people}-{gate_result.max_people}, "
            f"negation={gate_result.negation_detected}"
        ),
        duration_ms=gate_ms,
        fallback_used=False,
    )
    db.add(gate_trace)
    traces.append(gate_trace)

    # Stage 2: Victim-Safe Deduplication
    t1 = time.perf_counter()
    default_title = f"[{gate_result.urgency_level}] {gate_result.normalized_need.title()} - {gate_result.normalized_region}"
    cluster, was_auto_merged = deduplicate_and_assign_cluster(
        db=db,
        session_id=session_id,
        report=report,
        gate_result=gate_result,
        default_title=default_title,
    )
    dedup_ms = round((time.perf_counter() - t1) * 1000, 2)

    dedup_trace = AgentTrace(
        session_id=session_id,
        trace_id=trace_id,
        report_id=report.id,
        stage="DEDUPLICATION",
        input_summary=f"region={gate_result.normalized_region}, need={gate_result.normalized_need}, urgency={gate_result.urgency_level}",
        output_summary=(
            f"cluster_id={cluster.id}, merge_status={report.merge_status}, "
            f"range={cluster.min_people}-{cluster.max_people}, suggested_merge={cluster.suggested_merge_cluster_id}"
        ),
        duration_ms=dedup_ms,
        fallback_used=False,
    )
    db.add(dedup_trace)
    traces.append(dedup_trace)

    # Stage 3: Evidence-Based Verification & Model Fallback
    posts = db.query(ReliefPost).filter(ReliefPost.session_id == session_id).all()
    t2 = time.perf_counter()
    used_fallback = False
    model_used = "deterministic_fallback"
    verification_output: Optional[AgentVerificationOutput] = None

    if not is_outage_mode(session_id) and settings.groq_api_key:
        user_prompt = (
            f"Field Report: {text}\n"
            f"Source: {source}\n"
            f"Gate Urgency: {gate_result.urgency_level}\n"
            f"Normalized Region: {gate_result.normalized_region}\n"
            f"Normalized Need: {gate_result.normalized_need}\n"
            f"Affected People Range: {cluster.min_people} to {cluster.max_people}\n"
            f"Independent Sources in Cluster: {cluster.independent_source_count}\n"
            f"Completeness Score: {gate_result.completeness_score}\n"
            f"Available Relief Posts: {[{'id': p.id, 'name': p.name, 'region': p.region, 'food': p.food_packs, 'water': p.water_liters, 'medical': p.medical_kits, 'rescue': p.rescue_units} for p in posts]}"
        )
        for candidate_model in (settings.groq_model, settings.groq_fallback_model):
            try:
                verification_output = _invoke_model_with_repair(candidate_model, user_prompt)
                model_used = candidate_model
                break
            except Exception:
                continue

    if verification_output is None:
        used_fallback = True
        verification_output = run_deterministic_fallback(cluster, gate_result, posts)

    # Enforce evidence-based verification status rules
    if used_fallback:
        cluster.verification_status = "UNVERIFIED_DRAFT"
    elif cluster.independent_source_count >= 2:
        cluster.verification_status = "CORROBORATED"
    elif gate_result.is_incomplete:
        cluster.verification_status = "NEEDS_FIELD_CHECK"
    else:
        cluster.verification_status = "SINGLE_SOURCE_READY"

    if not was_auto_merged:
        cluster.title = verification_output.title
    cluster.clarification_question = verification_output.clarification_question

    verify_ms = round((time.perf_counter() - t2) * 1000, 2)
    verify_trace = AgentTrace(
        session_id=session_id,
        trace_id=trace_id,
        report_id=report.id,
        stage="VERIFICATION_AGENT",
        input_summary=f"model={model_used}, outage={is_outage_mode(session_id)}",
        output_summary=f"status={cluster.verification_status}, fallback_used={used_fallback}",
        duration_ms=verify_ms,
        fallback_used=used_fallback,
    )
    db.add(verify_trace)
    traces.append(verify_trace)

    # Stage 4: Draft Dispatch Plan
    t3 = time.perf_counter()
    dispatch_plan: Optional[DispatchPlan] = None
    best_post, allocated_items = select_best_relief_post(
        posts=posts,
        target_region=cluster.region,
        requested_items=verification_output.recommended_items,
    )
    if best_post is not None:
        dispatch_plan = DispatchPlan(
            session_id=session_id,
            cluster_id=cluster.id,
            post_id=best_post.id,
            allocated_items_json=allocated_items,
            decision_status="PENDING_APPROVAL",
            trace_id=trace_id,
            used_fallback=used_fallback,
        )
        db.add(dispatch_plan)
        db.flush()

    plan_ms = round((time.perf_counter() - t3) * 1000, 2)
    plan_trace = AgentTrace(
        session_id=session_id,
        trace_id=trace_id,
        report_id=report.id,
        stage="DISPATCH_PLANNER",
        input_summary=f"cluster_id={cluster.id}, post_id={best_post.id if best_post else None}",
        output_summary=f"plan_id={dispatch_plan.id if dispatch_plan else None}, items={allocated_items}",
        duration_ms=plan_ms,
        fallback_used=used_fallback,
    )
    db.add(plan_trace)
    traces.append(plan_trace)

    db.commit()
    db.refresh(report)
    db.refresh(cluster)
    if dispatch_plan is not None:
        db.refresh(dispatch_plan)
    for t in traces:
        db.refresh(t)

    return report, cluster, dispatch_plan, gate_result, traces
