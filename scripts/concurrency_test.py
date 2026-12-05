"""Fire 20 concurrent approves at one draft plan: 10 share one Idempotency-Key, 10 use distinct keys.
Asserts stock decreased exactly once. Needs a running API (docker compose up).

    python scripts/concurrency_test.py [--api http://localhost:8000]
"""
import argparse
import threading
import uuid
from collections import Counter

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--api", default="http://localhost:8000")
api = ap.parse_args().api.rstrip("/")
h = {"X-Session-ID": str(uuid.uuid4())}

with httpx.Client(base_url=api, headers=h, timeout=30) as c:
    c.post("/v1/reset").raise_for_status()
    plan = c.post("/v1/reports", json={"text": "Harbor: 40 residents need drinking water.",
                                       "source": "concurrency-test"}).raise_for_status().json()["plan"]
    stock = lambda: next(p["quantity"] for p in c.get("/v1/state").json()["posts"] if p["id"] == plan["post_id"])
    before = stock()

keys = ["shared-key"] * 10 + [f"distinct-{i}" for i in range(10)]
results: list[tuple[str, int, str]] = []
barrier = threading.Barrier(len(keys))


def fire(key: str) -> None:
    with httpx.Client(base_url=api, timeout=30) as c:
        barrier.wait()  # release all 20 requests at the same moment
        r = c.post(f"/v1/dispatch/{plan['id']}/approve", headers={**h, "Idempotency-Key": key})
        body = r.json()
        tag = ("replayed" if body.get("replayed") else "applied") if r.status_code == 200 else body["error"]["code"]
        results.append((key, r.status_code, tag))


threads = [threading.Thread(target=fire, args=(k,)) for k in keys]
for t in threads:
    t.start()
for t in threads:
    t.join()

with httpx.Client(base_url=api, headers=h, timeout=30) as c:
    after = next(p["quantity"] for p in c.get("/v1/state").json()["posts"] if p["id"] == plan["post_id"])

outcomes = Counter(tag for _, _, tag in results)
print(f"plan: {plan['quantity']} {plan['item']} from {plan['post_name']}")
print(f"requests: {len(results)} (10 shared key, 10 distinct keys)")
print(f"outcomes: {dict(sorted(outcomes.items()))}")
print(f"stock before: {before}, after: {after}, expected after: {before - plan['quantity']}")
assert after == before - plan["quantity"], "stock was not cut exactly once"
assert outcomes["applied"] == 1, "exactly one request must apply the approval"
print("PASS: stock decreased exactly once")
