# @status: green, exercises auditreel/script_gen.py
# @issues: none
# @todo: none

"""script_gen.py, narration text per scene, porting scriptgen hedging rules."""

from auditreel import script_gen
from auditreel.facts import AuditFacts, CompetitorFacts

SENDER = {"sender_name": "Curtis", "company": "FlowAudit"}

SCENE_KEYS = ["intro", "their_listing", "competitor_listing", "gap", "website", "cta"]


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
        maps_url="https://maps.google.com/?q=stay+dry",
        flaw="the website link doesn't work anymore",
        flaw_confidence="high",
        best_review={"stars": 5, "text": "They did a great job on my roof", "author": None},
        owner_name=None,
        owner_verified=False,
        score=82,
        competitor=CompetitorFacts(
            entity_id="comp1",
            name="Sample Peak Roofing",
            review_count=1892,
            rating=4.8,
            maps_url="https://maps.google.com/?q=westfall",
        ),
    )
    base.update(over)
    return AuditFacts(**base)


def _full_text(script):
    return " ".join(script[k] for k in SCENE_KEYS).lower()


def test_all_six_scenes_present_and_nonempty():
    script = script_gen.build_narration(_facts(), SENDER)
    assert list(script.keys()) == SCENE_KEYS
    for text in script.values():
        assert text.strip()


def test_uses_business_name_and_direct_address():
    script = script_gen.build_narration(_facts(), SENDER)
    text = _full_text(script)
    assert "example dry roofing" in text
    assert "you" in text or "your" in text


def test_never_states_unverified_owner_name():
    # An owner name is present but unverified, it must NOT appear in narration.
    script = script_gen.build_narration(_facts(owner_name="Bob Smith", owner_verified=False), SENDER)
    assert "bob" not in _full_text(script)


def test_verified_owner_first_name_may_be_greeted():
    script = script_gen.build_narration(_facts(owner_name="Bob Smith", owner_verified=True), SENDER)
    assert "bob" in script["intro"].lower()


def test_both_review_counts_appear():
    text = _full_text(script_gen.build_narration(_facts(), SENDER))
    assert "201" in text
    assert "1,892" in text or "1892" in text


def test_best_review_used_as_compliment_hook():
    text = _full_text(script_gen.build_narration(_facts(), SENDER))
    # A fragment of the customer's words should carry into the compliment.
    assert "great job" in text


def test_no_best_review_still_produces_compliment_without_crashing():
    script = script_gen.build_narration(_facts(best_review=None), SENDER)
    text = _full_text(script)
    # Falls back to a trade/city compliment.
    assert "roofing" in text or "tampa" in text
    assert script["their_listing"].strip()


def test_confirmed_dead_site_is_hedged_not_asserted():
    # Only a probe-confirmed-dead site (website_live is False) claims "doesn't
    # load", and even then it's framed as an observation.
    script = script_gen.build_narration(_facts(website_live=False), SENDER)
    website = script["website"].lower()
    assert "doesn't load" in website
    assert any(h in website for h in ("when i", "i clicked", "i looked", "i checked"))


def test_uncertain_site_makes_no_load_claim():
    # Default facts leave website_live=None (unprobed / uncertain): no dead claim,
    # no "loads fine" claim, just the verified review gap.
    script = script_gen.build_narration(_facts(), SENDER)
    website = script["website"].lower()
    assert "doesn't load" not in website
    assert "dead end" not in website
    assert "loads just fine" not in website
    assert "review" in website


def test_rating_none_never_says_great_stars():
    text = script_gen.build_narration(_facts(rating=None), SENDER)["their_listing"].lower()
    assert "great stars" not in text
    assert "stars" not in text  # the star clause is dropped entirely


def test_rating_present_spoken_with_its_number():
    text = script_gen.build_narration(_facts(rating=4.5), SENDER)["their_listing"]
    assert "4.5 stars" in text


def test_sender_name_and_company_are_spoken():
    script = script_gen.build_narration(_facts(), SENDER)
    assert "curtis" in script["intro"].lower()
    assert "flowaudit" in script["cta"].lower()


def test_narration_has_no_em_dashes():
    for text in script_gen.build_narration(_facts(), SENDER).values():
        assert "—" not in text


def test_live_site_never_claims_dead_even_if_stored_flaw_says_so():
    # Stored audit says the site is dead (high confidence), but a render-time
    # probe found it live, the narration must NOT claim it doesn't load.
    script = script_gen.build_narration(_facts(website_live=True), SENDER)
    website = script["website"].lower()
    assert "doesn't load" not in website
    assert "dead end" not in website
    assert "loads just fine" in website


def test_no_site_uses_generic_flaw_not_broken_link_claim():
    script = script_gen.build_narration(
        _facts(website=None, website_status="NONE", flaw="I couldn't find a website at all"), SENDER
    )
    website = script["website"].lower()
    assert "couldn't find" in website or "no website" in website or "isn't a website" in website


def test_low_confidence_flaw_falls_back_to_generic():
    script = script_gen.build_narration(
        _facts(flaw="your h1 tag is wrong", flaw_confidence="low"), SENDER
    )
    assert "h1 tag" not in _full_text(script)


def test_no_hype_words():
    text = _full_text(script_gen.build_narration(_facts(), SENDER))
    banned = [
        "amazing", "incredible", "revolutionary", "game-changer", "game changer",
        "skyrocket", "unlock", "supercharge", "cutting-edge", "world-class",
        "guarantee", "guaranteed", "10x", "explode",
    ]
    for word in banned:
        assert word not in text, f"hype word leaked: {word}"


def test_word_budget_lands_in_speakable_range():
    script = script_gen.build_narration(_facts(), SENDER)
    words = sum(len(t.split()) for t in script.values())
    # ~2.4-2.6 words/sec speaking rate -> 90-150s wants roughly 220-380 words.
    assert 210 <= words <= 390, f"word count {words} outside speakable budget"
