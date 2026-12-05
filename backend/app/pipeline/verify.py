"""F3 — evidence-based verification.

The status is computed here, from evidence, by code. The LLM (added in M3) only writes
the summary and field-check questions; it can never set CORROBORATED.
"""


def evidence_status(distinct_sources: int, has_location: bool, has_needs: bool, llm_ok: bool) -> str:
    if not (has_location and has_needs):
        return "NEEDS_FIELD_CHECK"
    if distinct_sources >= 2:
        return "CORROBORATED"
    return "SINGLE_SOURCE_READY" if llm_ok else "UNVERIFIED_DRAFT"


def fallback_summary(text: str) -> str:
    return text if len(text) <= 140 else text[:139].rstrip() + "…"


def fallback_questions(has_location: bool, has_needs: bool) -> list[str]:
    qs = []
    if not has_location:
        qs.append("Where exactly is this? Give a district, landmark or street.")
    if not has_needs:
        qs.append("What is needed most right now (rescue, water, food, medical, shelter, power)?")
    qs.append("How many people are affected, and are any injured or trapped?")
    return qs[:3]
