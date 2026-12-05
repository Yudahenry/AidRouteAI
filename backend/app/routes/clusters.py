import uuid

from fastapi import APIRouter, Depends

from ..pipeline import flow, store
from ..session import require_session

router = APIRouter(prefix="/v1")


@router.post("/clusters/{cluster_id}/accept-merge")
def accept_merge(cluster_id: uuid.UUID, sid: uuid.UUID = Depends(require_session)) -> dict:
    return flow.accept_merge(sid, cluster_id)


@router.post("/clusters/{cluster_id}/dismiss-merge")
def dismiss_merge(cluster_id: uuid.UUID, sid: uuid.UUID = Depends(require_session)) -> dict:
    """Human says 'keep separate': both incidents stay; the suggestion is cleared and traced."""
    from .. import db
    from ..errors import AppError
    from ..pipeline.traces import write_trace

    with db.tx() as conn:
        store.lock_session(conn, sid)
        c = store.fetch_cluster(conn, sid, cluster_id)
        if c["suggested_merge_cluster_id"] is None:
            raise AppError(409, "NO_MERGE_SUGGESTION", "This cluster has no merge suggestion to dismiss.")
        conn.execute("UPDATE incident_clusters SET suggested_merge_cluster_id = NULL, suggested_merge_reason = NULL"
                     " WHERE id = %s", (cluster_id,))
        write_trace(conn, sid, "dedup", cluster_id=cluster_id, latency_ms=0,
                    input={"action": "keep_separate"},
                    output={"dismissed_target": str(c["suggested_merge_cluster_id"]),
                            "reason": c["suggested_merge_reason"]})
        return {"cluster": store.fetch_cluster(conn, sid, cluster_id)}
