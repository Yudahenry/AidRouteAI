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


@router.post("/demo/seed")
def demo_seed(sid: uuid.UUID = Depends(require_session)) -> dict:
    """Run the demo scenario through the normal pipeline (same code path as POST /v1/reports)."""
    import json

    from ..config import get_settings
    from ..pipeline import flow

    scenario = json.loads((get_settings().data_dir / "demo_scenario.json").read_text(encoding="utf-8"))
    results = [flow.submit_report(sid, r["text"], r["source"]) for r in scenario["reports"]]
    return {"submitted": len(results)}
