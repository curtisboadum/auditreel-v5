# @status: green — music bed and SFX synthesis tests
# @issues: none
# @todo: none
#
# Determinism is the load-bearing property: the same run must produce byte-identical
# audio, or the render hash means nothing and a "no change after repair" check (SOP
# Step 52) can never fire correctly.

"""The bed is quiet, correctly shaped, and identical every time."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from auditreel.finish.audio_bed import (
    BED_GAIN_DB,
    SFX_GAIN_DB,
    build_all,
    synth_bed,
    synth_click,
    synth_whoosh,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")


def _duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def _peak_db(path: Path) -> float:
    out = subprocess.run(
        ["ffmpeg", "-v", "info", "-i", str(path), "-af", "volumedetect",
         "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    for line in out.stderr.splitlines():
        if "max_volume" in line:
            return float(line.split("max_volume:")[1].strip().split()[0])
    raise AssertionError(f"no max_volume in ffmpeg output for {path}")


@needs_ffmpeg
def test_bed_matches_the_requested_duration(tmp_path):
    bed = synth_bed(tmp_path / "audio" / "bed.wav", 20.0)
    assert abs(_duration(bed) - 20.0) < 0.05


@needs_ffmpeg
def test_bed_is_byte_identical_when_regenerated(tmp_path):
    """Without this, the render hash is noise and SOP Step 52's no-progress detector
    can never distinguish a real repair from a re-encode."""
    a = synth_bed(tmp_path / "a" / "bed.wav", 8.0)
    b = synth_bed(tmp_path / "b" / "bed.wav", 8.0)
    assert a.read_bytes() == b.read_bytes()


@needs_ffmpeg
def test_bed_never_approaches_full_scale(tmp_path):
    """The gain that puts it under the narration is applied at mix time, but the
    source must already have headroom or that gain cannot rescue it."""
    bed = synth_bed(tmp_path / "audio" / "bed.wav", 8.0)
    assert _peak_db(bed) < -1.0


@needs_ffmpeg
def test_bed_carries_no_percussive_transient(tmp_path):
    """SOP Step 42 forbids distracting percussion. A pad has no sharp onsets, so its
    peak and its mean stay close together; a beat would separate them."""
    bed = synth_bed(tmp_path / "audio" / "bed.wav", 12.0)
    out = subprocess.run(
        ["ffmpeg", "-v", "info", "-i", str(bed), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    peak = mean = None
    for line in out.stderr.splitlines():
        if "max_volume" in line:
            peak = float(line.split("max_volume:")[1].strip().split()[0])
        if "mean_volume" in line:
            mean = float(line.split("mean_volume:")[1].strip().split()[0])
    assert peak is not None and mean is not None
    assert peak - mean < 20.0, f"crest factor {peak - mean:.1f} dB looks percussive"


@needs_ffmpeg
def test_sfx_are_short_enough_to_be_punctuation(tmp_path):
    click = synth_click(tmp_path / "audio" / "click.wav")
    whoosh = synth_whoosh(tmp_path / "audio" / "whoosh.wav")
    assert _duration(click) < 0.10
    assert _duration(whoosh) < 0.60


@needs_ffmpeg
def test_build_all_returns_a_manifest_fragment_with_relative_paths(tmp_path):
    frag = build_all(tmp_path, 15.0)
    assert frag["bed"]["gain_db"] == BED_GAIN_DB
    assert frag["bed"]["generated"] is True
    assert not Path(frag["bed"]["path"]).is_absolute()
    for kind, spec in frag["available_sfx"].items():
        assert spec["gain_db"] == SFX_GAIN_DB[kind]
        assert (tmp_path / spec["path"]).exists()


def test_bed_gain_leaves_the_narration_clearly_on_top():
    """Step 42: music clearly below narration. Narration lands at -16 LUFS."""
    assert BED_GAIN_DB <= -28.0


def test_every_sfx_is_quieter_than_the_narration():
    assert all(g <= -12.0 for g in SFX_GAIN_DB.values())
