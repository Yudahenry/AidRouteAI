"""Orchestrates one mutation: DB work (tx1) -> F3 verify with no DB lock held -> apply (tx2).

The LLM can take seconds; holding a row/advisory lock or a pool connection that long would
stall the session, so the LLM call sits between two short transactions.
"""
import uuid
from concurrent.futures import ThreadPoolExecutor

from .. import db
from ..session import outage
from ..seed import ensure_posts_seeded
from . import store
from .planner import plan_cluster
from .verify import run_verify


def verify_cluster(sid: uuid.UUID, cid, texts: list[str], report_id=None) -> None:
    res = run_verify(texts, outage.is_on(sid))
    with db.tx() as conn:
        store.lock_session(conn, sid)
        store.apply_verify(conn, sid, cid, res, report_id)


def submit_report(sid: uuid.UUID, text: str, source: str) -> dict:
    with db.tx() as conn:
        store.lock_session(conn, sid)
        ensure_posts_seeded(conn, sid)  # a session may submit before it ever reads /v1/state
        rid, cid = store.ingest_report(conn, sid, text, source)
        texts = store.cluster_texts(conn, sid, cid)
    verify_cluster(sid, cid, texts, rid)
    plan = plan_cluster(sid, cid)
    with db.tx() as conn:
        return {"report": store.fetch_report(conn, sid, rid), "cluster": store.fetch_cluster(conn, sid, cid),
                "plan": plan}


def submit_batch(sid: uuid.UUID, reports: list[dict], workers: int = 6) -> int:
    """Ingest reports in order (dedup depends on what came before), then verify and plan each
    touched cluster once, several clusters at a time: the LLM wait overlaps instead of adding up."""
    touched: dict = {}  # cluster id -> last report id, in first-seen order
    for r in reports:
        with db.tx() as conn:
            store.lock_session(conn, sid)
            ensure_posts_seeded(conn, sid)
            rid, cid = store.ingest_report(conn, sid, r["text"], r["source"])
        touched[cid] = rid

    def finish(cid, rid) -> None:
        with db.tx() as conn:
            texts = store.cluster_texts(conn, sid, cid)
        verify_cluster(sid, cid, texts, rid)
        plan_cluster(sid, cid)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for f in [pool.submit(finish, cid, rid) for cid, rid in touched.items()]:
            f.result()  # re-raise the first failure
    return len(reports)


def unmerge(sid: uuid.UUID, rid) -> dict:
    with db.tx() as conn:
        store.lock_session(conn, sid)
        old_cid, new_cid = store.unmerge_report(conn, sid, rid)
        texts = store.cluster_texts(conn, sid, new_cid)
    verify_cluster(sid, new_cid, texts, rid)
    plan_cluster(sid, old_cid)
    plan_cluster(sid, new_cid)
    with db.tx() as conn:
        return {"old_cluster": store.fetch_cluster(conn, sid, old_cid),
                "new_cluster": store.fetch_cluster(conn, sid, new_cid)}


def accept_merge(sid: uuid.UUID, cid) -> dict:
    with db.tx() as conn:
        store.lock_session(conn, sid)
        target = store.accept_merge(conn, sid, cid)
        texts = store.cluster_texts(conn, sid, target)
    verify_cluster(sid, target, texts)
    plan_cluster(sid, target)
    with db.tx() as conn:
        return {"cluster": store.fetch_cluster(conn, sid, target)}
