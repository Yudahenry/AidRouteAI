from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base, DispatchPlan, IncidentCluster, ReliefPost, get_db
from backend.app.gate import evaluate_safety_gate
from backend.app.main import app


# Allow PostgreSQL JSONB column to compile cleanly on SQLite for unit tests
@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type, _compiler, **_kw):
    return "JSON"


def _create_test_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), TestingSessionLocal


def test_negation_cases_are_not_p0():
    negated_reports = [
        "North District shelter checked: no one trapped, everyone is safe, just need 20 water bottles.",
        "East Harbor update: nobody injured and no medical emergency, requesting 15 food packs.",
        "Central Hub false alarm: all residents are safe and no rescue needed.",
    ]
    for text in negated_reports:
        result = evaluate_safety_gate(text)
        assert result.negation_detected is True
        assert result.urgency_level != "P0_CRITICAL", f"False P0 on negated text: {text}"

    # Mixed clause: negation in first clause, active P0 in second clause -> MUST still be P0_CRITICAL
    mixed = evaluate_safety_gate(
        "No one trapped at the front gate, but 3 elderly residents are trapped on the second floor."
    )
    assert mixed.urgency_level == "P0_CRITICAL"
    assert mixed.negation_detected is True


def test_p0_similar_reports_suggest_merge_instead_of_auto_merging():
    client, _ = _create_test_client()
    headers = {"X-Session-ID": "test-p0-session"}

    # Ensure session starts clean with reset
    res_reset = client.post("/v1/reset", headers=headers)
    assert res_reset.status_code == 200

    r1 = client.post(
        "/v1/reports",
        headers=headers,
        json={
            "source": "Hotline-A",
            "text": "Collapsed apartment building in West Valley, 8 people trapped under debris needing rescue.",
        },
    )
    assert r1.status_code == 201
    c1 = r1.json()["cluster"]
    assert c1["urgency_level"] == "P0_CRITICAL"

    r2 = client.post(
        "/v1/reports",
        headers=headers,
        json={
            "source": "Radio-B",
            "text": "Collapsed apartment building in West Valley, 5 people trapped under debris needing rescue.",
        },
    )
    assert r2.status_code == 201
    data2 = r2.json()
    c2 = data2["cluster"]

    # Must create a separate cluster and attach a merge suggestion
    assert c2["id"] != c1["id"]
    assert data2["report"]["merge_status"] == "SEPARATE_P0"
    assert c2["suggested_merge_cluster_id"] == c1["id"]
    assert c2["suggested_merge_reason"] is not None

    # Coordinator explicitly accepts merge
    accept_res = client.post(f"/v1/clusters/{c2['id']}/accept-merge", headers=headers)
    assert accept_res.status_code == 200
    merged = accept_res.json()
    assert merged["id"] == c1["id"]
    assert merged["min_people"] == 5
    assert merged["max_people"] == 8
    assert merged["independent_source_count"] == 2
    assert merged["verification_status"] == "CORROBORATED"


def test_conflicting_headcounts_store_range_and_unmerge_recalculates():
    client, _ = _create_test_client()
    headers = {"X-Session-ID": "test-range-session"}
    client.post("/v1/reset", headers=headers)

    r1 = client.post(
        "/v1/reports",
        headers=headers,
        json={
            "source": "Volunteer-1",
            "text": "West Valley school shelter needs clean drinking water for 15 people after pipe damage.",
        },
    )
    assert r1.status_code == 201
    c1_id = r1.json()["cluster"]["id"]

    r2 = client.post(
        "/v1/reports",
        headers=headers,
        json={
            "source": "Volunteer-2",
            "text": "West Valley school shelter needs clean drinking water for 40 people after pipe damage.",
        },
    )
    assert r2.status_code == 201
    data2 = r2.json()
    assert data2["report"]["merge_status"] == "AUTO_MERGED"
    assert data2["cluster"]["id"] == c1_id
    assert data2["cluster"]["min_people"] == 15
    assert data2["cluster"]["max_people"] == 40

    # Unmerge second report and verify range recalculation
    report2_id = data2["report"]["id"]
    unmerge_res = client.post(f"/v1/reports/{report2_id}/unmerge", headers=headers)
    assert unmerge_res.status_code == 200
    assert unmerge_res.json()["merge_status"] == "UNMERGED"

    state = client.get("/v1/state", headers=headers).json()
    clusters_by_id = {c["id"]: c for c in state["clusters"]}
    assert clusters_by_id[c1_id]["min_people"] == 15
    assert clusters_by_id[c1_id]["max_people"] == 15


def test_idempotent_dispatch_approval_deducts_stock_once():
    client, SessionLocal = _create_test_client()
    headers = {"X-Session-ID": "test-idemp-session"}
    client.post("/v1/reset", headers=headers)

    # Toggle outage mode to verify deterministic UNVERIFIED_DRAFT plan is still created
    outage_res = client.post("/v1/outage/toggle", headers=headers)
    assert outage_res.status_code == 200
    assert outage_res.json()["outage_mode"] is True

    ingested = client.post(
        "/v1/reports",
        headers=headers,
        json={
            "source": "Medic-1",
            "text": "North District clinic needs oxygen for 10 elderly patients trapped by flood.",
        },
    )
    assert ingested.status_code == 201
    body = ingested.json()
    assert body["cluster"]["verification_status"] == "UNVERIFIED_DRAFT"
    plan = body["dispatch_plan"]
    assert plan is not None
    assert plan["used_fallback"] is True

    plan_id = plan["id"]
    post_id = plan["post_id"]
    allocated = plan["allocated_items_json"]

    with SessionLocal() as db:
        post_before = db.query(ReliefPost).filter(ReliefPost.id == post_id).first()
        water_before = post_before.water_liters
        med_before = post_before.medical_kits
        rescue_before = post_before.rescue_units

    approve_headers = {**headers, "Idempotency-Key": "idem-key-12345"}
    res1 = client.post(f"/v1/dispatch/{plan_id}/approve", headers=approve_headers)
    assert res1.status_code == 200
    assert res1.json()["decision_status"] == "APPROVED"

    # Duplicate click with same Idempotency-Key
    res2 = client.post(f"/v1/dispatch/{plan_id}/approve", headers=approve_headers)
    assert res2.status_code == 200
    assert res2.json()["decision_status"] == "APPROVED"

    with SessionLocal() as db:
        post_after = db.query(ReliefPost).filter(ReliefPost.id == post_id).first()
        assert post_after.water_liters == water_before - allocated["water_liters"]
        assert post_after.medical_kits == med_before - allocated["medical_kits"]
        assert post_after.rescue_units == rescue_before - allocated["rescue_units"]
