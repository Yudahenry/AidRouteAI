"""Human decision on a draft plan. The ONLY place stock ever moves.

Approve is idempotent per (session, Idempotency-Key): a replay returns the stored response and
never cuts stock twice. Plan and post rows are locked FOR UPDATE inside one transaction.
"""
import time
import uuid

import psycopg
from fastapi import APIRouter, Depends, Header
from psycopg.types.json import Jsonb

from .. import db
from ..errors import AppError, not_found
from ..pipeline.traces import write_trace
from ..session import require_session

router = APIRouter(prefix="/v1")


def _replay(conn, sid, key: str) -> dict | None:
    row = conn.execute("SELECT response_snapshot FROM dispatch_plans WHERE session_id = %s AND idempotency_key = %s",
                       (sid, key)).fetchone()
    return {**row["response_snapshot"], "replayed": True} if row else None


def _approve(sid: uuid.UUID, plan_id: uuid.UUID, key: str) -> dict:
    t0 = time.perf_counter()
    with db.tx() as conn:
        if (snap := _replay(conn, sid, key)) is not None:
            return snap
        plan = conn.execute("SELECT * FROM dispatch_plans WHERE session_id = %s AND id = %s FOR UPDATE",
                            (sid, plan_id)).fetchone()
        if plan is None:
            raise not_found("Plan")
        if plan["status"] != "DRAFT":
            if plan["idempotency_key"] == key:  # same key raced us and committed first
                return {**plan["response_snapshot"], "replayed": True}
            raise AppError(409, "PLAN_ALREADY_DECIDED", f"This plan is already {plan['status'].lower()}.")
        post = conn.execute("SELECT * FROM relief_posts WHERE session_id = %s AND id = %s FOR UPDATE",
                            (sid, plan["post_id"])).fetchone()
        if post["quantity"] < plan["quantity"]:
            raise AppError(409, "INSUFFICIENT_STOCK",
                           f"Not enough stock at {post['name']} (need {plan['quantity']}, have {post['quantity']}).")
        new_qty = post["quantity"] - plan["quantity"]
        conn.execute("UPDATE relief_posts SET quantity = %s, version = version + 1 WHERE id = %s", (new_qty, post["id"]))
        snapshot = {
            "plan": {"id": str(plan["id"]), "cluster_id": str(plan["cluster_id"]), "item": plan["item"],
                     "quantity": plan["quantity"], "status": "APPROVED", "post_id": str(post["id"])},
            "post": {"id": str(post["id"]), "name": post["name"], "item": post["item"], "quantity": new_qty},
            "message": f"Approved — {plan['quantity']} {plan['item'].replace('_', ' ')} from {post['name']}. "
                       f"Stock now {new_qty}.",
            "replayed": False,
        }
        conn.execute(
            "UPDATE dispatch_plans SET status = 'APPROVED', idempotency_key = %s, approved_at = now(),"
            " response_snapshot = %s WHERE id = %s",
            (key, Jsonb(snapshot), plan["id"]),
        )
        write_trace(conn, sid, "approve", cluster_id=plan["cluster_id"], latency_ms=(time.perf_counter() - t0) * 1000,
                    input={"plan_id": str(plan_id)}, output={"stock_before": post["quantity"], "stock_after": new_qty})
        return snapshot


@router.post("/dispatch/{plan_id}/approve")
def approve(plan_id: uuid.UUID, sid: uuid.UUID = Depends(require_session),
            idempotency_key: str | None = Header(default=None)) -> dict:
    key = (idempotency_key or "").strip()
    if not key or len(key) > 200:
        raise AppError(400, "IDEMPOTENCY_KEY_REQUIRED", "Send an Idempotency-Key header (1-200 chars).")
    try:
        return _approve(sid, plan_id, key)
    except psycopg.errors.UniqueViolation:
        # same key already used on another plan of this session, or a concurrent commit won
        with db.tx() as conn:
            snap = _replay(conn, sid, key)
        if snap is None:
            raise
        if snap["plan"]["id"] != str(plan_id):
            raise AppError(409, "IDEMPOTENCY_KEY_REUSED", "This Idempotency-Key was already used for another plan.")
        return snap


@router.post("/dispatch/{plan_id}/reject")
def reject(plan_id: uuid.UUID, sid: uuid.UUID = Depends(require_session)) -> dict:
    with db.tx() as conn:
        plan = conn.execute("SELECT id, status, cluster_id FROM dispatch_plans WHERE session_id = %s AND id = %s"
                            " FOR UPDATE", (sid, plan_id)).fetchone()
        if plan is None:
            raise not_found("Plan")
        if plan["status"] != "DRAFT":
            raise AppError(409, "PLAN_ALREADY_DECIDED", f"This plan is already {plan['status'].lower()}.")
        conn.execute("UPDATE dispatch_plans SET status = 'REJECTED' WHERE id = %s", (plan_id,))
        write_trace(conn, sid, "approve", cluster_id=plan["cluster_id"], input={"plan_id": str(plan_id)},
                    output={"decision": "REJECTED"}, latency_ms=0)
        return {"plan": {"id": str(plan_id), "status": "REJECTED"}}
