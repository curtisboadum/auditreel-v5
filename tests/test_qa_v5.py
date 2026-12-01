# @status: green — release gate tests
# @issues: none
# @todo: none
#
# The property that matters most: nothing reaches CAMPAIGN_READY by omission. A gate
# that could not run must fail, and a human must still say yes at the end.

"""Gates block what they exist to block, and silence is never treated as consent."""

from __future__ import annotations

import copy
import json

import pytest

from auditreel.finish.asr_gate import ASRResult
from auditreel.finish.mix import Loudness
from auditreel.qa_v5 import QAReport, run_all, write
from tests.fixtures.build_fixture import build

GOOD_PROBE = {
    "width": 1920, "height": 1080, "fps": 30.0, "duration_s": 100.0,
    "video_codec": "h264", "audio_codec": "aac",
}
GOOD_LOUDNESS = Loudness(-16.1, -1.5, 6.0, -26.0)
GOOD_ASR = ASRResult(wer=0.01, reference_words=284, transcript="...")


def _full(manifest=None, **kw):
    args = dict(
        probe=GOOD_PROBE, black_frames=[], loudness=GOOD_LOUDNESS,
        clipping=False, asr=GOOD_ASR,
    )
    args.update(kw)
    return run_all(manifest or build(), **args)


def _status(report: QAReport, name: str) -> str:
    return next(c.status for c in report.checks if c.check == name)


def test_a_complete_clean_run_passes_every_gate():
    report = _full()
    assert report.campaign_ready, [
        (c.check, c.detail) for c in report.blocking_failures
    ]


def test_passing_every_gate_is_still_not_campaign_ready_without_a_human():
    """SOP's final gate: human pilot approval is recorded, not inferred."""
    report = _full()
    assert report.to_dict(human_approved=False)["CAMPAIGN_READY"] is False
    assert report.to_dict(human_approved=False)["STATUS"] == "AWAITING_HUMAN_APPROVAL"
    assert report.to_dict(human_approved=True)["CAMPAIGN_READY"] is True


# ------------------------------------------------- a gate that cannot run fails


@pytest.mark.parametrize(
    "kw,expected",
    [
        ({"asr": None}, "asr_matches_script"),
        ({"loudness": None}, "loudness_within_tolerance"),
        ({"clipping": None}, "no_clipping"),
        ({"black_frames": None}, "no_black_frames"),
        ({"probe": None}, "render_probed"),
    ],
)
def test_an_unmeasured_gate_is_a_failure_not_a_skip(kw, expected):
    report = _full(**kw)
    assert _status(report, expected) == "FAIL"
    assert not report.campaign_ready


# --------------------------------------------------------------- real blocks


def test_bogota_egress_blocks_an_order_sensitive_reel():
    m = copy.deepcopy(build())
    m["capture"]["egress"]["ip_country"] = "CO"
    m["capture"]["egress"]["region"] = "Bogota D.C."
    report = _full(m)
    assert _status(report, "us_egress_verified") == "FAIL"
    assert not report.campaign_ready


def test_a_signed_in_session_blocks_an_order_sensitive_reel():
    m = copy.deepcopy(build())
    m["capture"]["session_class"] = "signed_in_fallback"
    assert _status(_full(m), "signed_out_us_session") == "FAIL"


def test_a_reel_with_no_order_sensitive_claims_survives_a_fallback_session():
    """The fallback is narrow, not useless."""
    m = copy.deepcopy(build())
    m["capture"]["session_class"] = "signed_in_fallback"
    m["capture"]["egress"]["ip_country"] = "CO"
    for s in m["narration"]["sentences"]:
        s["order_sensitive"] = False
    for ev in m["evidence_register"]:
        ev["session_class"] = "signed_in_fallback"
    report = _full(m)
    assert _status(report, "signed_out_us_session") == "PASS"
    assert _status(report, "us_egress_verified") == "PASS"


def test_a_non_remotion_render_fails_the_renderer_gate():
    m = copy.deepcopy(build())
    m["renderer"]["name"] = "legacy_pil"
    assert _status(_full(m), "remotion_renderer_used") == "FAIL"


def test_a_reel_without_a_recording_is_blocked():
    """Stills-only motion is the thing this whole rebuild set out to fix."""
    m = copy.deepcopy(build())
    m["media"]["raw_recording"] = None
    assert _status(_full(m), "browser_recording_present") == "FAIL"


def test_a_leak_scan_hit_blocks_the_reel():
    m = copy.deepcopy(build())
    m["capture"]["hygiene"]["leak_scan_passed"] = False
    m["capture"]["hygiene"]["leak_scan_findings"] = ["frame-12: email_address: a@b.com"]
    report = _full(m)
    assert _status(report, "leak_scan_passed") == "FAIL"
    assert "a@b.com" in report.to_dict()["blocking_reason"]


def test_banned_language_blocks_the_reel():
    m = copy.deepcopy(build())
    m["narration"]["sentences"][0]["text"] = "This is costing you thousands every month."
    assert _status(_full(m), "no_banned_language") == "FAIL"


def test_a_short_render_is_blocked():
    report = _full(probe={**GOOD_PROBE, "duration_s": 61.0})
    assert _status(report, "duration_within_sop_window") == "FAIL"


def test_black_frames_block_the_reel():
    report = _full(black_frames=[12.5, 40.0])
    assert _status(report, "no_black_frames") == "FAIL"


def test_a_failed_asr_gate_blocks_the_reel():
    bad = ASRResult(wer=0.02, reference_words=284, transcript="...", missing_numbers=["32"])
    report = _full(asr=bad)
    assert _status(report, "asr_matches_script") == "FAIL"
    assert "32" in report.to_dict()["blocking_reason"]


def test_an_uncomparable_competitor_blocks_the_reel():
    m = copy.deepcopy(build())
    m["competitor"]["comparability"]["website_http_200_twice"] = False
    assert _status(_full(m), "competitor_comparable") == "FAIL"


def test_overlapping_attention_devices_block_the_reel():
    m = copy.deepcopy(build())
    m["cues"][1]["cue_start"] = 11.0
    m["cues"][1]["cue_end"] = 14.0
    assert _status(_full(m), "one_attention_device_at_a_time") == "FAIL"


def test_a_short_cta_blocks_the_reel():
    m = copy.deepcopy(build())
    m["cta"]["visible_to"] = m["cta"]["visible_from"] + 3.0
    assert _status(_full(m), "cta_visible_long_enough") == "FAIL"


# ------------------------------------------------------------------ report


def test_the_report_names_every_blocking_reason(tmp_path):
    m = copy.deepcopy(build())
    m["renderer"]["name"] = "legacy_pil"
    m["media"]["raw_recording"] = None
    data = json.loads(write(_full(m), tmp_path / "qa-report.json").read_text())
    assert data["CAMPAIGN_READY"] is False
    assert "remotion_renderer_used" in data["blocking_reason"]
    assert "browser_recording_present" in data["blocking_reason"]


def test_a_clean_report_has_no_blocking_reason():
    assert _full().to_dict(human_approved=True)["blocking_reason"] is None
