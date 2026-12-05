"""The planner's 4 tools. Read-only and bound to one session and one cluster.

The agent never sees other sessions' data: tools work on the cluster being planned and a
snapshot of this session's posts. estimate_need takes people counts from the cluster, not
from the model, so the model cannot shrink a P0 estimate.
"""
import json
import math
import uuid
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[3] / "data"


@lru_cache
def ratios() -> dict:
    return json.loads((DATA_DIR / "need_ratios.json").read_text(encoding="utf-8"))


def catalog() -> dict:
    return ratios()["items"]


def items_for_need(need: str) -> list[str]:
    return [item for item, spec in catalog().items() if spec["need"] == need]


def estimate_need(item: str, min_people: int | None, max_people: int | None, priority: str) -> dict:
    spec = catalog()[item]
    assumptions = [f"{spec['per_person']} {item.replace('_', ' ')} per person (configurable demo assumption)"]
    if max_people is None:
        people = ratios()["default_people_when_unknown"]
        assumptions.append(f"people count unknown: assumed {people}")
        basis = "default"
    elif priority == "P0_CRITICAL":
        people, basis = max_people, "max_people (P0 plans for the worst case)"
    else:
        people, basis = math.ceil((min_people + max_people) / 2), "midpoint of range"
    qty = max(spec["min_qty"], math.ceil(people * spec["per_person"]))
    return {"item": item, "quantity": qty, "people": people, "people_basis": basis, "assumptions": assumptions}


class PlannerTools:
    def __init__(self, cluster: dict, posts: list[dict]):
        self.cluster = cluster
        self.posts = posts

    def get_cluster(self, cluster_id: str | None = None) -> dict:
        if cluster_id and cluster_id != str(self.cluster["id"]):
            return {"error": "you may only read the cluster you are planning"}
        c = self.cluster
        return {"cluster_id": str(c["id"]), "priority": c["priority"], "location_key": c["location_key"],
                "needs": c["need_categories"], "min_people": c["min_people"], "max_people": c["max_people"],
                "verification_status": c["verification_status"],
                "catalog": {n: items_for_need(n) for n in c["need_categories"] if items_for_need(n)}}

    def find_posts_with_item(self, item: str, min_qty: int = 1) -> dict:
        if item not in catalog():
            return {"error": f"unknown item {item!r}; catalog: {sorted(catalog())}"}
        rows = [p for p in self.posts if p["item"] == item and p["quantity"] >= int(min_qty)]
        rows.sort(key=lambda p: (p["location_key"] != self.cluster["location_key"], -p["quantity"]))
        return {"posts": [{"post_id": str(p["id"]), "name": p["name"], "location_key": p["location_key"],
                           "stock": p["quantity"]} for p in rows]}

    def estimate_need(self, item: str, **_ignored) -> dict:
        if item not in catalog():
            return {"error": f"unknown item {item!r}; catalog: {sorted(catalog())}"}
        c = self.cluster
        return estimate_need(item, c["min_people"], c["max_people"], c["priority"])

    def run(self, name: str, args: dict) -> dict:
        fn = {"get_cluster": self.get_cluster, "find_posts_with_item": self.find_posts_with_item,
              "estimate_need": self.estimate_need}.get(name)
        if fn is None:
            return {"error": f"unknown tool {name!r}"}
        try:
            return fn(**args)
        except (TypeError, ValueError, KeyError) as e:
            return {"error": f"bad arguments: {e}"}


def as_uuid(value) -> uuid.UUID | None:
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except ValueError:
        return None
