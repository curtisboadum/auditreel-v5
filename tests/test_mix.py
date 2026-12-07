# @status: green — loudness, black-frame and delivery-probe tests
# @issues: none
# @todo: none
#
# These run against real encoded files rather than mocks. Loudness is exactly the kind
# of thing that looks right in a unit test and is two decibels off in the delivered mp4.

"""The mix hits -16 LUFS, the source survives, and a black render is caught."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from auditreel.finish.mix import (
    LUFS_TOLERANCE,
    MAX_TRUE_PEAK_DB,
    TARGET_LUFS,
    Loudness,
    MixError,
    contact_sheet,
    find_black_frames,
    has_clipping,
    normalise,
    poster,
    probe,
    sha256,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")


def _video_md5(path: Path) -> str:
    """Hash of the encoded video packets, so a re-encode is visible even when the
    resolution, rate and duration all come out identical."""
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0",
         "-c", "copy", "-f", "md5", "-"],
        capture_output=True, text=True, check=True,
    )
    return proc.stdout.strip()


def _tone(path: Path, seconds: float = 6.0, gain_db: float = -30.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"sine=frequency=220:duration={seconds}",
         "-af", f"volume={gain_db}dB", "-ar", "48000", str(path)],
        check=True, capture_output=True,
    )
    return path


def _clip(path: Path, seconds: float = 6.0, colour: str = "gray") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", f"color=c={colour}:s=640x360:d={seconds}:r=30",
         "-f", "lavfi", "-i", f"sine=frequency=220:duration={seconds}",
         "-c:v", "libx264", "-c:a", "aac", "-shortest", str(path)],
        check=True, capture_output=True,
    )
    return path


# ------------------------------------------------------------------ loudness


def test_loudness_verdict_logic():
    assert Loudness(-16.1, -1.5, 6.0, -26.0).passed
    assert not Loudness(-12.0, -1.5, 6.0, -26.0).passed      # too loud
    assert not Loudness(-16.0, -0.2, 6.0, -26.0).passed      # peak too hot
    assert not Loudness(-16.0, -1.5, 14.0, -26.0).passed     # range too wide


def test_loudness_reasons_name_the_specific_failure():
    reasons = " ".join(Loudness(-11.0, -0.1, 15.0, -26.0).reasons())
    assert "LUFS" in reasons and "true peak" in reasons and "loudness range" in reasons


@needs_ffmpeg
def test_a_quiet_source_is_brought_to_target(tmp_path):
    src = _tone(tmp_path / "quiet.wav", gain_db=-34.0)
    result = normalise(src, tmp_path / "norm.wav")
    assert abs(result.integrated_lufs - TARGET_LUFS) <= LUFS_TOLERANCE, result.reasons()
    assert result.true_peak_db <= MAX_TRUE_PEAK_DB


@needs_ffmpeg
def test_a_loud_source_is_brought_down_to_target(tmp_path):
    src = _tone(tmp_path / "loud.wav", gain_db=-6.0)
    result = normalise(src, tmp_path / "norm.wav")
    assert abs(result.integrated_lufs - TARGET_LUFS) <= LUFS_TOLERANCE, result.reasons()


@needs_ffmpeg
def test_normalising_a_render_masters_the_audio_and_copies_the_video(tmp_path):
    """Remotion writes whatever level the voice take happened to be at — 5dB under
    target on a real reel — and nothing between it and the gate touched that, so the
    delivered file failed its own loudness spec every time. Mastering must not cost a
    video generation: re-encoding h264 to fix audio throws away picture for nothing."""
    src = tmp_path / "raw.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=6",
         "-f", "lavfi", "-i", "sine=frequency=220:duration=6",
         "-af", "volume=-18dB", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(src)],
        check=True, capture_output=True,
    )
    before = probe(src)

    result = normalise(src, tmp_path / "final.mp4")

    # The gate's own verdict, not a restatement of it: mastering that lands 0.01dB over
    # the true-peak ceiling blocks the reel just as hard as one that is 5dB out, and
    # asking loudnorm for exactly the limit leaves nothing for its limiter to miss by.
    assert result.passed, result.reasons()
    assert abs(result.integrated_lufs - TARGET_LUFS) <= LUFS_TOLERANCE, result.reasons()
    after = probe(tmp_path / "final.mp4")
    assert after["width"] == before["width"] and after["height"] == before["height"]
    assert after["fps"] == before["fps"]
    assert abs(after["duration_s"] - before["duration_s"]) < 0.2
    # Bit-identical video, not merely same-shaped video: a re-encode would pass every
    # assertion above while quietly costing the reel a generation of picture quality.
    assert _video_md5(tmp_path / "final.mp4") == _video_md5(src)


@needs_ffmpeg
def test_normalising_preserves_the_source_byte_for_byte(tmp_path):
    src = _tone(tmp_path / "src.wav")
    before = sha256(src)
    normalise(src, tmp_path / "out.wav")
    assert sha256(src) == before


@needs_ffmpeg
def test_normalising_in_place_is_refused(tmp_path):
    src = _tone(tmp_path / "src.wav")
    with pytest.raises(MixError) as exc:
        normalise(src, src)
    assert "in place" in str(exc.value)


@needs_ffmpeg
def test_clipping_is_detected(tmp_path):
    hot = tmp_path / "hot.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         # ffmpeg's sine is not at full scale, so +12dB does not actually clip.
         "-i", "sine=frequency=220:duration=3", "-af", "volume=24dB", str(hot)],
        check=True, capture_output=True,
    )
    assert has_clipping(hot)
    assert not has_clipping(_tone(tmp_path / "safe.wav", gain_db=-20.0))


# -------------------------------------------------------------- black frames


@needs_ffmpeg
def test_a_normal_render_has_no_black_frames(tmp_path):
    assert find_black_frames(_clip(tmp_path / "grey.mp4"), 6.0) == []


@needs_ffmpeg
def test_an_all_black_render_is_caught(tmp_path):
    """What an ungranted Screen Recording permission actually produces."""
    black = find_black_frames(_clip(tmp_path / "black.mp4", colour="black"), 6.0)
    assert len(black) >= 10


# ------------------------------------------------------------------ delivery


@needs_ffmpeg
def test_probe_reports_what_was_delivered(tmp_path):
    info = probe(_clip(tmp_path / "clip.mp4"))
    assert info["width"] == 640 and info["height"] == 360
    assert info["fps"] == pytest.approx(30.0, abs=0.01)
    assert info["video_codec"] == "h264"
    assert info["audio_codec"] == "aac"
    assert len(info["sha256"]) == 64


@needs_ffmpeg
def test_poster_and_contact_sheet_are_written(tmp_path):
    clip = _clip(tmp_path / "clip.mp4")
    assert poster(clip, tmp_path / "poster.jpg", 2.0).stat().st_size > 0
    assert contact_sheet(clip, tmp_path / "sheet.jpg", 6.0).stat().st_size > 0


def _test_font(size: int = 34):
    """A real outline font when the machine has one, otherwise Pillow's default.

    The test is about bright text on a dark card, not about a specific typeface;
    hard-coding a macOS font path made the suite fail on Linux for no product reason.
    """
    from PIL import ImageFont

    for candidate in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow before the size argument existed
        return ImageFont.load_default()


@needs_ffmpeg
def test_a_dark_brand_card_is_not_mistaken_for_a_black_frame(tmp_path):
    """The CTA card sits on #0E1116 (mean luma ~17) with bright accent text. Testing
    mean luma alone condemns every CTA frame in the reel, which is exactly what an
    earlier version of this check did."""
    from PIL import Image, ImageDraw

    frames = tmp_path / "frames"
    frames.mkdir()
    card = Image.new("RGB", (640, 360), (14, 17, 22))
    draw = ImageDraw.Draw(card)
    font = _test_font()
    draw.text((40, 150), "cal.com/flowaudit/audit", fill=(55, 208, 166), font=font)
    for i in range(1, 61):
        card.save(frames / f"f{i:04d}.png")

    clip = tmp_path / "cta.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-framerate", "30", "-i", str(frames / "f%04d.png"),
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)],
        check=True, capture_output=True,
    )
    assert find_black_frames(clip, 2.0) == []
