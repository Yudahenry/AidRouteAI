import uuid

from fastapi import APIRouter, Depends

from ..pipeline import flow
from ..session import require_session

router = APIRouter(prefix="/v1")


@router.post("/clusters/{cluster_id}/accept-merge")
def accept_merge(cluster_id: uuid.UUID, sid: uuid.UUID = Depends(require_session)) -> dict:
    return flow.accept_merge(sid, cluster_id)
