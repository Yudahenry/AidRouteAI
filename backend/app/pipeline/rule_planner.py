"""Deterministic fallback planner: used for P2, in outage, when the LLM fails, or when the
agent's proposals keep failing guardrails. Always produces a plan if any stock exists."""
from .planner_types import Proposal
from .tools import estimate_need, items_for_need, ratios


def build_rule_plan(cluster: dict, posts: list[dict]) -> Proposal | None:
    needs = [n for n in ratios()["need_order"] if n in cluster["need_categories"]]
    partial: tuple[dict, dict] | None = None
    for need in needs:
        for item in items_for_need(need):
            est = estimate_need(item, cluster["min_people"], cluster["max_people"], cluster["priority"])
            stocked = [p for p in posts if p["item"] == item and p["quantity"] > 0]
            stocked.sort(key=lambda p: (p["location_key"] != cluster["location_key"], -p["quantity"]))
            enough = [p for p in stocked if p["quantity"] >= est["quantity"]]
            if enough:
                post = enough[0]
                return Proposal(post["id"], item, est["quantity"],
                                f"Top need '{need}': {est['quantity']} {item.replace('_', ' ')} for {est['people']} people "
                                f"({est['people_basis']}) from {post['name']}.", est["assumptions"])
            if stocked and (partial is None or stocked[0]["quantity"] > partial[0]["quantity"]):
                partial = (max(stocked, key=lambda p: p["quantity"]), est)
        if partial:  # no post covers the top need fully: send what the best post has
            post, est = partial
            return Proposal(post["id"], post["item"], post["quantity"],
                            f"Partial dispatch: {post['quantity']} of {est['quantity']} {post['item'].replace('_', ' ')} "
                            f"needed, from {post['name']}.",
                            [*est["assumptions"], f"partial: only {post['quantity']} in stock at the best post"])
    return None
