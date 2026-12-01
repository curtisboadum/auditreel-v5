# @status: green — cross-field manifest invariants
# @issues: none
# @todo: none
#
# JSON Schema can say "this field is an enum"; it cannot say "an order-sensitive claim
# may not bind to a signed-in capture". Those rules live in manifest_schema.INVARIANTS,
# and every one of them is a release blocker, so every one of them gets a test that
# proves it actually fires.

"""Each invariant must reject the thing it exists to reject."""

from __future__ import annotations

import copy

import pytest

from auditreel.manifest_schema import ManifestError, validate
from tests.fixtures.build_fixture import build


def _errors(mutate) -> list[str]:
    m = copy.deepcopy(build())
    mutate(m)
    return validate(m).errors


def test_clean_fixture_has_no_invariant_violations():
    assert validate(build()).ok


def test_the_capture_may_carry_the_chrome_mask_its_boxes_were_measured_against():
    """docs/capture-format.md documents it, `render` reads it from here, and every focus
    box is projected through it. A schema that rejects it forces the `record` lane's
    55px to travel out of band, where a forgotten flag puts every highlight 55px low."""
    assert not _errors(lambda m: m["capture"].update(masked_chrome_css_px=55))
    assert _errors(lambda m: m["capture"].update(masked_chrome_css_px="55"))


def test_order_sensitive_claim_rejects_signed_in_session():
    """Plan section 2: a manifest caveat does not rescue personalised ordering."""

    def mutate(m):
        m["capture"]["session_class"] = "signed_in_fallback"
        for ev in m["evidence_register"]:
            ev["session_class"] = "signed_in_fallback"

    errors = _errors(mutate)
    assert any("order-sensitive" in e and "signed_in_fallback" in e for e in errors), errors


def test_order_sensitive_claim_rejects_non_us_egress():
    def mutate(m):
        m["capture"]["egress"]["ip_country"] = "CO"
        m["capture"]["egress"]["region"] = "Bogota D.C."

    errors = _errors(mutate)
    assert any("US egress" in e for e in errors), errors


def test_order_sensitive_sentence_rejects_signed_in_evidence():
    """Even on a signed-out capture, an individual fallback record cannot back a rank."""

    def mutate(m):
        for ev in m["evidence_register"]:
            if ev["id"] == "ev-target-absent":
                ev["session_class"] = "signed_in_fallback"

    errors = _errors(mutate)
    assert any("ev-target-absent" in e for e in errors), errors


def test_non_order_sensitive_claims_survive_signed_in_fallback():
    """The fallback is narrow, not useless: profile facts are not order-sensitive."""
    m = copy.deepcopy(build())
    m["capture"]["session_class"] = "signed_in_fallback"
    m["capture"]["egress"]["ip_country"] = "CO"
    for s in m["narration"]["sentences"]:
        s["order_sensitive"] = False
    for ev in m["evidence_register"]:
        ev["session_class"] = "signed_in_fallback"

    result = validate(m)
    assert result.ok, result.errors


def test_two_attention_devices_overlapping_is_rejected():
    """SOP Step 32."""

    def mutate(m):
        # Drag the marker circle back so it overlaps the spotlight.
        m["cues"][1]["cue_start"] = 12.0
        m["cues"][1]["cue_end"] = 15.0

    errors = _errors(mutate)
    assert any("attention:" in e for e in errors), errors


def test_cue_starting_before_its_beat_is_rejected():
    def mutate(m):
        m["cues"][2]["cue_start"] = 55.0  # beat prospect_friction starts at 62.0

    errors = _errors(mutate)
    assert any("before its beat" in e for e in errors), errors


def test_cut_inside_a_protected_range_is_rejected():
    """Plan section 3: scroll-depth claims bind to the unedited timeline."""

    def mutate(m):
        m["media"]["cut_map"].append(
            {
                "raw_start": 40.0,
                "raw_end": 44.0,
                "edit_start": 40.0,
                "edit_end": 40.0,
                "reason": "page_load_wait",
            }
        )

    errors = _errors(mutate)
    assert any("protected range" in e and "search_to_absence" in e for e in errors), errors


def test_timebase_drift_beyond_one_frame_is_rejected():
    errors = _errors(lambda m: m["capture"]["timebase"].__setitem__("drift_frames", 3))
    assert any("timebase:" in e and "disagree" in e for e in errors), errors


def test_low_timebase_confidence_is_rejected():
    errors = _errors(lambda m: m["capture"]["timebase"].__setitem__("confidence", 0.4))
    assert any("confidence" in e for e in errors), errors


def test_unknown_evidence_id_is_rejected():
    errors = _errors(
        lambda m: m["narration"]["sentences"][0].__setitem__("evidence_ids", ["ev-nope"])
    )
    assert any("unknown evidence id" in e for e in errors), errors


def test_display_label_echoing_an_evidence_id_is_rejected():
    """v4 rule retained: a prospect must never see a raw provenance id."""
    errors = _errors(
        lambda m: m["cues"][0].__setitem__("display_label", m["cues"][0]["evidence_id"])
    )
    assert any("badge:" in e for e in errors), errors


def test_comparing_the_same_field_twice_is_rejected():
    """SOP Step 40: two rows on one field lets a deck show whichever framing looks worst."""

    def mutate(m):
        dup = copy.deepcopy(m["comparison"]["rows"][0])
        dup["right"] = 1
        m["comparison"]["rows"].append(dup)

    errors = _errors(mutate)
    assert any("more than one row" in e for e in errors), errors


def test_comparing_a_number_against_text_is_rejected():
    errors = _errors(lambda m: m["comparison"]["rows"][0].__setitem__("right", "not many"))
    assert any("same kind of value" in e for e in errors), errors


def test_comparison_row_with_unknown_evidence_is_rejected():
    errors = _errors(
        lambda m: m["comparison"]["rows"][0].__setitem__("evidence_ids", ["ev-imaginary"])
    )
    assert any("comparison row" in e for e in errors), errors


def test_raise_for_status_raises_with_every_reason():
    m = copy.deepcopy(build())
    m["capture"]["timebase"]["drift_frames"] = 5
    with pytest.raises(ManifestError) as exc:
        validate(m).raise_for_status()
    assert "timebase" in str(exc.value)
