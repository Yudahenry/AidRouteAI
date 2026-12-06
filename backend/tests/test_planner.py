import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

from conftest import new_session, reply, submit, tool_call

from app.pipeline.planner import Proposal, check_guardrails
from app.pipeline.rule_planner import build_rule_plan
from app.pipeline.tools import estimate_need

VERIFY_OK = reply(json.dumps({"summary": "People trapped in Riverside.", "clarification_questions": []}))

P0 = {"id": uuid.uuid4(), "priority": "P0_CRITICAL", "location_key": "riverside", "need_categories": ["rescue", "water"],
      "min_people": 8, "max_people": 15, "verification_status": "SINGLE_SOURCE_READY"}
POSTS = [
    {"id": uuid.uuid4(), "name": "North Post", "location_key": "north_district", "item": "water_kits", "quantity": 200},
    {"id": uuid.uuid4(), "name": "Riverside Depot", "location_key": "riverside", "item": "rescue_boats", "quantity": 4},
    {"id": uuid.uuid4(), "name": "Riverside Depot", "location_key": "riverside", "item": "water_kits", "quantity": 3},
]


# ---------- pure ----------

def test_estimate_uses_max_for_p0_and_midpoint_otherwise():
    assert estimate_need("water_kits", 8, 15, "P0_CRITICAL")["quantity"] == 8   # ceil(15 * 0.5)
    assert estimate_need("water_kits", 8, 15, "P1_HIGH")["quantity"] == 6       # ceil(11.5 * 0.5)
    unknown = estimate_need("water_kits", None, None, "P1_HIGH")
    assert unknown["quantity"] == 3 and any("unknown" in a for a in unknown["assumptions"])


def test_rule_plan_takes_top_need_and_prefers_same_location():
    p = build_rule_plan(P0, POSTS)
    assert p.item == "rescue_boats" and p.post_id == POSTS[1]["id"] and p.quantity == 2  # ceil(15 * 0.125)
    assert check_guardrails(p, P0, POSTS) == []


def test_rule_plan_is_partial_when_no_post_has_enough():
    cluster = {**P0, "need_categories": ["rescue"], "max_people": 100}
    p = build_rule_plan(cluster, POSTS)
    assert p.quantity == 4 and any("partial" in a for a in p.assumptions)
    assert check_guardrails(p, cluster, POSTS) == []


def test_guardrail_rejects_quantity_over_stock():
    p = Proposal(POSTS[2]["id"], "water_kits", 8, "x", [])
    assert any("stock" in v for v in check_guardrails(p, P0, POSTS))


def test_guardrail_rejects_unknown_item_and_foreign_post():
    assert any("catalog" in v for v in check_guardrails(Proposal(POSTS[0]["id"], "helicopters", 1, "x", []), P0, POSTS))
    assert any("post" in v for v in check_guardrails(Proposal(uuid.uuid4(), "water_kits", 1, "x", []), P0, POSTS))


def test_guardrail_rejects_p0_plan_below_max_people_estimate():
    p = Proposal(POSTS[0]["id"], "water_kits", 6, "used midpoint", [])  # max_people estimate is 8
    assert any("max_people" in v for v in check_guardrails(p, P0, POSTS))


def test_guardrail_rejects_item_for_a_need_the_cluster_does_not_have():
    p = Proposal(POSTS[0]["id"], "water_kits", 8, "x", [])
    assert any("need" in v for v in check_guardrails(p, {**P0, "need_categories": ["rescue"]}, POSTS))


# ---------- agent through the API ----------

def _post_id(client, h, name, item):
    return next(p["id"] for p in client.get("/v1/state", headers=h).json()["posts"]
                if p["name"] == name and p["item"] == item)


def test_agent_plan_uses_tools_and_is_traced(client, session_headers, fake_llm):
    h = session_headers
    boats = _post_id(client, h, "Riverside Depot", "rescue_boats")
    fake = fake_llm(
        VERIFY_OK,
        tool_call("get_cluster", {}),
        tool_call("estimate_need", {"item": "rescue_boats"}),
        tool_call("find_posts_with_item", {"item": "rescue_boats", "min_qty": 1}),
        tool_call("propose_plan", {"post_id": boats, "item": "rescue_boats", "quantity": 2,
                                   "rationale": "Same-area depot, 2 boats for up to 15 people.",
                                   "assumptions": ["1 boat per 8 people"]}),
    )
    out = submit(client, h, "Riverside: 8 to 15 people trapped on a shop roof, need rescue.")
    plan = out["plan"]
    assert plan["planner_mode"] == "agent" and plan["status"] == "DRAFT" and plan["quantity"] == 2
    assert fake.handlers == []
    traces = client.get("/v1/state", headers=h).json()["traces"]
    tools = {t["tool_name"] for t in traces if t["stage"] == "planner"}
    assert {"get_cluster", "estimate_need", "find_posts_with_item", "propose_plan"} <= tools
    assert any(t["stage"] == "guardrail" for t in traces)
    stock = next(p["quantity"] for p in client.get("/v1/state", headers=h).json()["posts"] if p["id"] == boats)
    assert stock == 4  # drafting never moves stock


def test_agent_violation_twice_falls_back_to_rule_plan(client, session_headers, fake_llm):
    h = session_headers
    boats = _post_id(client, h, "Riverside Depot", "rescue_boats")
    too_many = {"post_id": boats, "item": "rescue_boats", "quantity": 99, "rationale": "lots", "assumptions": []}
    fake = fake_llm(VERIFY_OK, tool_call("propose_plan", too_many), tool_call("propose_plan", too_many, "c2"))
    plan = submit(client, h, "Riverside: 8 to 15 people trapped on a shop roof, need rescue.")["plan"]
    assert plan["planner_mode"] == "rule" and plan["quantity"] == 2
    assert "exceeds" in fake.calls[2]["messages"][-1]["content"]  # violation fed back once
    rejected = [t for t in client.get("/v1/state", headers=h).json()["traces"] if t["stage"] == "guardrail"]
    assert len([t for t in rejected if t["output"].get("violations")]) == 2


def test_llm_down_still_gives_p0_a_draft(client, session_headers, fake_llm):
    fake_llm(httpx.Response(500), httpx.Response(500), httpx.Response(503), httpx.Response(503))
    out = submit(client, session_headers, "Riverside: 8 to 15 people trapped on a shop roof, need rescue.")
    assert out["cluster"]["verification_status"] == "UNVERIFIED_DRAFT"
    assert out["plan"]["planner_mode"] == "rule" and out["plan"]["status"] == "DRAFT"


def test_outage_gives_p0_a_rule_draft_without_llm(client, session_headers, fake_llm):
    fake = fake_llm()
    client.post("/v1/outage/toggle", headers=session_headers)
    out = submit(client, session_headers, "Riverside: 8 to 15 people trapped on a shop roof, need rescue.")
    assert out["plan"]["planner_mode"] == "rule" and fake.calls == []


def test_p2_uses_rule_planner_only(client, session_headers, fake_llm):
    fake = fake_llm(reply(json.dumps({"summary": "Harbor needs a generator."})))
    plan = submit(client, session_headers, "Harbor cold storage needs a generator.")["plan"]
    assert plan["planner_mode"] == "rule" and plan["item"] == "power_generators"
    assert len(fake.calls) == 1  # verify only


# ---------- approve / reject ----------

def _draft(client, h):
    return submit(client, h, "Harbor: 40 residents need drinking water.")["plan"]


def _stock(client, h, post_id):
    return next(p["quantity"] for p in client.get("/v1/state", headers=h).json()["posts"] if p["id"] == post_id)


def approve(client, h, plan_id, key):
    return client.post(f"/v1/dispatch/{plan_id}/approve", headers={**h, "Idempotency-Key": key})


def test_approve_cuts_stock_and_replay_returns_same_body(client, session_headers):
    h = session_headers
    plan = _draft(client, h)
    before = _stock(client, h, plan["post_id"])
    first = approve(client, h, plan["id"], "k-1")
    assert first.status_code == 200, first.text
    again = approve(client, h, plan["id"], "k-1")
    assert again.status_code == 200
    assert {**again.json(), "replayed": False} == first.json() and again.json()["replayed"] is True
    assert _stock(client, h, plan["post_id"]) == before - plan["quantity"]
    assert first.json()["message"].startswith("Approved")


def test_second_approve_with_other_key_is_409(client, session_headers):
    plan = _draft(client, session_headers)
    approve(client, session_headers, plan["id"], "k-a")
    r = approve(client, session_headers, plan["id"], "k-b")
    assert r.status_code == 409 and r.json()["error"]["code"] == "PLAN_ALREADY_DECIDED"


def test_approve_requires_idempotency_key(client, session_headers):
    plan = _draft(client, session_headers)
    r = client.post(f"/v1/dispatch/{plan['id']}/approve", headers=session_headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_insufficient_stock_is_409_with_specific_message(client, session_headers):
    from app import db
    h = session_headers
    plan = _draft(client, h)
    with db.tx() as conn:
        conn.execute("UPDATE relief_posts SET quantity = 1 WHERE id = %s", (plan["post_id"],))
    r = approve(client, h, plan["id"], "k-x")
    assert r.status_code == 409 and r.json()["error"]["code"] == "INSUFFICIENT_STOCK"
    assert f"need {plan['quantity']}, have 1" in r.json()["error"]["message"]
    assert _stock(client, h, plan["post_id"]) == 1


def test_reject_then_approve_is_409(client, session_headers):
    plan = _draft(client, session_headers)
    assert client.post(f"/v1/dispatch/{plan['id']}/reject", headers=session_headers).json()["plan"]["status"] == "REJECTED"
    assert approve(client, session_headers, plan["id"], "k-r").status_code == 409


def test_other_session_cannot_approve(client, session_headers):
    plan = _draft(client, session_headers)
    assert approve(client, new_session(), plan["id"], "k-o").status_code == 404


def test_concurrent_approves_cut_stock_exactly_once(client, session_headers):
    h = session_headers
    plan = _draft(client, h)
    before = _stock(client, h, plan["post_id"])
    keys = ["shared"] * 10 + [f"distinct-{i}" for i in range(10)]
    with ThreadPoolExecutor(max_workers=20) as pool:
        codes = list(pool.map(lambda k: approve(client, h, plan["id"], k).status_code, keys))
    assert _stock(client, h, plan["post_id"]) == before - plan["quantity"]
    assert codes.count(200) >= 1 and set(codes) <= {200, 409}


def test_approval_survives_merge_and_blocks_a_second_draft(client, session_headers):
    """An approved dispatch moves with its reports into the merged incident; nothing re-drafts on top of it."""
    h = session_headers
    a = submit(client, h, "Riverside: family of 5 trapped on roof, need boat rescue.", "hotline-1")
    b = submit(client, h, "Riverside: 8 to 15 people trapped on a rooftop, send rescue boat.", "radio-2")
    assert b["cluster"]["suggested_merge_cluster_id"] == a["cluster"]["id"]
    before = _stock(client, h, b["plan"]["post_id"])
    assert approve(client, h, b["plan"]["id"], "k-merge").status_code == 200

    r = client.post(f"/v1/clusters/{b['cluster']['id']}/accept-merge", headers=h)
    assert r.status_code == 200, r.text

    plans = [p for p in client.get("/v1/state", headers=h).json()["plans"] if p["cluster_id"] == a["cluster"]["id"]]
    assert [(p["id"], p["status"]) for p in plans if p["status"] == "APPROVED"] == [(b["plan"]["id"], "APPROVED")]
    assert not [p for p in plans if p["status"] == "DRAFT"], "a second draft would send the boats twice"
    assert _stock(client, h, b["plan"]["post_id"]) == before - b["plan"]["quantity"]


def test_rule_plan_sends_rescue_team_not_boat_to_a_land_rescue():
    teams = {"id": uuid.uuid4(), "name": "Central Clinic Store", "location_key": "central", "item": "rescue_teams",
             "quantity": 3}
    land = {**P0, "location_key": "north_district", "need_categories": ["rescue"], "max_people": 3,
            "report_text": "North District: bridge collapsed, 3 people trapped under debris."}
    assert build_rule_plan(land, [*POSTS, teams]).item == "rescue_teams"
    flood = {**land, "report_text": "Family trapped on their roof, water rising."}
    assert build_rule_plan(flood, [*POSTS, teams]).item == "rescue_boats"


def test_agent_accepts_object_arguments_and_returns_reasoning(fake_llm):
    from app.pipeline.planner import run_agent
    boats = POSTS[1]
    first = tool_call("get_cluster", {})
    first_body = json.loads(first.content)
    first_body["choices"][0]["message"]["reasoning_details"] = [{"type": "reasoning.encrypted", "data": "sig"}]
    plan = {"post_id": str(boats["id"]), "item": "rescue_boats", "quantity": 2, "rationale": "boats for 15"}
    second = httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c2", "type": "function", "function": {"name": "propose_plan", "arguments": plan}}]}}]})
    fake = fake_llm(httpx.Response(200, json=first_body), second)
    p = run_agent(P0, POSTS, [])
    assert p is not None and p.item == "rescue_boats" and p.quantity == 2
    assistant = next(m for m in fake.calls[1]["messages"] if m["role"] == "assistant")
    assert assistant["reasoning_details"] == [{"type": "reasoning.encrypted", "data": "sig"}]
