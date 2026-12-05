import uuid

from fastapi import APIRouter, Depends

from .. import db
from ..pipeline.gate import location_info
from ..seed import ensure_posts_seeded
from ..session import outage, require_session

router = APIRouter(prefix="/v1")

CLUSTERS_SQL = """
SELECT c.*,
       COALESCE((SELECT jsonb_agg(to_jsonb(r) - 'session_id' ORDER BY r.created_at)
                 FROM raw_reports r WHERE r.cluster_id = c.id), '[]') AS reports
FROM incident_clusters c
WHERE c.session_id = %(sid)s AND c.merged_into_id IS NULL
ORDER BY CASE c.priority WHEN 'P0_CRITICAL' THEN 0 WHEN 'P1_HIGH' THEN 1 ELSE 2 END, c.created_at DESC
"""


def load_state(conn, sid: uuid.UUID) -> dict:
    p = {"sid": sid}
    clusters = conn.execute(CLUSTERS_SQL, p).fetchall()
    plans = conn.execute(
        "SELECT p.*, rp.name AS post_name FROM dispatch_plans p JOIN relief_posts rp ON rp.id = p.post_id"
        " WHERE p.session_id = %(sid)s ORDER BY p.created_at DESC",
        p,
    ).fetchall()
    posts = conn.execute(
        "SELECT id, name, location_key, item, quantity, version FROM relief_posts"
        " WHERE session_id = %(sid)s ORDER BY name, item",
        p,
    ).fetchall()
    traces = conn.execute(
        "SELECT id, report_id, cluster_id, stage, model, tool_name, input, output, latency_ms, error, created_at"
        " FROM agent_traces WHERE session_id = %(sid)s ORDER BY created_at DESC LIMIT 100",
        p,
    ).fetchall()
    for row in [*clusters, *plans]:
        row.pop("session_id", None)
    for row in [*clusters, *posts]:
        row["location"] = location_info(row["location_key"])  # same gazetteer the gate used
    return {
        "clusters": clusters,
        "plans": plans,
        "posts": posts,
        "traces": traces,
        "outage": outage.is_on(sid),
    }


@router.get("/state")
def get_state(sid: uuid.UUID = Depends(require_session)) -> dict:
    with db.tx() as conn:
        ensure_posts_seeded(conn, sid)
        return load_state(conn, sid)
