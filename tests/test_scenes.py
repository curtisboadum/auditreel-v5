# @status: green, exercises auditreel/scenes.py
# @issues: none
# @todo: none

"""scenes.py, the 6-scene plan built from AuditFacts."""

from auditreel import scenes
from auditreel.facts import AuditFacts, CompetitorFacts

DURATIONS = {
    "intro": 10,
    "their_listing": 25,
    "competitor_listing": 20,
    "gap": 18,
    "website": 25,
    "cta": 22,
}


def _facts(**over):
    base = dict(
        entity_id="lead1",
        name="Example Dry Roofing",
        trade="roofing",
        city="Tampa",
        state="FL",
        rating=4.5,
        review_count=201,
        website="https://staydryfl.example",
        website_status="DEAD",
        maps_url="https://www.google.com/maps/search/?api=1&query=Stay+Dry",
        flaw="the website link doesn't work anymore",
        flaw_confidence="high",
        best_review={"stars": 5, "text": "Great job on my roof", "author": None},
        owner_name=None,
        owner_verified=False,
        score=82,
        competitor=CompetitorFacts(
            entity_id="comp1",
            name="Sample Peak Roofing",
            review_count=1892,
            rating=4.8,
            maps_url="https://www.google.com/maps/search/?api=1&query=Sample Peak",
        ),
    )
    base.update(over)
    return AuditFacts(**base)


def test_six_scenes_in_order():
    plan = scenes.build_scenes(_facts(), DURATIONS)
    assert [s.key for s in plan] == [
        "intro",
        "their_listing",
        "competitor_listing",
        "gap",
        "website",
        "cta",
    ]


def test_scene_kinds_and_durations():
    plan = {s.key: s for s in scenes.build_scenes(_facts(), DURATIONS)}
    assert plan["intro"].kind == "card"
    assert plan["gap"].kind == "card"
    assert plan["cta"].kind == "card"
    assert plan["their_listing"].kind == "record"
    assert plan["competitor_listing"].kind == "record"
    assert plan["website"].kind == "record"
    assert plan["their_listing"].target_seconds == 25
    assert plan["cta"].target_seconds == 22


def test_record_scene_urls_come_from_facts():
    plan = {s.key: s for s in scenes.build_scenes(_facts(), DURATIONS)}
    assert plan["their_listing"].url == _facts().maps_url
    assert plan["competitor_listing"].url == _facts().competitor.maps_url


def test_website_scene_uses_site_when_present():
    plan = {s.key: s for s in scenes.build_scenes(_facts(), DURATIONS)}
    assert plan["website"].url == "https://staydryfl.example"
    assert plan["website"].no_site is False


def test_no_site_records_lead_listing_action_row_not_serp():
    f = _facts(website=None, website_status="NONE")
    plan = {s.key: s for s in scenes.build_scenes(f, DURATIONS)}
    assert plan["website"].no_site is True
    # No SERP (it CAPTCHAs): record the lead's own Maps listing, zoomed to the
    # action row that lacks a Website button.
    assert "google.com/search" not in plan["website"].url
    assert plan["website"].url == f.maps_url
    assert plan["website"].focus == scenes._ACTION_ROW_FOCUS


def test_record_scenes_carry_zoom_focus_and_target():
    plan = {s.key: s for s in scenes.build_scenes(_facts(), DURATIONS)}
    assert plan["their_listing"].focus == scenes._LISTING_FOCUS
    assert plan["their_listing"].zoom_target == 1.9
    assert plan["website"].focus == scenes._SITE_FOCUS  # live site


def test_card_scenes_name_a_template():
    plan = {s.key: s for s in scenes.build_scenes(_facts(), DURATIONS)}
    assert plan["intro"].card == "intro"
    assert plan["gap"].card == "gap"
    assert plan["cta"].card == "cta"
    assert plan["their_listing"].card is None
