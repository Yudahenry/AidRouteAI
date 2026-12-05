import pytest

from app.pipeline.gate import classify

NEGATION_CASES = [
    "No one is trapped, we need water for 40 people.",
    "Nobody trapped after the tremor, residents need tents.",
    "None are injured at the shelter, we need food.",
    "The workers are not injured, they need a generator.",
    "No injuries reported, boats damaged.",
    "No casualties, but the road is blocked.",
    "No one trapped in the house, family needs blankets.",
    "Everyone is safe at the mosque, we only need rice.",
    "All were safe after the landslide, send food.",
    "No need for evacuation, water receded.",
    "We don't need rescue, we need power.",
    "We do not need rescue in North District, power is out.",
    "No evacuation needed, shops want cleaning supplies.",
    "The army finished evacuation, need water.",
]


@pytest.mark.parametrize("text", NEGATION_CASES)
def test_negated_emergency_is_never_p0(text):
    result = classify(text)
    assert result.priority != "P0_CRITICAL", (text, result)
    assert result.negation_hits, "negation must be recorded for the trace"


CRITICAL_CASES = [
    "Family of 5 trapped on their roof in Riverside.",
    "Apartment collapsed in Hill Town, voices under rubble.",
    "Grandmother out of insulin since yesterday.",
    "Dialysis patients cannot get treatment.",
    "Man unconscious after falling into floodwater.",
    "Woman bleeding heavily, ambulance cannot reach.",
    "Newborn baby with high fever.",
    "Pregnant woman needs evacuation to hospital.",
    "Kids drowning risk in fast current.",
    "Oxygen tanks running out at the health post.",
    # negation in one clause must not hide the emergency in another
    "No one is injured at the school, but an elderly man is trapped next door.",
]


@pytest.mark.parametrize("text", CRITICAL_CASES)
def test_critical_keyword_is_p0(text):
    assert classify(text).priority == "P0_CRITICAL", text


def test_evacuation_centre_is_a_place_not_an_emergency():
    assert classify("Northern district evacuation centre needs food for 20 people.").priority != "P0_CRITICAL"


@pytest.mark.parametrize("text", [
    "Shelter has no water left, about 30 residents waiting.",
    "Ferry terminal travellers with no food since yesterday.",
    "About 15 injured people at the football field.",
    "Around 300 people in the port gym.",
])
def test_p1_rules(text):
    assert classify(text).priority == "P1_HIGH", text


def test_plain_request_is_p2():
    assert classify("Harbor stall owners need tarps for their goods.").priority == "P2_STANDARD"


def test_location_from_alias_is_normalized():
    assert classify("Flooding at the Harbour docks").location_key == "harbor"
    assert classify("Pasar Lama traders need tarps").location_key == "old_market"
    assert classify("near the big bridge").location_key is None


@pytest.mark.parametrize("text,expected", [
    ("8 to 15 people stranded on a shop roof", (8, 15)),
    ("about 80 residents waiting", (80, 80)),
    ("30 families need shelter", (90, 150)),
    ("dozens of stranded travellers", (24, 60)),
    ("family of 5 trapped", (5, 5)),
    ("water rising fast", (None, None)),
])
def test_people_count_is_a_range(text, expected):
    r = classify(text)
    assert (r.people_min, r.people_max) == expected


def test_needs_are_categorized():
    r = classify("Riverside shelter needs drinking water and food packs, one man bleeding.")
    assert {"water", "food", "medical"} <= set(r.need_categories)


def test_negated_need_is_not_a_need():
    assert "rescue" not in classify("No need for evacuation, families want food in Riverside.").need_categories


def test_incomplete_when_location_or_needs_missing():
    assert classify("We need help here, many families, please send something.").is_incomplete
    assert classify("Hill Town road blocked by debris.").is_incomplete
    assert not classify("Hill Town clinic needs medical kits.").is_incomplete
