import uuid

from conftest import new_session


def test_health_reports_db_and_llm_mode(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok", "llm_mode": "outage"}  # no OpenRouter key in tests


def test_missing_session_header_is_rejected_with_stable_code(client):
    r = client.get("/v1/state")
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "SESSION_REQUIRED"
    assert err["request_id"] == r.headers["X-Request-ID"]


def test_non_v4_session_id_is_rejected(client):
    for bad in ["not-a-uuid", str(uuid.uuid1()), ""]:
        r = client.get("/v1/state", headers={"X-Session-ID": bad})
        assert r.status_code == 400, bad
        assert r.json()["error"]["code"] == "SESSION_REQUIRED"


def test_state_lazily_seeds_posts_once(client, session_headers):
    first = client.get("/v1/state", headers=session_headers).json()
    second = client.get("/v1/state", headers=session_headers).json()
    assert len(first["posts"]) > 0
    assert len(second["posts"]) == len(first["posts"])
    assert first["clusters"] == [] and first["plans"] == [] and first["traces"] == []
    assert first["outage"] is False


def test_reset_only_affects_callers_session(client):
    a, b = new_session(), new_session()
    client.get("/v1/state", headers=a)
    client.get("/v1/state", headers=b)
    client.post("/v1/outage/toggle", headers=a)
    client.post("/v1/outage/toggle", headers=b)
    b_posts = {p["id"] for p in client.get("/v1/state", headers=b).json()["posts"]}

    assert client.post("/v1/reset", headers=a).json() == {"reset": True}

    a_state = client.get("/v1/state", headers=a).json()
    b_state = client.get("/v1/state", headers=b).json()
    assert a_state["outage"] is False and b_state["outage"] is True
    assert {p["id"] for p in b_state["posts"]} == b_posts  # B untouched
    assert len(a_state["posts"]) == len(b_posts)  # A re-seeded with fresh rows
    assert not ({p["id"] for p in a_state["posts"]} & b_posts)


def test_unknown_route_uses_error_envelope(client):
    r = client.get("/v1/nope", headers=new_session())
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_schema_rejects_negative_stock(client, session_headers):
    import psycopg
    import pytest
    from app import db

    client.get("/v1/state", headers=session_headers)
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.tx() as conn:
            conn.execute("UPDATE relief_posts SET quantity = -1 WHERE session_id = %s",
                         (uuid.UUID(session_headers["X-Session-ID"]),))


def test_demo_seed_builds_the_scenario(client, session_headers):
    assert client.post("/v1/demo/seed", headers=session_headers).json() == {"submitted": 7}
    s = client.get("/v1/state", headers=session_headers).json()
    clusters = s["clusters"]
    assert clusters[0]["priority"] == "P0_CRITICAL"
    assert any(c["suggested_merge_cluster_id"] for c in clusters)  # the two Riverside rooftop reports
    assert any(c["verification_status"] == "CORROBORATED" for c in clusters)  # the school shelter pair
    assert any(c["verification_status"] == "NEEDS_FIELD_CHECK" for c in clusters)  # "near the big bridge"
    assert all(c["priority"] != "P0_CRITICAL" for c in clusters if "school shelter" in c["reports"][0]["text"])
    assert len(s["plans"]) >= 4


def test_state_attaches_map_location_to_clusters_and_posts(client, session_headers):
    client.post("/v1/demo/seed", headers=session_headers)
    s = client.get("/v1/state", headers=session_headers).json()
    riverside = next(c for c in s["clusters"] if c["location_key"] == "riverside")
    assert riverside["location"] == {"key": "riverside", "name": "Riverside", "x": -120, "z": 60,
                                     "elevation": 2, "terrain": "river"}
    unplaced = [c for c in s["clusters"] if c["location_key"] is None]
    assert unplaced and all(c["location"] is None for c in unplaced)
    assert all(p["location"]["key"] == p["location_key"] for p in s["posts"])


def test_unhandled_error_is_500_with_cors_and_envelope(client):
    def boom():
        raise RuntimeError("boom")
    client.app.add_api_route("/v1/_boom", boom)
    r = client.get("/v1/_boom", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_demo_seed_in_parallel_matches_one_by_one_submission(client):
    import json as _json
    from app.config import get_settings
    reports = _json.loads((get_settings().data_dir / "demo_scenario.json").read_text(encoding="utf-8"))["reports"]

    def snapshot(h):
        s = client.get("/v1/state", headers=h).json()
        clusters = sorted((c["priority"], c["location_key"] or "", c["verification_status"], c["min_people"] or 0,
                           c["max_people"] or 0, len(c["reports"])) for c in s["clusters"])
        plans = sorted((p["item"], p["quantity"], p["status"]) for p in s["plans"])
        return clusters, plans

    seq = new_session()
    for r in reports:
        assert client.post("/v1/reports", headers=seq, json=r).status_code == 200
    par = new_session()
    assert client.post("/v1/demo/seed", headers=par).json() == {"submitted": len(reports)}
    assert snapshot(par) == snapshot(seq)
