# @status: green, exercises auditreel/recorder.py
# @issues: none
# @todo: none

"""recorder.py, screencast frame assembly + browser capture with fallback."""

import shutil

import pytest

from auditreel.capture import window_recorder as recorder


def test_frames_to_concat_uses_interframe_durations(tmp_path):
    items = [(str(tmp_path / "f0.jpg"), 0.0),
             (str(tmp_path / "f1.jpg"), 0.033),
             (str(tmp_path / "f2.jpg"), 0.070)]
    text = recorder.frames_to_concat(items, tail_dur=0.2)
    lines = text.strip().splitlines()
    assert lines[0].startswith("file ")
    assert "duration 0.033" in text
    assert "duration 0.037" in text
    # Last frame repeated so its (tail) duration is honored by the concat demuxer.
    assert text.count("f2.jpg") == 2
    assert "duration 0.200" in text


def test_frames_to_concat_requires_frames():
    with pytest.raises(ValueError):
        recorder.frames_to_concat([])


def test_extract_listing_stats_colocated_aria_label():
    stats = recorder.extract_listing_stats(
        "Example Dry Roofing of Tampa Bay | 4.5 stars 201 Reviews | Roofing contractor")
    assert stats == {"rating": 4.5, "review_count": 201}


def test_extract_listing_stats_paren_form_with_commas():
    stats = recorder.extract_listing_stats("Sample Peak Roofing 4.8(1,892) Roofing contractor")
    assert stats["rating"] == 4.8
    assert stats["review_count"] == 1892


def test_extract_listing_stats_separate_numbers():
    stats = recorder.extract_listing_stats("Rated 4.7 stars here. This place has 309 reviews.")
    assert stats["rating"] == 4.7
    assert stats["review_count"] == 309


def test_extract_listing_website_finds_name_related_domain():
    blob = ("Synthetic Works Company Cast Iron | 4.6 stars 55 reviews | "
            "synthetic-works-fixture.com | (877) 555-0100 | google.com/maps")
    assert recorder.extract_listing_website(blob, name="Synthetic Works Company Cast Iron") \
        == "synthetic-works-fixture.com"


def test_extract_listing_website_rejects_unrelated_and_skip_domains():
    # A neighbour's unrelated domain on the map is not the lead's site.
    assert recorder.extract_listing_website("randomplumber.com here", name="Sample Works") is None
    # Skip-listed infra domains are never returned.
    assert recorder.extract_listing_website("google.com gstatic.com", name="Sample Works") is None
    assert recorder.extract_listing_website("nothing here", name="Sample Works") is None


def test_extract_listing_stats_rejects_implausible_and_missing():
    assert recorder.extract_listing_stats("no numbers on this page at all") == {}
    # A 9-star rating is implausible: drop the rating, keep the review count.
    stats = recorder.extract_listing_stats("9.9 stars 40 reviews")
    assert "rating" not in stats
    assert stats["review_count"] == 40


HAVE_FFMPEG = shutil.which("ffmpeg") is not None


@pytest.mark.smoke
@pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg missing")
def test_assemble_clip_from_real_frames(tmp_path):
    from PIL import Image

    items = []
    for i in range(6):
        p = tmp_path / f"f{i}.jpg"
        Image.new("RGB", (640, 360), (10 * i, 20, 40)).save(p)
        items.append((str(p), i * 0.05))
    out = tmp_path / "clip.mp4"
    recorder.assemble_clip(items, str(out), fps=30, width=640, height=360)
    assert out.exists()
    from auditreel.finish.media import ffprobe_duration
    assert ffprobe_duration(str(out)) > 0.1


def _browser_available():
    try:
        from patchright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            b.close()
        return True
    except Exception:
        return False


@pytest.mark.smoke
@pytest.mark.skipif(not _browser_available(), reason="patchright chromium unavailable")
def test_records_local_page_or_falls_back(tmp_path):
    # A tall local page, no network, no Google, so this is deterministic.
    html = "<html><body style='margin:0'>" + "".join(
        f"<div style='height:400px;font-size:80px;background:#{i}13'>Row {i}</div>"
        for i in range(12)
    ) + "</body></html>"
    page_file = tmp_path / "page.html"
    page_file.write_text(html)

    with recorder.browser_session(headless=True) as session:
        result = recorder.record_scene(
            session, url=page_file.as_uri(), key="test",
            out_dir=str(tmp_path), target_seconds=1.5,
        )
    assert result.path
    assert result.kind in ("clip", "still")
    from pathlib import Path
    assert Path(result.path).exists()


@pytest.mark.smoke
@pytest.mark.skipif(not _browser_available(), reason="patchright chromium unavailable")
def test_captcha_page_falls_back_to_still(tmp_path):
    html = "<html><body><h1>Our systems have detected unusual traffic</h1></body></html>"
    page_file = tmp_path / "captcha.html"
    page_file.write_text(html)

    with recorder.browser_session(headless=True) as session:
        result = recorder.record_scene(
            session, url=page_file.as_uri(), key="cap",
            out_dir=str(tmp_path), target_seconds=1.0,
        )
    assert result.kind == "still"
    assert result.blocked == "captcha"
