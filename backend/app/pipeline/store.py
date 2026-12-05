"""DB side of the pipeline: ingest a report through F1 -> F2 (-> F3 status), recompute clusters.

Every function here runs inside the caller's transaction, after lock_session().
"""
import time
import uuid

from psycopg.types.json import Jsonb

from ..config import get_settings
from ..errors import AppError, not_found
from . import dedup, gate
from .traces import write_trace
from .verify import VerifyResult, evidence_status, fallback_questions, fallback_summary

CLUSTER_SQL = """
SELECT c.id, c.priority, c.location_key, c.need_categories, c.min_people, c.max_people,
       c.verification_status, c.clarification_questions, c.summary, c.summary_source, c.suggested_merge_cluster_id,
       c.suggested_merge_reason, c.merged_into_id, c.created_at,
       COALESCE((SELECT jsonb_agg(to_jsonb(r) - 'session_id' ORDER BY r.created_at)
                 FROM raw_reports r WHERE r.cluster_id = c.id), '[]') AS reports
FROM incident_clusters c
"""


def lock_session(conn, sid: uuid.UUID) -> None:
    """Serialize mutations of one session (cheap at demo load, removes dedup races)."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(sid),))


def _ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000


def fetch_cluster(conn, sid: uuid.UUID, cid) -> dict:
    row = conn.execute(CLUSTER_SQL + " WHERE c.session_id = %s AND c.id = %s", (sid, cid)).fetchone()
    if not row:
        raise not_found("Cluster")
    return row


def fetch_report(conn, sid: uuid.UUID, rid) -> dict:
    row = conn.execute("SELECT * FROM raw_reports WHERE session_id = %s AND id = %s", (sid, rid)).fetchone()
    if not row:
        raise not_found("Report")
    row.pop("session_id")
    return row


def _insert_cluster(conn, sid, g: dict, suggestion: dedup.Decision | None = None) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO incident_clusters (session_id, priority, location_key, need_categories, min_people,"
        " max_people, suggested_merge_cluster_id, suggested_merge_reason)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (sid, g["priority"], g["location_key"], g["need_categories"], g["people_min"], g["people_max"],
         suggestion.cluster_id if suggestion else None, suggestion.reason if suggestion else None),
    ).fetchone()["id"]


def recompute_cluster(conn, sid, cid) -> None:
    """Re-derive priority, needs, range and status from the cluster's reports. Never calls the LLM."""
    reports = conn.execute(
        "SELECT priority, source, text, normalized FROM raw_reports WHERE session_id = %s AND cluster_id = %s"
        " ORDER BY created_at",
        (sid, cid),
    ).fetchall()
    agg = dedup.aggregate([
        {"priority": r["priority"], "source": r["source"], "people_min": r["normalized"].get("people_min"),
         "people_max": r["normalized"].get("people_max"), "need_categories": r["normalized"].get("need_categories", [])}
        for r in reports
    ])
    c = conn.execute("SELECT location_key, summary_source, clarification_questions FROM incident_clusters"
                     " WHERE id = %s", (cid,)).fetchone()
    loc, llm_ok = c["location_key"], c["summary_source"] == "llm"
    status = evidence_status(agg.distinct_sources, loc is not None, bool(agg.need_categories), llm_ok)
    if llm_ok and c["clarification_questions"]:
        questions = c["clarification_questions"]
    elif status == "NEEDS_FIELD_CHECK":
        questions = fallback_questions(loc is not None, bool(agg.need_categories))
    else:
        questions = []
    conn.execute(
        "UPDATE incident_clusters SET priority=%s, need_categories=%s, min_people=%s, max_people=%s,"
        " verification_status=%s, clarification_questions=%s, summary=COALESCE(summary, %s)"
        " WHERE session_id = %s AND id = %s",
        (agg.priority, agg.need_categories, agg.min_people, agg.max_people, status, Jsonb(questions),
         fallback_summary(reports[0]["text"]), sid, cid),
    )


def apply_verify(conn, sid: uuid.UUID, cid, res: VerifyResult, report_id=None) -> None:
    """Store the F3 result (LLM summary or deterministic fallback), then recompute status by code."""
    if res.llm_ok:
        conn.execute(
            "UPDATE incident_clusters SET summary = %s, summary_source = 'llm', clarification_questions = %s"
            " WHERE session_id = %s AND id = %s",
            (res.summary, Jsonb(res.questions), sid, cid),
        )
    else:
        conn.execute("UPDATE incident_clusters SET summary_source = 'fallback' WHERE session_id = %s AND id = %s",
                     (sid, cid))
    recompute_cluster(conn, sid, cid)
    status = conn.execute("SELECT verification_status FROM incident_clusters WHERE id = %s", (cid,)).fetchone()
    write_trace(conn, sid, "verify", report_id=report_id, cluster_id=cid, model=res.model,
                latency_ms=res.latency_ms, error=res.error,
                input={"llm_used": res.error != "outage"},
                output={"summary": res.summary, "questions": res.questions, "llm_ok": res.llm_ok,
                        "status_by_code": status["verification_status"], **res.detail})


def ingest_report(conn, sid: uuid.UUID, text: str, source: str) -> tuple[uuid.UUID, uuid.UUID]:
    """F1 + F2. Returns (report_id, cluster_id); F3 runs after this transaction commits."""
    t0 = time.perf_counter()
    g = gate.classify(text)
    norm = g.normalized()
    rid = conn.execute(
        "INSERT INTO raw_reports (session_id, text, source, priority, negation_hits, normalized, is_incomplete)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (sid, text, source, g.priority, Jsonb(g.negation_hits), Jsonb(norm), g.is_incomplete),
    ).fetchone()["id"]
    write_trace(conn, sid, "gate", report_id=rid, latency_ms=_ms(t0),
                input={"chars": len(text), "source": source},
                output={"priority": g.priority, "negation_hits": g.negation_hits, "critical_hits": g.critical_hits,
                        "high_hits": g.high_hits, **norm, "is_incomplete": g.is_incomplete})

    t1 = time.perf_counter()
    candidates = []
    if g.location_key and g.need_categories:
        rows = conn.execute(
            "SELECT c.id, c.priority, c.location_key, c.need_categories, array_agg(r.text) AS texts"
            " FROM incident_clusters c JOIN raw_reports r ON r.cluster_id = c.id"
            " WHERE c.session_id = %s AND c.location_key = %s AND c.need_categories && %s::text[]"
            "   AND c.merged_into_id IS NULL AND c.created_at > now() - interval '6 hours'"
            " GROUP BY c.id",
            (sid, g.location_key, g.need_categories),
        ).fetchall()
        candidates = [dedup.Candidate(r["id"], r["priority"], r["location_key"], r["need_categories"], r["texts"])
                      for r in rows]
    d = dedup.decide(g, text, candidates, get_settings().dedup_threshold)
    g_row = {"priority": g.priority, **norm}
    if d.action == "attach":
        cid, merge_reason = d.cluster_id, d.reason
    else:
        cid, merge_reason = _insert_cluster(conn, sid, g_row, d if d.action == "new_with_suggestion" else None), None
    conn.execute("UPDATE raw_reports SET cluster_id = %s, merge_reason = %s WHERE id = %s", (cid, merge_reason, rid))
    recompute_cluster(conn, sid, cid)
    write_trace(conn, sid, "dedup", report_id=rid, cluster_id=cid, latency_ms=_ms(t1),
                input={"location_key": g.location_key, "need_categories": g.need_categories,
                       "threshold": get_settings().dedup_threshold, "candidates": d.scores},
                output={"action": d.action, "cluster_id": str(cid), "reason": d.reason,
                        "similarity": round(d.similarity, 3)})
    return rid, cid


def unmerge_report(conn, sid: uuid.UUID, rid) -> tuple[uuid.UUID, uuid.UUID]:
    t0 = time.perf_counter()
    report = fetch_report(conn, sid, rid)
    old_cid = report["cluster_id"]
    count = conn.execute("SELECT count(*) AS n FROM raw_reports WHERE cluster_id = %s", (old_cid,)).fetchone()["n"]
    if count <= 1:
        raise AppError(409, "REPORT_ALREADY_ALONE", "This report is the only one in its cluster.")
    new_cid = _insert_cluster(conn, sid, {"priority": report["priority"], **report["normalized"]})
    conn.execute("UPDATE raw_reports SET cluster_id = %s, merge_reason = NULL WHERE id = %s", (new_cid, rid))
    recompute_cluster(conn, sid, old_cid)
    recompute_cluster(conn, sid, new_cid)
    write_trace(conn, sid, "dedup", report_id=rid, cluster_id=new_cid, latency_ms=_ms(t0),
                input={"action": "unmerge", "from_cluster": str(old_cid)}, output={"new_cluster": str(new_cid)})
    return old_cid, new_cid


def accept_merge(conn, sid: uuid.UUID, cid) -> uuid.UUID:
    t0 = time.perf_counter()
    src = fetch_cluster(conn, sid, cid)
    if src["merged_into_id"] is not None:
        raise AppError(409, "CLUSTER_ALREADY_MERGED", "This cluster was already merged.")
    target = src["suggested_merge_cluster_id"]
    if target is None:
        raise AppError(409, "NO_MERGE_SUGGESTION", "This cluster has no merge suggestion to accept.")
    for _ in range(10):  # follow targets that were themselves merged later
        nxt = fetch_cluster(conn, sid, target)["merged_into_id"]
        if nxt is None:
            break
        target = nxt
    if target == src["id"]:
        raise AppError(409, "NO_MERGE_SUGGESTION", "Suggested cluster resolves to itself.")
    conn.execute(
        "UPDATE raw_reports SET cluster_id = %s, merge_reason = %s WHERE session_id = %s AND cluster_id = %s",
        (target, f"human accepted merge: {src['suggested_merge_reason']}", sid, cid),
    )
    conn.execute("UPDATE incident_clusters SET merged_into_id = %s WHERE id = %s", (target, cid))
    conn.execute("DELETE FROM dispatch_plans WHERE session_id = %s AND cluster_id = %s AND status = 'DRAFT'",
                 (sid, cid))  # the absorbed cluster's draft is superseded by the target's re-plan
    # decided plans follow their reports: an approved dispatch already moved stock and must stay visible
    conn.execute("UPDATE dispatch_plans SET cluster_id = %s WHERE session_id = %s AND cluster_id = %s",
                 (target, sid, cid))
    conn.execute(  # help is already on its way to the merged incident: drop the target's competing draft
        "DELETE FROM dispatch_plans d WHERE d.session_id = %s AND d.cluster_id = %s AND d.status = 'DRAFT'"
        " AND EXISTS (SELECT 1 FROM dispatch_plans a WHERE a.cluster_id = d.cluster_id AND a.status = 'APPROVED')",
        (sid, target))
    conn.execute(  # the target must not keep suggesting a merge with the cluster it just absorbed
        "UPDATE incident_clusters SET suggested_merge_cluster_id = NULL, suggested_merge_reason = NULL"
        " WHERE id = %s AND suggested_merge_cluster_id = %s",
        (target, cid),
    )
    recompute_cluster(conn, sid, target)
    write_trace(conn, sid, "dedup", cluster_id=target, latency_ms=_ms(t0),
                input={"action": "accept_merge", "from_cluster": str(cid)},
                output={"merged_into": str(target), "reason": src["suggested_merge_reason"]})
    # re-planning the merged cluster is wired in M4 (planner)
    return target


def cluster_texts(conn, sid: uuid.UUID, cid) -> list[str]:
    return [r["text"] for r in conn.execute(
        "SELECT text FROM raw_reports WHERE session_id = %s AND cluster_id = %s ORDER BY created_at", (sid, cid))]
