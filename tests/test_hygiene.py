# @status: green — recording hygiene and leak scan tests
# @issues: none
# @todo: none
#
# Includes a real OCR pass over a rendered frame, because the whole value of the leak
# scan is that it reads pixels rather than trusting that prevention worked.

"""The operator must not appear in the prospect's evidence, and it must be provable."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from auditreel.capture.hygiene import (
    HygieneFailure,
    LeakFinding,
    LeakReport,
    assert_clean,
    assert_qa_bundle_safe,
    chrome_profile_prefs,
    masked_chrome_css_px,
    scan_text,
    write_profile_prefs,
)

needs_tesseract = pytest.mark.skipif(
    shutil.which("tesseract") is None, reason="tesseract missing"
)


# ------------------------------------------------------------------ prevention


def test_capture_profile_disables_every_surface_that_shows_operator_data():
    prefs = chrome_profile_prefs()
    assert prefs["autofill"]["enabled"] is False
    assert prefs["search"]["suggest_enabled"] is False
    assert prefs["credentials_enable_service"] is False
    assert prefs["signin"]["allowed"] is False
    assert prefs["bookmark_bar"]["show_on_all_tabs"] is False


def test_writing_prefs_preserves_unrelated_existing_keys(tmp_path):
    default = tmp_path / "Default"
    default.mkdir()
    (default / "Preferences").write_text(json.dumps({"unrelated": {"keep": 1}}))

    written = json.loads(write_profile_prefs(tmp_path).read_text())
    assert written["unrelated"] == {"keep": 1}
    assert written["autofill"]["enabled"] is False


def test_chrome_mask_is_the_window_minus_the_viewport():
    # 900px window at dpr 1, 800px viewport -> 100px of chrome to crop.
    assert masked_chrome_css_px(900, 800, 1.0) == 100


def test_chrome_mask_accounts_for_retina_scaling():
    assert masked_chrome_css_px(1800, 800, 2.0) == 100


def test_a_viewport_taller_than_its_window_is_refused():
    """A negative mask would crop page content, hiding evidence instead of chrome."""
    with pytest.raises(HygieneFailure):
        masked_chrome_css_px(800, 900, 1.0)


# ------------------------------------------------------------------- detection


def test_an_email_address_in_a_frame_is_a_leak():
    findings = scan_text("Signed in as operator@example.invalid", "frame-0001.png")
    assert any(f.kind == "email_address" for f in findings)


def test_an_unrelated_app_in_a_frame_is_a_leak():
    findings = scan_text("Slack — 3 new messages", "frame-0002.png")
    assert any(f.kind == "unrelated_app" for f in findings)


def test_ordinary_search_results_are_not_flagged():
    text = (
        "roofing contractors Orlando Florida - Google Search "
        "Sample Key Roofing 4.8 (554) Roofing contractor Website Directions"
    )
    assert scan_text(text, "frame-0003.png") == []


def test_a_clean_report_passes_and_a_dirty_one_raises():
    assert_clean(LeakReport(frames_scanned=10))
    dirty = LeakReport(
        frames_scanned=10,
        findings=[LeakFinding("frame-1.png", "email_address", "a@b.com")],
    )
    with pytest.raises(HygieneFailure) as exc:
        assert_clean(dirty)
    assert "a@b.com" in str(exc.value)


@needs_tesseract
def test_leak_scan_reads_real_pixels(tmp_path):
    """Render text to an image and prove OCR actually finds it. Without this, the scan
    could be silently returning nothing and every capture would 'pass'."""
    # PIL rather than ffmpeg drawtext: this ffmpeg build has no freetype, so the
    # drawtext filter does not exist and the test would fail for an unrelated reason.
    from PIL import Image, ImageDraw, ImageFont

    img = tmp_path / "frame.png"
    canvas = Image.new("RGB", (1100, 200), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 44)
    draw.text((24, 70), "Signed in as leaky.operator@example.invalid", fill=(10, 10, 10), font=font)
    canvas.save(img)

    from auditreel.capture.hygiene import _ocr

    findings = scan_text(_ocr(img), img.name)
    assert any(f.kind == "email_address" for f in findings), f"OCR read: {_ocr(img)!r}"


# --------------------------------------------------- external QA data boundary


def test_the_qa_bundle_accepts_reasoning_material():
    assert_qa_bundle_safe([Path("video-manifest.json"), Path("keyframe-03.jpg")])


@pytest.mark.parametrize(
    "name", ["session.mov", "final.mp4", "leads.db", ".env", "voice-master.wav"]
)
def test_the_qa_bundle_refuses_raw_media_and_secrets(name):
    """This call leaves the machine. The raw recording and the lead database never do."""
    with pytest.raises(HygieneFailure):
        assert_qa_bundle_safe([Path(name)])


def test_the_qa_bundle_refuses_anything_not_on_the_allowlist():
    with pytest.raises(HygieneFailure) as exc:
        assert_qa_bundle_safe([Path("random-notes.txt")])
    assert "allowlist" in str(exc.value)
