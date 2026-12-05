import uuid

from fastapi import APIRouter, Depends

from .. import db
from ..config import get_settings
from ..pipeline import store
from ..schemas import ReportIn
from ..session import RateLimiter, require_session

router = APIRouter(prefix="/v1")
limiter = RateLimiter(get_settings().rate_limit_per_min)


@router.post("/reports")
def submit_report(body: ReportIn, sid: uuid.UUID = Depends(require_session)) -> dict:
    limiter.check(sid)
    with db.tx() as conn:
        store.lock_session(conn, sid)
        return store.ingest_report(conn, sid, body.text, body.source)


@router.post("/reports/{report_id}/unmerge")
def unmerge(report_id: uuid.UUID, sid: uuid.UUID = Depends(require_session)) -> dict:
    with db.tx() as conn:
        store.lock_session(conn, sid)
        return store.unmerge_report(conn, sid, report_id)
