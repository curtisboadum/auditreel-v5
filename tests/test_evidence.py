"""Evidence preflight parsing and fail-closed eligibility."""

from datetime import datetime, timezone

import pytest

from auditreel.evidence import (
    EvidenceBlockedError,
    build_evidence_bundle,
    qualify_hero_prospect,
)


def _payload(**overrides):
    payload = {
        "query": "roofing Tampa FL",
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "source_url": "https://www.google.com/maps/search/roofing+Tampa+FL",
        "screenshot": "/tmp/maps.png",
        "results": [
            {
                "name": "Tampa Roof Repair",
                "rank": 1,
                "rating": 4.8,
                "review_count": 542,
                "above_fold": True,
                "sponsored": True,
                "profile_url": "https://maps.google.com/competitor",
                "website_state": "linked",
                "website_url": "https://tamparoofrepair.example",
                "photo_count": 92,
                "bbox": {"x": 31, "y": 210, "width": 590, "height": 182},
            },
            {
                "name": "Example Dry Roofing of Tampa Bay",
                "rank": 8,
                "rating": 4.5,
                "review_count": 201,
                "above_fold": False,
                "profile_url": "https://maps.google.com/stay-dry",
                "website_state": "linked",
                "website_url": "https://staydryfl.example",
                "photo_count": 23,
                "owner_response_samples": ["Thank you for trusting our team."],
                "bbox": {"x": 31, "y": 476, "width": 590, "height": 182},
            },
        ],
    }
    payload.update(overrides)
    return payload


def test_builds_ordered_signed_out_evidence_and_exact_target_rank():
    bundle = build_evidence_bundle(_payload(), "Example Dry Roofing")

    assert bundle.query == "roofing Tampa FL"
    assert bundle.signed_out is True
    assert [r.rank for r in bundle.visible_results] == [1, 8]
    assert bundle.target_rank == 8
    assert bundle.results_before_target == 7
    assert bundle.sponsored_before_target == 1
    assert bundle.provenance["search.sponsored_before_target"].value == 1
    assert bundle.target.name == "Example Dry Roofing of Tampa Bay"
    assert bundle.competitor.name == "Tampa Roof Repair"
    assert bundle.target.bbox.width == 590
    assert bundle.provenance["target.rank"].value == 8


def test_competitor_is_highest_ranking_result_above_target_not_review_maximum():
    payload = _payload()
    payload["results"].insert(1, {
        "name": "Prime Roofing",
        "rank": 2,
        "rating": 4.9,
        "review_count": 120,
        "above_fold": True,
        "profile_url": "https://maps.google.com/prime",
        "website_state": "linked",
        "website_url": "https://prime.example",
        "bbox": {"x": 31, "y": 404, "width": 590, "height": 182},
    })
    payload["results"][0]["review_count"] = 99

    bundle = build_evidence_bundle(payload, "Example Dry Roofing")
    assert bundle.competitor.name == "Tampa Roof Repair"
    assert bundle.competitor.rank == 1


def test_capture_can_pin_the_verified_gap_competitor_selected_during_preflight():
    payload = _payload()
    payload["results"].insert(1, {
        "name": "Prime Roofing",
        "rank": 2,
        "rating": 4.9,
        "review_count": 700,
        "above_fold": True,
        "profile_url": "https://maps.google.com/prime",
        "website_state": "linked",
        "website_url": "https://prime.example",
        "bbox": {"x": 31, "y": 404, "width": 590, "height": 182},
    })
    payload["competitor_name"] = "Prime Roofing"

    bundle = build_evidence_bundle(payload, "Example Dry Roofing")

    assert bundle.competitor.name == "Prime Roofing"
    assert bundle.competitor.rank == 2


@pytest.mark.parametrize("blocked", ["captcha", "consent", "unusual_traffic"])
def test_blocked_search_never_falls_back_to_invented_evidence(blocked):
    with pytest.raises(EvidenceBlockedError, match=blocked):
        build_evidence_bundle(_payload(blocked=blocked), "Example Dry Roofing")


def test_missing_target_blocks_video():
    payload = _payload(results=_payload()["results"][:1])
    with pytest.raises(EvidenceBlockedError, match="target.*not found"):
        build_evidence_bundle(payload, "Example Dry Roofing")


def test_unknown_website_and_social_states_are_preserved_not_guessed():
    payload = _payload()
    payload["results"][1]["website_state"] = "unknown"
    payload["results"][1]["social_states"] = {"facebook": "unknown"}
    bundle = build_evidence_bundle(payload, "Example Dry Roofing")

    assert bundle.target.website_state == "unknown"
    assert bundle.target.social_states == {"facebook": "unknown"}


def test_stale_capture_blocks_video():
    with pytest.raises(EvidenceBlockedError, match="stale"):
        build_evidence_bundle(
            _payload(captured_at="2020-01-01T00:00:00+00:00"),
            "Example Dry Roofing",
            max_age_hours=24,
        )


def test_hero_qualification_requires_review_gap_missing_website_and_source_rights():
    payload = _payload(
        source_rights={
            "lead_source": "licensed_registry",
            "visual_capture": "attributed_one_off",
            "bulk_maps_extraction": False,
        },
        decision_maker={
            "name": "Jordan Smith",
            "role": "Owner",
            "confidence": 0.91,
            "source_url": "https://registry.example/lead",
        },
    )
    payload["results"][0]["sponsored"] = False
    payload["results"][1]["website_state"] = "missing_link"
    payload["results"][1]["website_url"] = None
    bundle = build_evidence_bundle(payload, "Example Dry Roofing")

    result = qualify_hero_prospect(bundle)

    assert result.eligible is True
    assert result.review_gap == 341
    assert result.review_ratio >= 2
    assert result.decision_maker_mode == "named"
    assert bundle.source_rights.lead_source == "licensed_registry"
    assert bundle.target.website_state == "missing_link"


def test_hero_qualification_fails_closed_when_any_required_gate_is_unverified():
    payload = _payload(
        source_rights={
            "lead_source": "google_maps_bulk_scrape",
            "visual_capture": "unattributed",
            "bulk_maps_extraction": True,
        },
        decision_maker={"name": "Guess", "role": "Owner", "confidence": 0.4},
        website_findings=[],
    )
    payload["results"][1]["rating"] = 4.0
    payload["results"][1]["review_count"] = 10
    bundle = build_evidence_bundle(payload, "Example Dry Roofing")

    result = qualify_hero_prospect(bundle)

    assert result.eligible is False
    assert result.decision_maker_mode == "role_only"
    assert {"rating_below_4.2", "review_count_below_20", "missing_website_required",
            "source_rights_unverified"}.issubset(set(result.reasons))
