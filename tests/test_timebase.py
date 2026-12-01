# @status: green — timebase reconciliation tests
# @issues: none
# @todo: none
#
# Includes a real synthesised recording with real flashes burned into it, decoded by
# ffmpeg, because a detector tested only against hand-written luma arrays proves
# nothing about whether it can find a flash in an actual video file.

"""Flashes are found in real footage; ambiguity stops the run rather than guessing."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from auditreel.capture.timebase import (
    Flash,
    Timebase,
    TimebaseUnresolved,
    apply_offset,
    find_flashes,
    flash_script,
    frame_luma_series,
    resolve,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")

FPS = 30


def _series(spikes: dict[int, float], n: int = 300, base: float = 90.0):
    return [(i / FPS, spikes.get(i, base)) for i in range(n)]


def test_two_clear_flashes_are_found():
    flashes = find_flashes(_series({30: 250.0, 31: 250.0, 240: 250.0, 241: 250.0}))
    assert len(flashes) == 2
    assert {f.frame for f in flashes} <= {30, 31, 240, 241}


def test_a_multi_frame_flash_collapses_to_one_marker():
    flashes = find_flashes(_series({30: 250.0, 31: 252.0, 200: 250.0, 201: 250.0}))
    frames = sorted(f.frame for f in flashes)
    assert len(flashes) == 2
    assert frames[1] - frames[0] > 100


def test_a_uniformly_bright_page_is_not_mistaken_for_a_flash():
    """A white results page is bright throughout; only a local spike is a marker."""
    with pytest.raises(TimebaseUnresolved):
        find_flashes(_series({}, base=240.0))


def test_a_missing_marker_stops_the_run():
    with pytest.raises(TimebaseUnresolved) as exc:
        find_flashes(_series({30: 250.0, 31: 250.0}))
    assert "guess" in str(exc.value)


def test_offset_is_derived_from_both_markers():
    tb = Timebase(offset_ms=400.0, confidence=1.0, drift_frames=0.0)
    assert apply_offset(1000.0, tb) == pytest.approx(1.4)


def test_manifest_fragment_rounds_predictably():
    frag = Timebase(offset_ms=412.3456, confidence=0.98765, drift_frames=0.123456).to_manifest()
    assert frag["offset_ms"] == 412.35
    assert frag["method"] == "luma_flash_v1"


def test_flash_script_returns_a_timestamp_and_cleans_up_after_itself():
    js = flash_script(70)
    assert "performance.timeOrigin" in js
    assert "el.remove()" in js
    assert "2147483647" in js, "the flash must sit above any page content"


# ------------------------------------------------- flashes against a white page
#
# Every page this pipeline records is a Google page, and Google pages are white.
# The first live Example capture flashed white on white: the markers were present in
# the recording at luma 235 against a median of 230, five units against a threshold
# of forty, so neither was ever going to be found.


def test_a_navigation_between_a_dark_and_a_light_page_is_not_a_marker():
    """The capture moves from Google Search in dark theme to a white Maps profile.
    That step is as large as a flash, and scored 177.4 in the live capture — enough
    to out-rank the genuine tail marker. A marker returns; a navigation does not."""
    series = [(i / FPS, 51.0 if i < 200 else 230.0) for i in range(400)]
    series[60] = (60 / FPS, 235.0)      # real marker on the dark stretch
    series[61] = (61 / FPS, 235.0)
    series[330] = (330 / FPS, 16.0)     # real marker on the light stretch
    series[331] = (331 / FPS, 16.0)
    flashes = sorted(find_flashes(series), key=lambda f: f.time_s)
    assert [f.frame for f in flashes] == [60, 330]


def test_a_step_change_alone_yields_no_marker_at_all():
    series = [(i / FPS, 51.0 if i < 150 else 230.0) for i in range(300)]
    with pytest.raises(TimebaseUnresolved):
        find_flashes(series)


def test_the_recordings_opening_paint_is_not_a_marker():
    """A Playwright recording opens on a white frame and drops to the page's own
    background within a few frames. That transition scored 187.8 in the live Example
    capture and out-ranked a genuine marker, which is how the head flash got lost."""
    series = _series({0: 236.0, 1: 236.0, 2: 236.0,          # opening paint
                      120: 16.0, 121: 16.0,                   # head marker
                      240: 16.0, 241: 16.0}, base=230.0)
    flashes = sorted(find_flashes(series), key=lambda f: f.time_s)
    assert [f.frame for f in flashes] == [120, 240]


def test_lead_in_exclusion_is_narrow_enough_to_keep_an_early_marker():
    series = _series({0: 236.0, 1: 236.0,
                      30: 16.0, 31: 16.0, 240: 16.0, 241: 16.0}, base=230.0)
    flashes = sorted(find_flashes(series), key=lambda f: f.time_s)
    assert [f.frame for f in flashes] == [30, 240]


def test_a_dark_flash_on_a_white_page_is_found():
    series = _series({30: 16.0, 31: 16.0, 240: 16.0, 241: 16.0}, base=230.0)
    flashes = find_flashes(series)
    assert len(flashes) == 2
    assert {f.frame for f in flashes} <= {30, 31, 240, 241}


def test_a_white_flash_on_a_white_page_is_still_refused():
    """The real failure: a marker only five luma units above the page it sits on."""
    with pytest.raises(TimebaseUnresolved):
        find_flashes(_series({30: 235.0, 31: 235.0, 240: 235.0, 241: 235.0}, base=230.0))


def test_a_dark_flash_resolves_an_offset_like_a_bright_one():
    series = _series({30: 16.0, 31: 16.0, 240: 16.0, 241: 16.0}, base=230.0)
    flashes = sorted(find_flashes(series), key=lambda f: f.time_s)
    assert flashes[0].time_s == pytest.approx(1.0)
    assert flashes[1].time_s == pytest.approx(8.0)


def test_flash_script_paints_the_requested_colour():
    assert "'#000'" in flash_script(70, colour="#000")
    assert "'#fff'" in flash_script(70, colour="#fff")


def test_flash_script_defaults_to_measuring_the_page():
    """One session records Google in dark theme and a Maps profile in white, so a
    fixed colour is invisible against one of them whichever is chosen."""
    js = flash_script(70)
    assert "'auto'" in js
    assert "backgroundColor" in js
    assert "luma > 128 ? '#000' : '#fff'" in js


def test_auto_treats_a_transparent_background_as_unknown_not_as_black():
    """Maps leaves body at rgba(0,0,0,0) over a white canvas. Reading that as dark
    picks a white marker for a white page — the tail flash scored 28 against a
    threshold of 40 and was lost."""
    js = flash_script(70)
    assert "p[3] < 0.5" in js, "alpha must disqualify the sample"
    assert "documentElement" in js, "fall through to the root element"
    assert "luma = 255" in js, "an unpainted canvas is white, not black"


def test_a_pinned_colour_skips_the_measurement():
    js = flash_script(70, colour="#000")
    assert "requested === 'auto'" in js, "the branch is still present"
    assert "const requested = '#000'" in js, "but auto is not what was requested"


# --------------------------------------------------------------- real footage


def _make_flashed_video(path: Path, head_s: float, tail_s: float, duration: float) -> None:
    """A mid-grey clip with two white frames burned in at known times."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # drawbox rather than geq: geq's lum expression does not expose frame time the way
    # this needs, and a filter that silently produces a flat grey clip would make the
    # detector look broken when it is not.
    enable = f"lt(abs(t-{head_s}),0.034)+lt(abs(t-{tail_s}),0.034)"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"color=c=gray:s=320x180:d={duration}:r={FPS}",
         "-vf",
         f"drawbox=x=0:y=0:w=iw:h=ih:color=white@1:t=fill:enable='{enable}',format=yuv420p",
         "-c:v", "libx264", "-crf", "18", str(path)],
        check=True, capture_output=True,
    )


@needs_ffmpeg
def test_flashes_are_detected_in_a_real_encoded_video(tmp_path):
    video = tmp_path / "rec.mp4"
    _make_flashed_video(video, head_s=1.0, tail_s=8.0, duration=10.0)

    flashes = sorted(find_flashes(frame_luma_series(video)), key=lambda f: f.time_s)
    assert len(flashes) == 2
    assert flashes[0].time_s == pytest.approx(1.0, abs=0.1)
    assert flashes[1].time_s == pytest.approx(8.0, abs=0.1)


@needs_ffmpeg
def test_resolve_recovers_a_known_offset_from_real_footage(tmp_path):
    """The recording starts 500ms after the page thinks it did; resolve must say so."""
    video = tmp_path / "rec.mp4"
    _make_flashed_video(video, head_s=1.0, tail_s=8.0, duration=10.0)

    offset_ms = 500.0
    tb = resolve(
        video,
        head_event_ms=1000.0 - offset_ms,
        tail_event_ms=8000.0 - offset_ms,
        fps=FPS,
    )
    assert tb.offset_ms == pytest.approx(offset_ms, abs=40)
    assert abs(tb.drift_frames) <= 1
    assert tb.confidence >= 0.9


@needs_ffmpeg
def test_clocks_that_drifted_apart_stop_the_run(tmp_path):
    """Two flashes implying different offsets means no single offset is correct."""
    video = tmp_path / "rec.mp4"
    _make_flashed_video(video, head_s=1.0, tail_s=8.0, duration=10.0)

    with pytest.raises(TimebaseUnresolved) as exc:
        resolve(video, head_event_ms=500.0, tail_event_ms=7000.0, fps=FPS)
    assert "drift" in str(exc.value).lower() or "disagree" in str(exc.value)
