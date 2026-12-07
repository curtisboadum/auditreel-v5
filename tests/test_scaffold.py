# @status: green — capture.json scaffolding
# @issues: none
# @todo: none
#
# The Example capture.json was hand-written, including two focus boxes measured off a
# video frame in an image viewer. These tests pin the two properties that make the
# scaffolded version trustworthy: it reads, it never invents, and where the capture came
# up short it says which field and stops.

"""Every value comes from the capture, or the scaffold refuses."""

from __future__ import annotations

import pytest

from auditreel.capture.brief import Brief, Party
from auditreel.capture.scaffold import (
    ScaffoldError,
    beat_sources,
    caption_positions,
    cues,
    event_marks,
    protected_ranges,
    raw_second,
    screenshots,
)
from scripts.scaffold_capture import _hygiene_block, _session_class, capture_block

BRIEF = Brief(
    run="acme-v5", entity_id="abc123", trade="roofing contractors",
    city="Orlando", state="Florida",
    prospect=Party(name="Acme Roofing", place_id="PROSPECT"),
    competitor=Party(name="Rival Roofing", place_id="RIVAL",
                     website="https://rivalroofing.example/"),
    geo_pin={"lat": 28.5, "lng": -81.4, "label": "Orlando, FL"},
)

OFFSET = -1_000_000_000.0

CHECKPOINT = {
    "results_examined": 58,
    "event_marks": {
        "typing_start": 1_000_003_000.0,
        "first_results": 1_000_006_400.0,
        "pagination_end": 1_000_063_000.0,
        "competitor_profile": 1_000_064_000.0,
        "competitor_site": 1_000_070_500.0,
        "prospect_profile": 1_000_074_000.0,
    },
    "06-competitor-profile": {
        "website_control_present": True,
        "website_box": {"x": 72, "y": 602, "width": 402, "height": 40},
        "add_website_box": None,
    },
    "07-prospect-profile": {
        "website_control_present": False,
        "website_box": None,
        "add_website_box": {"x": 90, "y": 786, "width": 384, "height": 48},
    },
}


# ------------------------------------------------------------------- marks


def test_an_event_stamp_becomes_a_second_on_the_recording():
    assert raw_second(1_000_006_400.0, OFFSET) == 6.4


def test_marks_convert_through_the_same_timebase_the_cues_use():
    marks = event_marks(CHECKPOINT, OFFSET)
    assert marks["typing_start"] == 3.0
    assert marks["prospect_profile"] == 74.0


def test_a_capture_with_no_marks_is_refused_rather_than_guessed_at():
    """This is the Example checkpoint's shape: it predates the marks, and reading beat
    boundaries off a contact sheet frame by frame is what they exist to replace."""
    with pytest.raises(ScaffoldError, match="no event marks"):
        event_marks({"results_examined": 58}, OFFSET)


# ------------------------------------------------------------- beat sources


def test_every_beat_gets_a_source_and_the_footage_ones_come_from_marks():
    beats = beat_sources(event_marks(CHECKPOINT, OFFSET), duration_s=81.2)
    assert set(beats) == {
        "cold_open", "first_results", "rank_reveal", "competitor_trust",
        "prospect_friction", "review_compare", "cta",
    }
    assert beats["first_results"]["source"]["raw_start"] == 6.4


def test_the_cold_open_starts_clear_of_the_head_sync_flash():
    """The flash is a dark two-frame blip. A beat that starts on it puts a visible
    flicker in the first second of the reel."""
    beats = beat_sources(event_marks(CHECKPOINT, OFFSET), duration_s=81.2)
    assert beats["cold_open"]["source"]["raw_start"] < 3.0


def test_the_two_profile_beats_hold_a_still_rather_than_drifting_onto_the_next_business():
    beats = beat_sources(event_marks(CHECKPOINT, OFFSET), duration_s=81.2)
    for name in ("competitor_trust", "prospect_friction"):
        assert beats[name]["source"]["kind"] == "plate"


def test_a_beat_that_would_outrun_the_recording_is_refused():
    with pytest.raises(ScaffoldError, match="past the end"):
        beat_sources(event_marks(CHECKPOINT, OFFSET), duration_s=20.0)


def test_a_missing_mark_names_itself():
    marks = {k: v for k, v in event_marks(CHECKPOINT, OFFSET).items()
             if k != "first_results"}
    with pytest.raises(ScaffoldError, match="first_results"):
        beat_sources(marks, duration_s=81.2)


# -------------------------------------------------------------------- cues


def test_cues_carry_the_boxes_the_capture_measured():
    out = cues(CHECKPOINT, competitor_reviews=371, prospect_reviews=32)
    by_beat = {c["beat"]: c for c in out}
    assert by_beat["competitor_trust"]["focus_box"]["y"] == 602
    assert by_beat["prospect_friction"]["focus_box"]["y"] == 786


def test_no_cue_phrase_contains_an_apostrophe():
    """The anchor normaliser splits "you're" into two tokens while the take times it as
    one, so a contraction in a cue phrase can never match and the build stops."""
    for cue in cues(CHECKPOINT, 371, 32):
        assert "'" not in cue["phrase"], cue["phrase"]


def test_the_comparison_cue_speaks_this_run_s_numbers():
    out = cues(CHECKPOINT, competitor_reviews=554, prospect_reviews=19)
    assert any(c["phrase"] == "554 against 19" for c in out)


def test_the_absence_callout_states_this_run_s_depth():
    out = cues({**CHECKPOINT, "results_examined": 61}, 371, 32)
    assert any(c["display_label"] == "Not in 61 results" for c in out)


def test_a_prospect_with_no_add_website_row_stops_the_scaffold():
    bad = {**CHECKPOINT,
           "07-prospect-profile": {**CHECKPOINT["07-prospect-profile"],
                                   "add_website_box": None}}
    with pytest.raises(ScaffoldError, match="Add website"):
        cues(bad, 371, 32)


def test_no_display_label_leaks_a_raw_evidence_id():
    for cue in cues(CHECKPOINT, 371, 32):
        assert not cue["display_label"].startswith("ev-")
        assert cue["display_label"] != cue["evidence_id"]


# --------------------------------------------------------------- captions


def test_a_caption_flips_out_of_the_third_its_evidence_sits_in():
    assert caption_positions(CHECKPOINT) == {"b05": "upper_third"}


def test_a_caption_stays_put_when_the_evidence_is_not_in_its_way():
    high = {**CHECKPOINT,
            "07-prospect-profile": {**CHECKPOINT["07-prospect-profile"],
                                    "add_website_box": {"x": 90, "y": 300,
                                                        "width": 384, "height": 48}}}
    assert caption_positions(high) == {}


# ------------------------------------------------------------ screenshots


@pytest.fixture
def run_dir(tmp_path):
    shots = tmp_path / "screenshots"
    shots.mkdir()
    for name in ("02-first-results.png", "03-results-page-1.png",
                 "03-results-page-2.png", "05-competitor-site.png",
                 "06-competitor-profile.png", "07-prospect-profile.png"):
        (shots / name).write_bytes(b"png")
    return tmp_path


def test_every_captured_image_becomes_a_record(run_dir):
    shots = screenshots(run_dir, BRIEF)
    assert {s["id"] for s in shots} == {
        "shot-first-results", "shot-results-1", "shot-results-2",
        "shot-competitor-site", "shot-competitor-profile", "shot-prospect-profile",
    }


def test_a_scrolled_result_shot_states_no_offset_rather_than_zero(run_dir):
    """Zero says the page was at the top, which for a shot taken after a scroll
    gesture is the one thing it was not."""
    by_id = {s["id"]: s for s in screenshots(run_dir, BRIEF)}
    assert "scroll_offset_css_px" not in by_id["shot-results-1"]
    assert by_id["shot-prospect-profile"]["scroll_offset_css_px"] == 0


def test_later_result_pages_carry_their_own_start_offset(run_dir):
    by_id = {s["id"]: s for s in screenshots(run_dir, BRIEF)}
    assert by_id["shot-results-2"]["source_url"].endswith("&start=10")
    assert "start=" not in by_id["shot-results-1"]["source_url"]


def test_a_run_with_no_screenshots_is_refused(tmp_path):
    (tmp_path / "screenshots").mkdir()
    with pytest.raises(ScaffoldError, match="no screenshots"):
        screenshots(tmp_path, BRIEF)


# ------------------------------------------------------ protected ranges


def test_the_searched_and_scrolled_span_is_protected():
    ranges = protected_ranges(event_marks(CHECKPOINT, OFFSET), duration_s=81.2)
    labels = {r["label"] for r in ranges}
    assert "search_to_absence" in labels
    span = next(r for r in ranges if r["label"] == "search_to_absence")
    assert span["raw_start"] < 3.0 and span["raw_end"] == 63.0


# ------------------------------------------------- provenance, not boilerplate

HYGIENE = {
    "ephemeral_profile": True,
    "focus_enabled": True,
    "autofill_disabled": True,
    "chrome_masked": True,
    "tcc_preflight_passed": True,
    "leak_scan_passed": True,
    "leak_scan_findings": [],
}

PREFLIGHT = {
    "session_class": "signed_in_fallback",
    "egress": {
        "ip_country": "US",
        "region": "Florida",
        "org": "AS1234 Example",
        "verified_at": "2026-08-02T18:44:31+00:00",
    },
}


def test_capture_block_copies_the_recorded_session_and_hygiene():
    block = capture_block(
        BRIEF, PREFLIGHT, "2026-08-02T18:26:57+00:00",
        "signed_in_fallback", _hygiene_block(HYGIENE),
    )
    assert block["session_class"] == "signed_in_fallback"
    assert block["egress"] == PREFLIGHT["egress"]
    assert block["hygiene"]["focus_enabled"] is True


def test_capture_block_refuses_a_missing_session_class():
    with pytest.raises(ScaffoldError, match="session_class"):
        _session_class({"egress": PREFLIGHT["egress"]})


def test_hygiene_block_refuses_a_missing_flag():
    with pytest.raises(ScaffoldError, match="missing"):
        _hygiene_block({"ephemeral_profile": True})


def test_hygiene_block_refuses_a_false_proof():
    bad = {**HYGIENE, "autofill_disabled": False}
    with pytest.raises(ScaffoldError, match="autofill_disabled"):
        _hygiene_block(bad)
