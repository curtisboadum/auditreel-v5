# @status: green, exercises auditreel/facts.py
# @issues: none
# @todo: none

"""facts.py, leads.db row -> AuditFacts."""

import pytest

from auditreel import facts


def _lead(**over):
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
        google_profile_url="https://maps.google.com/?q=stay+dry",
        flaw="the website link doesn't work anymore",
        flaw_confidence="high",
        best_review={"author": None, "stars": 5, "text": "Great job on my roof"},
        qualified=True,
        score=82,
    )
    base.update(over)
    return base


def _competitor(**over):
    base = dict(
        entity_id="comp1",
        name="Sample Peak Roofing",
        trade="roofing",
        city="Tampa",
        state="FL",
        rating=4.8,
        review_count=1892,
        website="https://westfallroofing.example",
        website_status="OK",
        google_profile_url="https://maps.google.com/?q=westfall",
    )
    base.update(over)
    return base


def test_loads_core_fields(leads_db):
    path, seed = leads_db
    seed(_lead(), _competitor())
    f = facts.load_facts(path, "lead1")
    assert f.name == "Example Dry Roofing"
    assert f.trade == "roofing"
    assert f.city == "Tampa"
    assert f.state == "FL"
    assert f.review_count == 201
    assert f.rating == 4.5
    assert f.website_status == "DEAD"
    assert f.has_website is True
    assert f.flaw == "the website link doesn't work anymore"
    assert f.flaw_confidence == "high"


def test_auto_picks_highest_review_competitor_same_trade_metro(leads_db):
    path, seed = leads_db
    seed(
        _lead(),
        _competitor(entity_id="c_small", name="Small Roofer", review_count=50),
        _competitor(entity_id="c_big", name="Sample Peak Roofing", review_count=1892),
        # Different trade, must be ignored.
        _competitor(entity_id="c_hvac", name="Big HVAC", trade="hvac", review_count=9999),
        # Different metro, must be ignored.
        _competitor(entity_id="c_miami", name="Miami Roof", city="Miami", review_count=9999),
    )
    f = facts.load_facts(path, "lead1")
    assert f.competitor.name == "Sample Peak Roofing"
    assert f.competitor.review_count == 1892


def test_gap_ratio_computed(leads_db):
    path, seed = leads_db
    seed(_lead(review_count=201), _competitor(review_count=1892))
    f = facts.load_facts(path, "lead1")
    assert round(f.gap_ratio, 1) == 9.4


def test_explicit_competitor_id_overrides_autopick(leads_db):
    path, seed = leads_db
    seed(
        _lead(),
        _competitor(entity_id="c_big", name="Auto Pick", review_count=1892),
        _competitor(entity_id="c_chosen", name="Chosen Co", review_count=800),
    )
    f = facts.load_facts(path, "lead1", competitor_id="c_chosen")
    assert f.competitor.name == "Chosen Co"


def test_maps_url_falls_back_to_constructed_search(leads_db):
    path, seed = leads_db
    seed(_lead(google_profile_url=None, source_url=None), _competitor())
    f = facts.load_facts(path, "lead1")
    assert "google.com/maps/search" in f.maps_url
    assert "Example+Dry+Roofing" in f.maps_url


def test_refuses_when_required_field_missing(leads_db):
    path, seed = leads_db
    seed(_lead(review_count=None), _competitor())
    with pytest.raises(facts.MissingFactError):
        facts.load_facts(path, "lead1")


def test_capture_facts_allow_missing_stored_reviews_but_require_contact_provenance(leads_db):
    path, seed = leads_db
    seed(_lead(
        review_count=None, phone="8135550199", source_url="https://registry.example/lead1",
        owner_name="Jordan Smith", owner_verified=True,
    ))
    capture = facts.load_capture_facts(path, "lead1")
    assert capture.name == "Example Dry Roofing"
    assert capture.phone == "8135550199"
    assert capture.source_url == "https://registry.example/lead1"
    assert capture.owner_verified is True


def test_refuses_when_no_competitor_found(leads_db):
    path, seed = leads_db
    seed(_lead())  # no competitor seeded
    with pytest.raises(facts.MissingFactError):
        facts.load_facts(path, "lead1")


def test_refuses_when_gap_below_threshold(leads_db):
    # The best same-trade/metro competitor is under 2x the lead: no video thesis.
    path, seed = leads_db
    seed(_lead(review_count=201), _competitor(review_count=300))
    with pytest.raises(facts.NotVideoReadyError):
        facts.load_facts(path, "lead1")


def test_market_leader_is_not_video_ready(leads_db):
    # The lead already dominates, a gap video would be thesis-backwards.
    path, seed = leads_db
    seed(_lead(review_count=2000), _competitor(review_count=1892))
    with pytest.raises(facts.NotVideoReadyError):
        facts.load_facts(path, "lead1")


def test_min_gap_ratio_is_configurable(leads_db):
    path, seed = leads_db
    seed(_lead(review_count=201), _competitor(review_count=300))
    f = facts.load_facts(path, "lead1", min_gap_ratio=1.2)  # 300 >= 1.2*201
    assert f.competitor.review_count == 300


def test_dnc_flagged_competitor_is_skipped(leads_db):
    # A higher-review candidate flagged do-not-call must not be featured on camera;
    # the next-highest clean competitor is used instead.
    path, seed = leads_db
    seed(
        _lead(),
        _competitor(entity_id="c_dnc", name="DNC Roofer", review_count=1900,
                    disqualify_reasons=["dnc"]),
        _competitor(entity_id="c_clean", name="Clean Roofer", review_count=1892),
    )
    f = facts.load_facts(path, "lead1")
    assert f.competitor.name == "Clean Roofer"


def test_refuses_unknown_entity(leads_db):
    path, seed = leads_db
    seed(_lead(), _competitor())
    with pytest.raises(KeyError):
        facts.load_facts(path, "nope")
