import uuid

from fastapi import APIRouter, Depends

from .. import db
from ..seed import delete_session, ensure_posts_seeded
from ..session import outage, require_session

router = APIRouter(prefix="/v1")


@router.post("/reset")
def reset(sid: uuid.UUID = Depends(require_session)) -> dict:
    with db.tx() as conn:
        delete_session(conn, sid)
        ensure_posts_seeded(conn, sid)
    outage.clear(sid)
    return {"reset": True}


@router.post("/outage/toggle")
def toggle_outage(sid: uuid.UUID = Depends(require_session)) -> dict:
    return {"outage": outage.toggle(sid)}
