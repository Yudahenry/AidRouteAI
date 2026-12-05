import uuid

from fastapi import APIRouter, Depends

from ..config import get_settings
from ..pipeline import flow
from ..schemas import ReportIn
from ..session import RateLimiter, require_session

router = APIRouter(prefix="/v1")
limiter = RateLimiter(get_settings().rate_limit_per_min)


@router.post("/reports")
def submit_report(body: ReportIn, sid: uuid.UUID = Depends(require_session)) -> dict:
    limiter.check(sid)
    return flow.submit_report(sid, body.text, body.source)


@router.post("/reports/{report_id}/unmerge")
def unmerge(report_id: uuid.UUID, sid: uuid.UUID = Depends(require_session)) -> dict:
    return flow.unmerge(sid, report_id)
