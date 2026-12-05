import uuid

from conftest import new_session

from app.pipeline.dedup import Candidate, aggregate, decide, similarity
from app.pipeline.gate import classify
from app.pipeline.verify import evidence_status


def cand(text, priority="P1_HIGH", needs=("water",), loc="riverside"):
    return Candidate(cluster_id=uuid.uuid4(), priority=priority, location_key=loc,
                     need_categories=list(needs), report_texts=[text])


# ---------- pure core ----------

def test_p0_is_never_auto_merged_even_when_identical():
    text = "Riverside: family of 5 trapped on roof, need rescue."
    d = decide(classify(text), text, [cand(text, "P0_CRITICAL", ["rescue"])], threshold=0.45)
    assert d.action == "new_with_suggestion"
    assert "riverside" in d.reason and "rescue" in d.reason and "similarity" in d.reason


def test_non_p0_report_does_not_merge_into_p0_cluster():
    p0 = cand("Riverside rooftop rescue needed water rising", "P0_CRITICAL", ["rescue", "water"])
    text = "Riverside residents need drinking water"
    assert decide(classify(text), text, [p0], threshold=0.0).action == "new_with_suggestion"


def test_non_p0_duplicate_attaches_with_reason():
    a = "Riverside mosque shelter has 90 people and no drinking water."
    b = "No drinking water at the Riverside mosque shelter, about 90 people there."
    d = decide(classify(b), b, [cand(a)], threshold=0.45)
    assert d.action == "attach"
    assert d.reason.startswith("same location_key riverside")


def test_below_threshold_creates_new_cluster():
    a = "Riverside market stalls need water to clean mud."
    b = "Riverside mosque shelter has 90 people and no drinking water."
    assert decide(classify(b), b, [cand(a)], threshold=0.45).action == "new"


def test_different_location_or_needs_are_not_candidates():
    text = "Riverside shelter no drinking water for 90 people"
    assert decide(classify(text), text, [cand(text, loc="harbor")], 0.0).action == "new"
    assert decide(classify(text), text, [cand(text, needs=["power"])], 0.0).action == "new"


def test_incomplete_report_never_merges():
    text = "Need water and food for about 50 people near the big bridge."
    assert decide(classify(text), text, [cand(text, loc=None)], 0.0).action == "new"


def test_similarity_ignores_stopwords():
    assert similarity("the water at the shelter", "water shelter") == 1.0


def test_ranges_are_min_max_never_sums():
    agg = aggregate([
        {"priority": "P1_HIGH", "people_min": 100, "people_max": 130, "need_categories": ["food"], "source": "a"},
        {"priority": "P2_STANDARD", "people_min": 120, "people_max": 120, "need_categories": ["water"], "source": "b"},
        {"priority": "P1_HIGH", "people_min": None, "people_max": None, "need_categories": [], "source": "a"},
    ])
    assert (agg.min_people, agg.max_people) == (100, 130)
    assert agg.priority == "P1_HIGH"
    assert agg.need_categories == ["food", "water"]
    assert agg.distinct_sources == 2


def test_status_is_computed_from_distinct_sources():
    assert evidence_status(distinct_sources=2, has_location=True, has_needs=True, llm_ok=False) == "CORROBORATED"
    assert evidence_status(distinct_sources=1, has_location=True, has_needs=True, llm_ok=True) == "SINGLE_SOURCE_READY"
    assert evidence_status(distinct_sources=1, has_location=True, has_needs=True, llm_ok=False) == "UNVERIFIED_DRAFT"
    assert evidence_status(distinct_sources=3, has_location=False, has_needs=True, llm_ok=True) == "NEEDS_FIELD_CHECK"


# ---------- through the API ----------

def post(client, h, text, source):
    r = client.post("/v1/reports", headers=h, json={"text": text, "source": source})
    assert r.status_code == 200, r.text
    return r.json()


def test_two_p0_reports_same_location_get_two_clusters_and_a_suggestion(client, session_headers):
    a = post(client, session_headers, "Riverside: family of 5 trapped on roof, need boat rescue.", "hotline-1")
    b = post(client, session_headers, "Riverside: 5 people trapped on a rooftop, send rescue boat.", "radio-2")
    assert a["cluster"]["id"] != b["cluster"]["id"]
    assert b["cluster"]["suggested_merge_cluster_id"] == a["cluster"]["id"]
    assert "similarity" in b["cluster"]["suggested_merge_reason"]
    stages = {t["stage"] for t in client.get("/v1/state", headers=session_headers).json()["traces"]}
    assert {"gate", "dedup"} <= stages


def test_non_p0_duplicates_merge_and_keep_a_range(client, session_headers):
    post(client, session_headers, "North District evacuation centre: 120 evacuees, no food since morning.", "centre-nd")
    b = post(client, session_headers, "North district evacuation centre has no food, roughly 100 to 130 people.", "red-cross")
    c = b["cluster"]
    assert len(c["reports"]) == 2
    assert b["report"]["merge_reason"].startswith("same location_key north_district")
    assert (c["min_people"], c["max_people"]) == (100, 130)  # not 250
    assert c["verification_status"] == "CORROBORATED"


def test_unmerge_moves_report_and_recomputes_both_ranges(client, session_headers):
    post(client, session_headers, "North District evacuation centre: 120 evacuees, no food since morning.", "centre-nd")
    b = post(client, session_headers, "North district evacuation centre has no food, roughly 100 to 130 people.", "red-cross")
    r = client.post(f"/v1/reports/{b['report']['id']}/unmerge", headers=session_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["new_cluster"]["id"] != body["old_cluster"]["id"]
    assert (body["new_cluster"]["min_people"], body["new_cluster"]["max_people"]) == (100, 130)
    assert (body["old_cluster"]["min_people"], body["old_cluster"]["max_people"]) == (120, 120)
    assert body["old_cluster"]["verification_status"] != "CORROBORATED"


def test_unmerge_lone_report_is_409(client, session_headers):
    a = post(client, session_headers, "Harbor generator needed for cold storage.", "fish-coop")
    r = client.post(f"/v1/reports/{a['report']['id']}/unmerge", headers=session_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "REPORT_ALREADY_ALONE"


def test_accept_merge_joins_p0_clusters_with_min_max_range(client, session_headers):
    a = post(client, session_headers, "Riverside: family of 5 trapped on roof, need boat rescue.", "hotline-1")
    b = post(client, session_headers, "Riverside: 8 to 15 people trapped on a rooftop, send rescue boat.", "radio-2")
    r = client.post(f"/v1/clusters/{b['cluster']['id']}/accept-merge", headers=session_headers)
    assert r.status_code == 200, r.text
    merged = r.json()["cluster"]
    assert merged["id"] == a["cluster"]["id"]
    assert (merged["min_people"], merged["max_people"]) == (5, 15)
    assert len(merged["reports"]) == 2
    ids = [c["id"] for c in client.get("/v1/state", headers=session_headers).json()["clusters"]]
    assert b["cluster"]["id"] not in ids


def test_accept_merge_without_suggestion_is_409(client, session_headers):
    a = post(client, session_headers, "Harbor generator needed for cold storage.", "fish-coop")
    r = client.post(f"/v1/clusters/{a['cluster']['id']}/accept-merge", headers=session_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "NO_MERGE_SUGGESTION"


def test_other_sessions_cluster_is_404(client, session_headers):
    a = post(client, session_headers, "Harbor generator needed for cold storage.", "fish-coop")
    r = client.post(f"/v1/reports/{a['report']['id']}/unmerge", headers=new_session())
    assert r.status_code == 404


def test_report_validation_is_422(client, session_headers):
    r = client.post("/v1/reports", headers=session_headers, json={"text": "", "source": "x"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    r = client.post("/v1/reports", headers=session_headers, json={"text": "x" * 2001, "source": "x"})
    assert r.status_code == 422


def test_keep_separate_clears_the_suggestion_and_keeps_both(client, session_headers):
    post(client, session_headers, "Riverside: family of 5 trapped on roof, need boat rescue.", "hotline-1")
    b = post(client, session_headers, "Riverside: 5 people trapped on a rooftop, send rescue boat.", "radio-2")
    r = client.post(f"/v1/clusters/{b['cluster']['id']}/dismiss-merge", headers=session_headers)
    assert r.status_code == 200, r.text
    assert r.json()["cluster"]["suggested_merge_cluster_id"] is None
    assert len(client.get("/v1/state", headers=session_headers).json()["clusters"]) == 2
    again = client.post(f"/v1/clusters/{b['cluster']['id']}/dismiss-merge", headers=session_headers)
    assert again.status_code == 409 and again.json()["error"]["code"] == "NO_MERGE_SUGGESTION"
