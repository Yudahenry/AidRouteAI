import uuid

from fastapi import APIRouter, Depends

from .. import db
from ..pipeline import store
from ..session import require_session

router = APIRouter(prefix="/v1")


@router.post("/clusters/{cluster_id}/accept-merge")
def accept_merge(cluster_id: uuid.UUID, sid: uuid.UUID = Depends(require_session)) -> dict:
    with db.tx() as conn:
        store.lock_session(conn, sid)
        return store.accept_merge(conn, sid, cluster_id)
