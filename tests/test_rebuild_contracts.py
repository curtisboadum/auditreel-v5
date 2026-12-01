"""Regression contracts for the real-Google, native-voice AuditReel rebuild."""

from dataclasses import replace
import json
from pathlib import Path

import pytest

from auditreel import locations, qa, tts
from auditreel.contracts import AuditCandidate, qualify_candidate
from auditreel.evidence import BoundingBox
from auditreel.manifest import ManifestAction, bind_performance_trace
from auditreel.performance_trace import PerformanceEvent, PerformanceTrace, validate_trace


def test_spoken_locations_expand_every_state_and_county_abbreviation():
    assert locations.expand_spoken_locations("roofing Tampa FL") == \
        "roofing Tampa Florida"
    assert locations.expand_spoken_locations("Hillsborough Co., FL") == \
        "Hillsborough County, Florida"
    assert locations.expand_spoken_locations("Washington, DC") == \
        "Washington, District of Columbia"
    assert locations.find_spoken_location_abbreviations("Tampa, FL") == ["FL"]
    assert locations.find_spoken_location_abbreviations("Tampa, Florida") == []


@pytest.mark.parametrize("code,name", sorted(locations.STATE_NAMES.items()))
def test_every_postal_state_token_is_expanded_before_tts(code, name):
    spoken = locations.expand_spoken_locations(f"Exampleville, {code}")
    assert spoken == f"Exampleville, {name}"
    assert locations.find_spoken_location_abbreviations(spoken) == []


def _candidate(**overrides):
    values = dict(
        entity_id="lead-1",
        name="Honest Roofing",
        place_id="place-1",
        query="roofing Tampa Florida",
        city="Tampa",
        state_code="FL",
        state_name="Florida",
        county_name="Hillsborough County",
        phone="+18135550199",
        formatted_address="10 Main Street, Tampa, Florida 33602",
        profile_url="https://www.google.com/maps/place/?q=place_id:place-1",
        target_rank=8,
        above_fold_count=5,
        rating=4.6,
        review_count=42,
        competitor_name="Proof Roofing",
        competitor_rank=2,
        competitor_review_count=160,
        competitor_sponsored=False,
        website_state="missing_link",
        decision_maker_source="https://registry.example/lead-1",
        website_findings=(),
        decision_maker_role="Owner or general manager",
    )
    values.update(overrides)
    return AuditCandidate(**values)


def test_candidate_v3_requires_low_visibility_review_gap_contact_and_objective_website_lane():
    decision = qualify_candidate(_candidate())
    assert decision.eligible is True
    assert decision.website_lane == "missing_website"

    above_fold = qualify_candidate(_candidate(target_rank=5))
    assert "target_above_fold" in above_fold.reasons

    weak_gap = qualify_candidate(_candidate(competitor_review_count=80))
    assert "review_ratio_below_2" in weak_gap.reasons

    no_phone = qualify_candidate(_candidate(phone=None))
    assert "contact_phone_missing" in no_phone.reasons

    soft_site = qualify_candidate(_candidate(
        website_state="linked",
        website_findings=({
            "kind": "competing_primary_actions",
            "severity": 7,
            "objective": False,
            "bbox": {"x": 1, "y": 2, "width": 3, "height": 4},
        },),
    ))
    assert "missing_website_required" in soft_site.reasons


def test_severe_site_lane_is_reserved_for_a_future_cohort():
    decision = qualify_candidate(_candidate(
        website_state="linked",
        website_findings=({
            "kind": "broken_primary_action",
            "severity": 9,
            "objective": True,
            "selector": "a[data-quote]",
            "expected_text": "Request a quote",
            "bbox": {"x": 900, "y": 120, "width": 250, "height": 70},
        },),
    ))
    assert decision.eligible is False
    assert decision.website_lane is None
    assert "missing_website_required" in decision.reasons


def test_missing_website_lane_has_an_integration_fixture():
    lane = json.loads((Path(__file__).parent / "fixtures/lanes/missing_website.json").read_text())
    decision = qualify_candidate(_candidate(**lane))
    assert decision.eligible is True


def test_fish_take_selection_requires_native_50_to_58_second_human_cadence():
    selected = tts.select_best_voice_take([
        {"take_id": "A", "timestamp_complete": True, "duration_seconds": 55,
         "words_per_minute": 160, "sentence_pause_ms": [280, 420],
         "max_silence_ms": 620, "pause_variability_ms": 110},
        {"take_id": "B", "timestamp_complete": True, "duration_seconds": 70,
         "words_per_minute": 140, "sentence_pause_ms": [300],
         "max_silence_ms": 500, "pause_variability_ms": 100},
    ])
    assert selected["take_id"] == "A"

    with pytest.raises(RuntimeError, match="native Fish take"):
        tts.select_best_voice_take([{
            "take_id": "A", "timestamp_complete": True, "duration_seconds": 55,
            "words_per_minute": 160, "sentence_pause_ms": [0],
            "max_silence_ms": 620, "pause_variability_ms": 90,
        }])


def test_runtime_trace_is_the_only_source_of_overlay_geometry():
    action = ManifestAction(
        action_id="rank-target",
        action_type="spotlight",
        start_seconds=4.0,
        end_seconds=5.0,
        target_evidence_id="target.review_count",
        anchor_phrase="42 reviews",
        anchor_seconds=4.12,
        beat_key="rank_reveal",
        value={},
        target_box=None,
        expected_text="42 reviews",
        target_role="review_count",
    )
    trace = PerformanceTrace(events=(PerformanceEvent(
        action_id="rank-target",
        timestamp_seconds=4.01,
        url="https://www.google.com/maps/search/roofing+Tampa+Florida",
        expected_text="42 reviews",
        observed_text="4.6 stars 42 reviews",
        target_role="review_count",
        selector="[aria-label*='42 reviews']",
        bbox=BoundingBox(800, 230, 180, 38),
        container_bbox=BoundingBox(800, 230, 180, 38),
        scroll_x=0,
        scroll_y=920,
        screenshot_sha256="a" * 64,
    ),))
    assert validate_trace(trace, (action,)) == []
    bound = bind_performance_trace((action,), trace)
    assert bound[0].target_box == BoundingBox(800, 230, 180, 38)
    assert bound[0].runtime_trace_bound is True

    missing = replace(trace, events=())
    assert any("missing runtime target" in item for item in validate_trace(missing, (action,)))


def test_release_is_sticky_for_major_findings_and_requires_all_nines():
    report = {
        "claim_provenance_percent": 100,
        "deterministic_findings": [],
        "model": {
            "scores": {"sales_arc": 9, "attention_control": 9,
                       "professionalism": 9, "customer_empathy": 9},
            "findings": [{"severity": "major", "message": "wrong visible business"}],
        },
        "fable": {
            "scores": {"sales_arc": 10, "attention_control": 10,
                       "human_delivery": 10, "personalization": 10,
                       "credibility_empathy": 10},
            "findings": [],
        },
        "human_approved": True,
    }
    assert qa.release_verdict(report) == "blocked"


def test_performance_trace_rejects_non_google_and_unverified_target_site_sources():
    action = ManifestAction(
        action_id="query",
        action_type="spotlight",
        start_seconds=1,
        end_seconds=2,
        target_evidence_id="search.query",
        anchor_phrase="searched",
        anchor_seconds=1.12,
        beat_key="cold_open",
        value={},
        expected_text="roofing Tampa Florida",
        target_role="searchbox",
    )
    trace = PerformanceTrace(events=(PerformanceEvent(
        action_id="query", timestamp_seconds=1.0,
        url="https://directory.example/ranked-roofers",
        expected_text="roofing Tampa Florida", observed_text="roofing Tampa Florida",
        target_role="searchbox", selector="input", bbox=BoundingBox(1, 1, 100, 30),
        container_bbox=BoundingBox(1, 1, 100, 30),
        scroll_x=0, scroll_y=0, screenshot_sha256="b" * 64,
    ),))
    assert any("source domain" in item for item in validate_trace(trace, (action,)))


def test_performance_trace_v2_proves_website_absence_with_live_peer_controls():
    action = ManifestAction(
        action_id="website-proof", action_type="spotlight", start_seconds=24,
        end_seconds=25, target_evidence_id="target.website_state",
        anchor_phrase="website button", anchor_seconds=24.12,
        beat_key="evidence_proof", value={}, expected_text="Website",
        target_role="profile_actions",
    )
    box = BoundingBox(620, 230, 680, 110)
    event = PerformanceEvent(
        action_id="website-proof", timestamp_seconds=24.01,
        url="https://www.google.com/maps/place/example",
        expected_text="Website", observed_text="Directions Save Call Share",
        target_role="profile_actions", selector="[runtime-profile-actions]",
        bbox=box, container_bbox=box, scroll_x=0, scroll_y=310,
        screenshot_sha256="c" * 64, target_type="missing_control",
        observed_controls=("Directions", "Save", "Call", "Share"),
        expected_absent_control="Website",
    )
    assert validate_trace(PerformanceTrace(events=(event,)), (action,)) == []
    present = replace(event, observed_controls=("Directions", "Website"))
    errors = validate_trace(PerformanceTrace(events=(present,)), (action,))
    assert any("Website control is present" in item for item in errors)
