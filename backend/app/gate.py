import re
from typing import List, Tuple

from backend.app.schemas import GateResult, UrgencyLevel

# Negation patterns checked BEFORE life-safety keyword matching.
NEGATION_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("no one trapped", re.compile(r"\bno\s+one\s+(?:is\s+|was\s+|are\s+|were\s+)?(?:trapped|stuck|stranded|injured|hurt|missing)\b", re.I)),
    ("nobody trapped/injured", re.compile(r"\bnobody\s+(?:is\s+|was\s+|are\s+|were\s+)?(?:trapped|stuck|stranded|injured|hurt|missing)\b", re.I)),
    ("none trapped/injured", re.compile(r"\bnone\s+(?:of\s+\w+\s+)?(?:are\s+|were\s+)?(?:trapped|injured|hurt|missing)\b", re.I)),
    ("not trapped/injured", re.compile(r"\bnot\s+(?:trapped|stuck|injured|critical|an\s+emergency|in\s+danger)\b", re.I)),
    ("no medical emergency", re.compile(r"\bno\s+(?:medical\s+emergency|emergency|injuries|casualties|collapse|flash\s+flood|evacuation\s+needed)\b", re.I)),
    ("without injuries", re.compile(r"\bwithout\s+(?:any\s+)?(?:injuries|casualties|anyone\s+trapped)\b", re.I)),
    ("everyone is safe", re.compile(r"\beveryone\s+(?:is\s+|are\s+)?safe\b", re.I)),
    ("all safe / all clear", re.compile(r"\b(?:all\s+(?:residents\s+|people\s+)?(?:are\s+)?safe|all\s+clear|safely\s+evacuated|false\s+alarm)\b", re.I)),
    ("no rescue needed", re.compile(r"\bno\s+(?:rescue|oxygen|insulin)\s+(?:needed|required)\b", re.I)),
]

# Life-safety P0 keywords (checked only on non-negated clauses).
P0_KEYWORDS: List[Tuple[str, re.Pattern[str]]] = [
    ("trapped", re.compile(r"\btrapped\b", re.I)),
    ("rescue", re.compile(r"\brescue\b", re.I)),
    ("evacuation", re.compile(r"\bevacuat(?:ion|e|ing)\b", re.I)),
    ("oxygen", re.compile(r"\boxygen\b", re.I)),
    ("insulin", re.compile(r"\binsulin\b", re.I)),
    ("medical emergency", re.compile(r"\bmedical\s+emergency\b", re.I)),
    ("collapsed", re.compile(r"\bcollaps(?:ed|e|ing)\b", re.I)),
    ("infant", re.compile(r"\binfants?\b|\bnewborn\b|\bneonatal\b", re.I)),
    ("elderly", re.compile(r"\belderly\b|\bsenior\s+citizens?\b", re.I)),
    ("flash flood", re.compile(r"\bflash\s+flood(?:ing)?\b", re.I)),
]

P1_KEYWORDS: List[re.Pattern[str]] = [
    re.compile(r"\burgent(?:ly)?\b", re.I),
    re.compile(r"\bimmediate(?:ly)?\b", re.I),
    re.compile(r"\brunning\s+out\b", re.I),
    re.compile(r"\bno\s+clean\s+water\b", re.I),
    re.compile(r"\bpower\s+outage\b", re.I),
    re.compile(r"\bmedical\b|\bmedicine\b|\bclinic\b", re.I),
    re.compile(r"\bshelter\b|\bblankets?\b", re.I),
]

REGION_ALIASES: List[Tuple[str, re.Pattern[str]]] = [
    ("North District", re.compile(r"\b(?:north\s+district|northern\s+sector|north\s+zone|north\s+ward)\b", re.I)),
    ("South District", re.compile(r"\b(?:south\s+district|southern\s+sector|south\s+zone|south\s+ward)\b", re.I)),
    ("East Harbor", re.compile(r"\b(?:east\s+harbor|eastern\s+harbor|east\s+port|east\s+district|harbor\s+east)\b", re.I)),
    ("West Valley", re.compile(r"\b(?:west\s+valley|western\s+valley|west\s+district|valley\s+west)\b", re.I)),
    ("Central Hub", re.compile(r"\b(?:central\s+hub|downtown|city\s+center|central\s+district)\b", re.I)),
    ("Riverbank Zone", re.compile(r"\b(?:riverbank|river\s+bank|riverside|river\s+zone)\b", re.I)),
    ("Hilltop Sector", re.compile(r"\b(?:hilltop|hill\s+top|highland\s+sector)\b", re.I)),
]

SECTOR_REGEX = re.compile(r"\b(sector\s+[a-z0-9]+|district\s+[a-z0-9]+|zone\s+[a-z0-9]+|ward\s+[a-z0-9]+|block\s+[a-z0-9]+)\b", re.I)

NEED_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("RESCUE", re.compile(r"\b(?:trapped|rescue|collaps(?:ed|e)|evacuat(?:ion|e)|flash\s+flood|boat|rope)\b", re.I)),
    ("MEDICAL", re.compile(r"\b(?:oxygen|insulin|medical|medicine|clinic|first\s+aid|injur(?:ed|ies)|dialysis|paramedic)\b", re.I)),
    ("WATER", re.compile(r"\b(?:water|drinking\s+water|hydration|purification\s+tablets?)\b", re.I)),
    ("FOOD", re.compile(r"\b(?:food|meals?|rations?|rice|baby\s+formula|hungry|starving)\b", re.I)),
    ("SHELTER", re.compile(r"\b(?:shelter|tents?|blankets?|tarps?|tarpaulin|sleeping\s+bags?)\b", re.I)),
]

CLAUSE_SPLIT_REGEX = re.compile(r"[.;!?]+|,\s*|\b(?:but|however|although|yet)\b", re.I)
RANGE_REGEX = re.compile(
    r"\b(?:between\s+)?(\d{1,4})\s*(?:-|to|or|and)\s*(\d{1,4})\s*(?:people|persons|victims|residents|patients|elderly|infants|children|adults|evacuees|survivors|individuals|families)?\b",
    re.I,
)
COUNT_REGEX = re.compile(
    r"\b(\d{1,4})\s*(?:people|persons|victims|residents|patients|elderly|infants|children|adults|evacuees|survivors|individuals|families)\b",
    re.I,
)
ZERO_PEOPLE_REGEX = re.compile(r"\b(?:no\s+one|nobody|zero\s+people|0\s+people)\b", re.I)


def _normalize_region(text: str) -> Tuple[str, bool]:
    for canonical, pattern in REGION_ALIASES:
        if pattern.search(text):
            return canonical, True
    sector_match = SECTOR_REGEX.search(text)
    if sector_match:
        return sector_match.group(1).title(), True
    return "Unknown", False


def _normalize_need(text: str, negated_clauses_mask: bool = False) -> Tuple[str, bool]:
    for need_type, pattern in NEED_RULES:
        if pattern.search(text):
            return need_type, True
    return "GENERAL", False


def _extract_headcount(text: str) -> Tuple[int, int, bool]:
    range_match = RANGE_REGEX.search(text)
    if range_match:
        low = int(range_match.group(1))
        high = int(range_match.group(2))
        if low > high:
            low, high = high, low
        return low, high, True

    count_matches = COUNT_REGEX.findall(text)
    if count_matches:
        nums = [int(n) for n in count_matches]
        return min(nums), max(nums), True

    if ZERO_PEOPLE_REGEX.search(text):
        return 0, 0, True

    return 0, 0, False


def evaluate_safety_gate(text: str) -> GateResult:
    """
    Evaluate negation patterns BEFORE flagging P0_CRITICAL life-safety urgency,
    then normalize region, need category, headcount, and completeness score.
    """
    clauses = [c.strip() for c in CLAUSE_SPLIT_REGEX.split(text) if c.strip()]
    matched_negations: List[str] = []
    matched_p0: List[str] = []
    non_negated_clauses: List[str] = []

    for clause in clauses:
        clause_negated = False
        for label, neg_pat in NEGATION_PATTERNS:
            if neg_pat.search(clause):
                clause_negated = True
                if label not in matched_negations:
                    matched_negations.append(label)
        if not clause_negated:
            non_negated_clauses.append(clause)

    # Only scan non-negated clauses for P0 life-safety keywords.
    for clause in non_negated_clauses:
        for kw_label, kw_pat in P0_KEYWORDS:
            if kw_pat.search(clause) and kw_label not in matched_p0:
                matched_p0.append(kw_label)

    normalized_region, has_location = _normalize_region(text)
    normalized_need, has_need = _normalize_need(text)
    min_people, max_people, has_headcount = _extract_headcount(text)

    completeness_score = round((int(has_location) + int(has_need) + int(has_headcount)) / 3.0, 2)
    is_incomplete = (not has_location) or (not has_need) or (completeness_score < 0.67)

    if matched_p0:
        urgency_level: UrgencyLevel = "P0_CRITICAL"
    elif any(p.search(text) for p in P1_KEYWORDS) or max_people >= 30:
        urgency_level = "P1_HIGH"
    else:
        urgency_level = "P2_STANDARD"

    return GateResult(
        urgency_level=urgency_level,
        normalized_region=normalized_region,
        normalized_need=normalized_need,
        min_people=min_people,
        max_people=max_people,
        completeness_score=completeness_score,
        has_location=has_location,
        has_need=has_need,
        has_headcount=has_headcount,
        negation_detected=len(matched_negations) > 0,
        matched_negations=matched_negations,
        matched_p0_keywords=matched_p0,
        is_incomplete=is_incomplete,
    )
