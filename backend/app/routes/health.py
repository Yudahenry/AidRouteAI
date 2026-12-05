from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .. import db
from ..config import get_settings

router = APIRouter()


@router.get("/health")
def health() -> JSONResponse:
    try:
        with db.pool().connection(timeout=3) as conn:
            conn.execute("SELECT 1")
        db_status = "ok"
    except Exception:
        db_status = "down"
    body = {
        "status": "ok" if db_status == "ok" else "degraded",
        "db": db_status,
        "llm_mode": "live" if get_settings().llm_configured else "outage",
    }
    return JSONResponse(body, status_code=200 if db_status == "ok" else 503)
