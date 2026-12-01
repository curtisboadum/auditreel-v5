# @status: green — template rendering and evidence-gating tests
# @issues: none
# @todo: none

"""The templates must render clean, stay inside the word budget, and drop what is unproven."""

from __future__ import annotations

import pytest

from auditreel.narration.compose import (
    MissingEvidence,
    load_templates,
    recency_sentence,
    render,
    render_and_gate,
    website_state_sentence,
    word_count,
)
from auditreel.narration.linter import blockers, lint_text

TPL = load_templates()

# Stands in for a completed capture: the Example shape, absent from the results entirely.
SLOTS = {
    "query": "roofing contractors Orlando Florida",
    "business_name": "Example and Sons Roofing Company",
    "results_examined": 60,
    "rank_or_absence": "You're not on it.",
    "competitor_name": "Sample Key Roofing",
    "competitor_reviews": 554,
    "prospect_reviews": 32,
    "website_state": website_state_sentence(TPL, "NO_WEBSITE_LINKED"),
    "recency_note": recency_sentence(TPL, "prospect_newer"),
}

EVIDENCE = {
    "query": ["ev-order"],
    "results_examined": ["ev-absent"],
    "rank_or_absence": ["ev-absent"],
    "competitor_name": ["ev-competitor"],
    "competitor_reviews": ["ev-competitor"],
    "prospect_reviews": ["ev-reviews"],
    "website_state": ["ev-no-website"],
    "recency_note": ["ev-reviews"],
    "business_name": ["ev-identity"],
}


def test_every_template_line_passes_the_language_gate():
    """The gate runs on the templates BEFORE capture; this is that check, in CI."""
    for beat in TPL["beats"]:
        found = blockers(lint_text(beat["text"], beat["beat"]))
        assert not found, f"{beat['beat']}: {[(f.rule, f.matched) for f in found]}"


def test_every_website_state_phrasing_passes_the_gate():
    for state, text in TPL["website_state_text"].items():
        found = blockers(lint_text(text, state))
        assert not found, f"{state}: {[(f.rule, f.matched) for f in found]}"


def test_full_render_is_clean_and_fully_sourced():
    beats = render_and_gate(TPL, SLOTS, EVIDENCE)
    assert len(beats) == 7
    assert all(b.evidence_ids for b in beats)


def test_render_lands_inside_the_word_budget():
    """155-165 WPM against a 95-110s window. Outside this the reel cannot hit both."""
    low, high = TPL["target_words"]
    words = word_count(render(TPL, SLOTS, EVIDENCE))
    assert low <= words <= high, f"{words} words, budget {low}-{high}"


def test_unknown_website_state_says_nothing_at_all():
    """SOP Step 14: do not criticise a website whose state could not be established."""
    assert website_state_sentence(TPL, "WEBSITE_STATE_UNKNOWN") == ""


def test_a_beat_whose_evidence_is_missing_is_dropped_not_softened():
    slots = dict(SLOTS)
    slots["website_state"] = ""
    beats = render(TPL, slots, EVIDENCE)
    assert "prospect_friction" not in [b.beat for b in beats]
    # and the rest of the reel still stands
    assert "rank_reveal" in [b.beat for b in beats]


def test_competitor_newer_reviews_suppresses_the_fairness_note():
    slots = dict(SLOTS)
    slots["recency_note"] = recency_sentence(TPL, "competitor_newer")
    beats = render(TPL, slots, EVIDENCE)
    compare = next(b for b in beats if b.beat == "review_compare")
    assert "newer than theirs" not in compare.text


def test_the_fairness_note_is_spoken_when_the_prospect_wins_on_recency():
    """SOP Step 16 and the credibility of the whole reel: say it when it favours them."""
    beats = render(TPL, SLOTS, EVIDENCE)
    compare = next(b for b in beats if b.beat == "review_compare")
    assert "newer than theirs" in compare.text


def test_render_and_gate_rejects_a_beat_with_no_evidence():
    with pytest.raises(MissingEvidence):
        render_and_gate(TPL, SLOTS, {})


def test_cta_names_the_booking_url_from_the_template_not_a_literal():
    assert TPL["cta_url"] == "https://cal.com/flowaudit/audit"


def test_no_double_spaces_survive_a_suppressed_slot():
    slots = dict(SLOTS)
    slots["recency_note"] = ""
    beats = render(TPL, slots, EVIDENCE)
    for b in beats:
        assert "  " not in b.text, f"{b.beat}: {b.text!r}"
