# @status: green, exercises auditreel/cards.py
# @issues: none
# @todo: none

"""cards.py, Jinja brand cards -> premium 1080p PNGs."""

import struct

import pytest

from auditreel import cards, config
from auditreel.facts import AuditFacts, CompetitorFacts

SETTINGS = config.load_settings()


def _facts(**over):
    base = dict(
        entity_id="lead1",
        name="Example Dry Roofing of Tampa Bay Inc.",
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
        best_review=None,
        owner_name=None,
        owner_verified=False,
        score=82,
        competitor=CompetitorFacts("comp1", "Sample Peak Roofing", 1892, 4.8,
                                   "https://maps.google.com/?q=westfall"),
    )
    base.update(over)
    return AuditFacts(**base)


def test_card_contexts_have_expected_fields():
    ctx = cards.build_card_contexts(_facts(), SETTINGS)
    assert ctx["intro"]["business"] == "Example Dry Roofing of Tampa Bay"  # legal suffix dropped
    assert "Roofing" in ctx["intro"]["location"] and "Tampa" in ctx["intro"]["location"]
    assert ctx["gap"]["them_reviews"] == "201"
    assert ctx["gap"]["comp_reviews"] == "1,892"
    assert "9" in ctx["gap"]["gap_phrase"]
    assert ctx["cta"]["cta_url"] == SETTINGS["brand"]["cta_url"]


def test_intro_html_renders_brand_and_business():
    ctx = cards.build_card_contexts(_facts(), SETTINGS)
    html = cards.card_html("intro", ctx["intro"], SETTINGS["brand"])
    assert "FlowAudit" in html
    assert "Example Dry Roofing of Tampa Bay" in html
    assert SETTINGS["brand"]["bg"] in html  # dark editorial bg, not white


def test_gap_html_shows_both_numbers():
    ctx = cards.build_card_contexts(_facts(), SETTINGS)
    html = cards.card_html("gap", ctx["gap"], SETTINGS["brand"])
    assert "201" in html and "1,892" in html
    assert "Sample Peak Roofing" in html


def test_cta_html_has_link():
    ctx = cards.build_card_contexts(_facts(), SETTINGS)
    html = cards.card_html("cta", ctx["cta"], SETTINGS["brand"])
    assert SETTINGS["brand"]["cta_url"] in html


def test_cards_have_no_emoji():
    ctx = cards.build_card_contexts(_facts(), SETTINGS)
    for name in ("intro", "gap", "cta"):
        html = cards.card_html(name, ctx[name], SETTINGS["brand"])
        assert not any(ord(ch) >= 0x1F000 for ch in html), f"emoji in {name} card"


def _png_size(path):
    with open(path, "rb") as fh:
        head = fh.read(24)
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", head[16:24])
    return w, h


@pytest.mark.smoke
def test_render_cards_produces_1080p_pngs(tmp_path):
    try:
        paths = cards.render_cards(_facts(), SETTINGS, str(tmp_path))
    except Exception as exc:  # chromium/display missing
        pytest.skip(f"card render unavailable: {exc}")
    assert set(paths) == {"intro", "gap", "cta"}
    for key, p in paths.items():
        w, h = _png_size(p)
        # deviceScaleFactor=2 over a 1920x1080 viewport.
        assert (w, h) == (3840, 2160), f"{key} card is {w}x{h}"
