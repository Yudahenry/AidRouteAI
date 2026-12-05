"""F2 — victim-safe dedup and range aggregation. Pure functions; the DB layer lives in routes.

Rules:
- Only clusters with the same location_key and an overlapping need are candidates.
- If the new report or the best candidate is P0, never merge: open a new cluster
  and attach a merge *suggestion* that only a human can accept.
- People counts aggregate as a range (min of mins, max of maxes), never a sum.
"""
import re
import uuid
from dataclasses import dataclass, field

from .gate import PRIORITY_RANK, GateResult

STOPWORDS = set("""
a an the and or but of in on at to for from by with without into near is are was were be been has have had
we our us they their them there here this that these those it its i my me you your he she his her
no not some any all about around roughly approx approximately at least still now please need needs needed
want wants asking request people person""".split())

TOKEN_RE = re.compile(r"[a-z]+")  # digits dropped on purpose: duplicate reports often disagree on counts


def tokens(text: str) -> set[str]:
    out = set()
    for t in TOKEN_RE.findall(text.lower()):
        if t in STOPWORDS or len(t) < 2:
            continue
        out.add(t[:-1] if len(t) > 3 and t.endswith("s") else t)
    return out


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


@dataclass
class Candidate:
    cluster_id: uuid.UUID
    priority: str
    location_key: str | None
    need_categories: list[str]
    report_texts: list[str]


@dataclass
class Decision:
    action: str  # "attach" | "new" | "new_with_suggestion"
    cluster_id: uuid.UUID | None = None
    similarity: float = 0.0
    reason: str | None = None
    scores: list[dict] = field(default_factory=list)


def decide(report: GateResult, text: str, candidates: list[Candidate], threshold: float) -> Decision:
    if report.location_key is None or not report.need_categories:
        return Decision("new")
    scored = []
    for c in candidates:
        shared = sorted(set(report.need_categories) & set(c.need_categories))
        if c.location_key != report.location_key or not shared:
            continue
        sim = max((similarity(text, t) for t in c.report_texts), default=0.0)
        scored.append((sim, c, shared))
    scores = [{"cluster_id": str(c.cluster_id), "similarity": round(s, 3), "priority": c.priority}
              for s, c, _ in scored]
    if not scored:
        return Decision("new", scores=scores)
    sim, best, shared = max(scored, key=lambda x: x[0])
    reason = f"same location_key {report.location_key}, need {'+'.join(shared)}, similarity {sim:.2f}"
    if report.priority == "P0_CRITICAL" or best.priority == "P0_CRITICAL":
        return Decision("new_with_suggestion", best.cluster_id, sim, reason, scores)
    if sim >= threshold:
        return Decision("attach", best.cluster_id, sim, reason, scores)
    return Decision("new", similarity=sim, scores=scores)


@dataclass
class Aggregate:
    priority: str
    min_people: int | None
    max_people: int | None
    need_categories: list[str]
    distinct_sources: int


def aggregate(reports: list[dict]) -> Aggregate:
    """reports: dicts with priority, people_min, people_max, need_categories, source."""
    mins = [r["people_min"] for r in reports if r["people_min"] is not None]
    maxs = [r["people_max"] for r in reports if r["people_max"] is not None]
    return Aggregate(
        priority=min((r["priority"] for r in reports), key=PRIORITY_RANK.__getitem__),
        min_people=min(mins) if mins else None,
        max_people=max(maxs) if maxs else None,
        need_categories=sorted({n for r in reports for n in r["need_categories"]}),
        distinct_sources=len({r["source"].strip().lower() for r in reports}),
    )
