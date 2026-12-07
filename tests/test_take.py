# @status: green, exercises auditreel/capture/take.py
# @issues: none
# @todo: none

"""take.py — turning a raw session recording into a verified one.

A take was previously accepted on the capture script's exit code, which only says
the browser reached the end. Whether the recording is USABLE is a separate question
answered by decoding it, and the first four Example takes all exited 0 while being
unusable. Verification therefore runs immediately, on pixels, before the next
attempt overwrites anything.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from auditreel.capture import take, timebase

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
FPS = 30


def _flashed_webm(path: Path, head_s: float, tail_s: float, duration: float) -> None:
    """A mid-grey VP8 clip with white frames burned in, as Playwright would write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    enable = f"lt(abs(t-{head_s}),0.034)+lt(abs(t-{tail_s}),0.034)"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"color=c=gray:s=320x180:d={duration}:r=25",
         "-vf", f"drawbox=x=0:y=0:w=iw:h=ih:color=white@1:t=fill:enable='{enable}',"
                f"format=yuv420p",
         "-c:v", "libvpx", "-b:v", "1M", str(path)],
        check=True, capture_output=True,
    )


def test_newest_recording_is_the_one_verified(tmp_path):
    older, newer = tmp_path / "a.webm", tmp_path / "b.webm"
    older.write_bytes(b"x")
    newer.write_bytes(b"y")
    import os
    import time
    os.utime(older, (time.time() - 500, time.time() - 500))
    assert take.newest_recording(tmp_path) == newer


def test_no_recording_at_all_is_an_error_not_a_none(tmp_path):
    # Returning None here would let a caller "verify" nothing and call it a pass.
    with pytest.raises(take.TakeUnusable):
        take.newest_recording(tmp_path)


@needs_ffmpeg
def test_transcode_produces_h264_at_the_render_frame_rate(tmp_path):
    src = tmp_path / "raw.webm"
    _flashed_webm(src, head_s=1.0, tail_s=6.0, duration=8.0)
    out = take.transcode(src, tmp_path / "session.mov", fps=FPS)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,avg_frame_rate",
         "-of", "csv=p=0", str(out)], capture_output=True, text=True, check=True)
    assert "h264" in probe.stdout
    assert "30/1" in probe.stdout


@needs_ffmpeg
def test_a_take_with_both_markers_verifies_and_reports_its_offset(tmp_path):
    src = tmp_path / "raw.webm"
    _flashed_webm(src, head_s=1.0, tail_s=6.0, duration=8.0)
    mov = take.transcode(src, tmp_path / "session.mov", fps=FPS)
    # The page believed it flashed 500ms before the recording shows it.
    tb = take.verify(mov, head_event_ms=500.0, tail_event_ms=5500.0, fps=FPS)
    assert isinstance(tb, timebase.Timebase)
    assert tb.offset_ms == pytest.approx(500.0, abs=60)


@needs_ffmpeg
def test_a_take_missing_a_marker_is_rejected_rather_than_estimated(tmp_path):
    src = tmp_path / "raw.webm"
    # One marker only: the exact shape of the aborted Example take.
    _flashed_webm(src, head_s=1.0, tail_s=1.05, duration=8.0)
    mov = take.transcode(src, tmp_path / "session.mov", fps=FPS)
    with pytest.raises(take.TakeUnusable):
        take.verify(mov, head_event_ms=500.0, tail_event_ms=5500.0, fps=FPS)
