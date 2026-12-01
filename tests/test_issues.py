"""Evidence-backed issue selection and customer-perspective narration."""

import dataclasses

from datetime import datetime, timezone

import pytest

from auditreel.evidence import build_evidence_bundle
from auditreel.issues import build_customer_narrative, select_issues, validate_claims
from auditreel.maps_first import CONTRACT as MAPS_FIRST_CONTRACT


def _bundle(website_state="missing_link", target_reviews=20, competitor_reviews=240,
            website_findings=None):
    now = datetime.now(timezone.utc).isoformat()
    return build_evidence_bundle({
        "query": "plumber Austin TX",
        "captured_at": now,
        "source_url": "https://www.google.com/maps/search/plumber+Austin+TX",
        "screenshot": "/tmp/search.png",
        "website_findings": website_findings or [],
        "results": [
            {"name": "Clear Pipe", "rank": 1, "rating": 4.9,
             "review_count": competitor_reviews, "above_fold": True,
             "website_state": "linked", "website_url": "https://clear.example",
             "profile_url": "https://maps.google.com/clear",
             "bbox": {"x": 20, "y": 180, "width": 600, "height": 190}},
            {"name": "Honest Plumbing", "rank": 8, "rating": 4.5,
             "review_count": target_reviews, "above_fold": False,
             "website_state": website_state, "profile_url": "https://maps.google.com/honest",
             "bbox": {"x": 20, "y": 500, "width": 600, "height": 190}},
        ],
    }, "Honest Plumbing")


def test_selects_mandatory_visibility_and_at_most_three_verified_issues():
    issues = select_issues(_bundle())
    assert issues[0].issue_type == "search_visibility"
    assert {i.issue_type for i in issues} == {
        "search_visibility", "website_friction", "review_gap"
    }
    assert len(issues) <= 3
    assert all(i.evidence_ids for i in issues)


def test_unknown_website_state_never_creates_website_claim():
    issues = select_issues(_bundle(website_state="unknown"))
    assert "website_friction" not in {i.issue_type for i in issues}


def test_linked_website_is_blocked_from_the_v1_script_even_with_a_bounded_finding():
    bundle = _bundle(website_state="linked", website_findings=[{
        "finding_id": "website.primary_cta",
        "kind": "blocking_overlay",
        "severity": 9,
        "description": "A consent overlay blocks the primary service action on mobile.",
        "source_url": "https://honest.example",
        "bbox": {"x": 900, "y": 120, "width": 440, "height": 160},
    }])
    with pytest.raises(ValueError, match="missing_link"):
        build_customer_narrative(
            bundle, select_issues(bundle), "https://cal.com/flowaudit/audit"
        )


def test_each_narration_sentence_has_provenance_and_contrarian_reply_cta():
    bundle = _bundle()
    narrative = build_customer_narrative(
        bundle, select_issues(bundle), "https://cal.com/flowaudit/audit"
    )
    sentences = [sentence for beat in narrative for sentence in beat.sentences]
    assert sentences
    assert all(sentence.evidence_ids for sentence in sentences)
    assert "show me" in narrative[-1].on_screen_text.lower()
    cta = narrative[-1].spoken_text.lower()
    assert "don't take my word for it" in cta
    assert "run this exact search yourself" in cta
    assert "leave it alone" in cta
    assert 'reply "show me"' in cta
    assert "first version i'd test" in cta
    assert "rating, a website button" not in " ".join(
        beat.spoken_text.lower() for beat in narrative
    )
    assert validate_claims(narrative, bundle) == []


def test_campaign_narration_is_six_beats_125_to_145_words_with_full_locations():
    bundle = _bundle()
    narrative = build_customer_narrative(
        bundle, select_issues(bundle), "https://cal.com/flowaudit/audit"
    )
    text = " ".join(beat.spoken_text for beat in narrative)
    assert [beat.key for beat in narrative] == [
        "typed_search", "local_results", "rank_reveal",
        "evidence_proof", "first_test", "cta",
    ]
    assert 125 <= len(text.split()) <= 145
    assert "Austin, Texas" in text
    assert " Austin TX" not in text
    assert text.endswith(
        "Don't take my word for it. Run this exact search yourself. "
        "If it looks fine, leave it alone. "
        "If not, reply \"show me\" and I'll send the first version I'd test."
    )


def test_claim_guard_bans_speculation_guarantees_and_fabricated_loss():
    bundle = _bundle()
    narrative = build_customer_narrative(
        bundle, select_issues(bundle), "https://cal.com/flowaudit/audit"
    )
    first = narrative[0].sentences[0]
    poisoned = first.__class__(
        "Google guarantees you will lose $10,000 because you probably have terrible social media.",
        first.evidence_ids,
    )
    narrative[0] = narrative[0].__class__(
        key=narrative[0].key,
        sentences=(poisoned, *narrative[0].sentences[1:]),
        evidence_ids=narrative[0].evidence_ids,
        on_screen_text=narrative[0].on_screen_text,
        focus_evidence_id=narrative[0].focus_evidence_id,
    )
    errors = validate_claims(narrative, bundle)
    assert any("banned" in error for error in errors)


def test_copy_describes_observation_not_ranking_causation():
    bundle = _bundle()
    text = " ".join(
        beat.spoken_text for beat in build_customer_narrative(
            bundle, select_issues(bundle), "https://cal.com/flowaudit/audit"
        )
    ).lower()
    assert "google leans" not in text
    assert "because you don't have a website" not in text
    assert "i typed" in text
    assert "first screen" in text


def test_maps_first_copy_names_maps_and_never_claims_a_search_transition():
    bundle = dataclasses.replace(_bundle(), capture_entrypoint="google_maps_direct")
    narrative = build_customer_narrative(
        bundle, select_issues(bundle), "https://cal.com/flowaudit/audit",
        contract=MAPS_FIRST_CONTRACT,
    )
    text = " ".join(beat.spoken_text for beat in narrative)
    assert [beat.key for beat in narrative] == [
        "typed_search", "local_results", "rank_reveal",
        "evidence_proof", "first_test", "cta",
    ]
    assert "into Google Maps in this fresh, signed-out Chrome session" in text
    assert "nearby customer might" not in text
    assert "initial Maps results" in text
    assert "Then I opened Maps" not in text
    assert "Google Search" not in text
    assert "Run this exact search in Google Maps yourself" in text
    assert 125 <= len(text.split()) <= 145
    assert validate_claims(narrative, bundle) == []


def test_prospect_name_with_terminal_period_never_creates_double_punctuation():
    bundle = _bundle()
    bundle = dataclasses.replace(
        bundle,
        target=dataclasses.replace(bundle.target, name="Honest Plumbing Inc."),
    )
    text = build_customer_narrative(
        bundle, select_issues(bundle), "https://cal.com/flowaudit/audit"
    )[0].spoken_text
    assert "Inc.." not in text
