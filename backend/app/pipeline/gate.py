"""F1 — negation-aware priority gate and normalization. Fully deterministic, no LLM.

A clause that contains a negation pattern ("no one is trapped") cannot trigger a
priority keyword or a need. Other clauses of the same report still can, so
"no one is injured, but a man is trapped" stays P0.
"""
import json
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[3] / "data"

CLAUSE_SPLIT = re.compile(r"[.;,!?]|\b(?:but|and|however)\b", re.I)

NEGATIONS = [
    r"\bno ?one\b", r"\bnobody\b", r"\bnone (?:are|were)\b",
    r"\bnot (?:trapped|injured|missing|hurt)\b",
    r"\bno (?:injuries|casualties|one trapped)\b",
    r"\beveryone is safe\b", r"\ball (?:are|were) safe\b", r"\b(?:are|were) all safe\b",
    r"\bno need for\b", r"\bdon'?t need\b", r"\bdo not need\b",
    r"\bno (?:rescue|evacuation)\b",
    r"\b(?:finished|completed|ended) (?:the )?(?:evacuation|rescue)\b",
]

# "evacuation centre" is a place, not an emergency
EVAC = r"\bevacuat(?:e|ion)\b(?!\s+(?:cent(?:re|er)|site|camp|point))"
CRITICAL = [
    r"\btrapped\b", r"\brescue\b", EVAC, r"\bdrowning\b", r"\bcollapsed?\b", r"\boxygen\b",
    r"\binsulin\b", r"\bdialysis\b", r"\bmedical emergency\b", r"\bunconscious\b", r"\bbleeding\b",
    r"\binfant\b", r"\bnewborn\b", r"\belderly\b", r"\bpregnant\b", r"\bmissing\b", r"\bswept away\b",
    r"\bnot breathing\b", r"\bheart attack\b", r"\bin labou?r\b", r"\bgiving birth\b", r"\bunder rubble\b",
]
HIGH = [
    r"\binjured\b", r"\bno (?:drinking |clean )?water\b", r"\bwithout (?:clean |drinking )?water\b",
    r"\bno food\b", r"\bout of food\b", r"\bshelter needed\b", r"\bneeds? shelter\b",
    r"\bwithout shelter\b", r"\bhomeless\b", r"\blost (?:their )?homes\b", r"\btents?\b",
]

NEEDS = {
    "water": [r"\b(?:drinking|clean|no|need|needs|want|extra|without|for|of) (?:\w+ )?water\b",
              r"\bwater (?:supply|for|kits?|running)\b"],
    "food": [r"\bfood\b", r"\brice\b", r"\bmeals?\b", r"\bfeeding\b", r"\bformula\b", r"\bhungry\b"],
    "medical": [r"\bmedic(?:al|ine|s)?\b", r"\binsulin\b", r"\bdialysis\b", r"\boxygen\b", r"\bbleeding\b",
                r"\binjured\b", r"\bunconscious\b", r"\bfirst aid\b", r"\bbandages\b", r"\bambulance\b",
                r"\bhospital\b", r"\bheart attack\b", r"\bfever\b", r"\bcpr\b", r"\bmidwife\b",
                r"\bin labou?r\b", r"\bgiving birth\b", r"\bnot breathing\b"],
    "shelter": [r"\b(?:need|needs|without|no) (?:\w+ )?shelter\b", r"\bshelter (?:needed|tonight)\b",
                r"\btents?\b", r"\btarps?\b", r"\bblankets?\b", r"\bhomeless\b", r"\blost (?:their )?homes\b"],
    "rescue": [r"\brescue\b", r"\btrapped\b", EVAC, r"\bdrowning\b", r"\bmissing\b", r"\bswept away\b",
               r"\bstuck\b", r"\bunder rubble\b", r"\bburied\b", r"\bunaccounted\b"],
    "power": [r"\bpower\b", r"\bgenerators?\b", r"\belectricity\b"],
    "other": [r"\bsandbags?\b", r"\bcleaning\b"],
}

PEOPLE_NOUN = (r"(?:people|persons|residents|families|family|children|kids|evacuees|students|patients|"
               r"workers|staff|guests|travell?ers|passengers|fishermen|men|women)")
RANGE_RE = re.compile(rf"\b(\d+)\s*(?:to|-|–)\s*(\d+)\s+(?:[a-z]+\s+){{0,2}}?({PEOPLE_NOUN})\b", re.I)
SINGLE_RE = re.compile(rf"\b(\d+)\s+(?:[a-z]+\s+){{0,2}}?({PEOPLE_NOUN})\b", re.I)
FAMILY_OF_RE = re.compile(r"\bfamily of (\d+)\b", re.I)
DOZENS_RE = re.compile(r"\bdozens\b", re.I)

PRIORITY_RANK = {"P0_CRITICAL": 0, "P1_HIGH": 1, "P2_STANDARD": 2}
HIGH_PEOPLE_THRESHOLD = 50


@dataclass
class GateResult:
    priority: str
    location_key: str | None
    need_categories: list[str]
    people_min: int | None
    people_max: int | None
    is_incomplete: bool
    negation_hits: list[str] = field(default_factory=list)
    critical_hits: list[str] = field(default_factory=list)
    high_hits: list[str] = field(default_factory=list)

    def normalized(self) -> dict:
        return {k: v for k, v in asdict(self).items()
                if k in ("location_key", "need_categories", "people_min", "people_max")}


@lru_cache
def locations() -> dict[str, dict]:
    return json.loads((DATA_DIR / "locations.json").read_text(encoding="utf-8"))["locations"]


def location_info(key: str | None) -> dict | None:
    """Map position of a location_key for the situation map; None when the location is unknown."""
    loc = locations().get(key) if key else None
    if loc is None:
        return None
    return {"key": key, "name": loc["name"], "x": loc["x"], "z": loc["z"],
            "elevation": loc["elevation"], "terrain": loc["terrain"]}


@lru_cache
def _aliases() -> list[tuple[str, str]]:
    pairs = [(alias, key) for key, loc in locations().items() for alias in [key.replace("_", " "), *loc["aliases"]]]
    return sorted(pairs, key=lambda p: -len(p[0]))  # longest alias wins on overlap


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s'-]", " ", text.lower())).strip()


def normalize_location(text: str) -> str | None:
    t = f" {_norm(text)} "
    hits = [(t.find(f" {alias} "), key) for alias, key in _aliases() if f" {alias} " in t]
    return min(hits)[1] if hits else None  # earliest mention in the text


def _matches(patterns: list[str], clause: str) -> list[str]:
    return [m.group(0).lower() for p in patterns if (m := re.search(p, clause, re.I))]


def extract_people(text: str) -> tuple[int | None, int | None]:
    lows, highs = [], []
    for m in RANGE_RE.finditer(text):
        mult = (3, 5) if m.group(3).lower().startswith("famil") else (1, 1)
        lows.append(int(m.group(1)) * mult[0])
        highs.append(int(m.group(2)) * mult[1])
    remaining = RANGE_RE.sub(" ", text)
    for m in FAMILY_OF_RE.finditer(remaining):
        lows.append(int(m.group(1)))
        highs.append(int(m.group(1)))
    remaining = FAMILY_OF_RE.sub(" ", remaining)
    for m in SINGLE_RE.finditer(remaining):
        n = int(m.group(1))
        lo, hi = (n * 3, n * 5) if m.group(2).lower().startswith("famil") else (n, n)
        lows.append(lo)
        highs.append(hi)
    if DOZENS_RE.search(text):
        lows.append(24)
        highs.append(60)
    if not lows:
        return None, None
    return min(lows), max(highs)


def classify(text: str) -> GateResult:
    negation_hits: list[str] = []
    critical: list[str] = []
    high: list[str] = []
    needs: set[str] = set()
    for clause in filter(None, (c.strip() for c in CLAUSE_SPLIT.split(text))):
        negs = _matches(NEGATIONS, clause)
        if negs:
            negation_hits.extend(negs)
            continue
        critical += _matches(CRITICAL, clause)
        high += _matches(HIGH, clause)
        needs |= {cat for cat, pats in NEEDS.items() if _matches(pats, clause)}

    people_min, people_max = extract_people(text)
    if critical:
        priority = "P0_CRITICAL"
    elif high or (people_min is not None and people_min >= HIGH_PEOPLE_THRESHOLD):
        priority = "P1_HIGH"
    else:
        priority = "P2_STANDARD"

    location = normalize_location(text)
    return GateResult(
        priority=priority,
        location_key=location,
        need_categories=sorted(needs),
        people_min=people_min,
        people_max=people_max,
        is_incomplete=location is None or not needs,
        negation_hits=negation_hits,
        critical_hits=critical,
        high_hits=high,
    )
