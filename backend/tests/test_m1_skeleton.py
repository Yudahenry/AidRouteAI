import uuid

from conftest import new_session


def test_health_reports_db_and_llm_mode(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok", "llm_mode": "outage"}  # no GROQ key in tests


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
