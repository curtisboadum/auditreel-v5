# @status: green — dead-air analysis tests
# @issues: none
# @todo: none
#
# The protection rules carry the weight here. A cut inside the scroll segment does not
# just look wrong, it makes a spoken claim ("I went sixty deep") stop matching the
# footage underneath it.

"""Dead air is found, protected ranges are never touched, and the source is preserved."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from auditreel.finish.cutlist import (
    MAX_REMOVED_FRACTION,
    Cutlist,
    CutlistError,
    Range,
    apply_protection,
    audio_levels,
    build,
    find_dead_air,
    has_audio_stream,
    write_report,
)


def _auto_editor_works() -> bool:
    """`which` is not enough: a broken Homebrew binary still resolves but exits on a
    missing dylib before it can read a clip. Probe the binary we are about to trust."""
    executable = shutil.which("auto-editor")
    if executable is None:
        return False
    try:
        proc = subprocess.run(
            [executable, "--version"], capture_output=True, text=True, timeout=10,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


needs_auto_editor = pytest.mark.skipif(
    not _auto_editor_works(), reason="auto-editor unavailable or broken"
)

TB = 30


def _levels(pattern: list[tuple[float, float]]) -> list[float]:
    """Build a level series from (value, seconds) pairs."""
    out: list[float] = []
    for value, seconds in pattern:
        out.extend([value] * int(seconds * TB))
    return out


def test_a_long_silence_is_dead_air():
    levels = _levels([(0.5, 2), (0.0, 3), (0.5, 2)])
    gaps = find_dead_air(levels, TB)
    assert len(gaps) == 1
    assert gaps[0].start == pytest.approx(2.0, abs=0.1)
    assert gaps[0].end == pytest.approx(5.0, abs=0.1)


def test_a_natural_beat_is_not_dead_air():
    """Half a second of quiet is someone pausing, not a page loading."""
    assert find_dead_air(_levels([(0.5, 2), (0.0, 0.5), (0.5, 2)]), TB) == []


def test_a_trailing_silence_is_closed_off():
    gaps = find_dead_air(_levels([(0.5, 2), (0.0, 3)]), TB)
    assert len(gaps) == 1


def test_a_cut_inside_a_protected_range_is_refused():
    candidates = [Range(10.0, 12.0), Range(50.0, 52.0)]
    protected = [Range(0.0, 40.0, "search_to_absence")]
    kept, rejected = apply_protection(candidates, protected)
    assert [c.start for c in kept] == [50.0]
    assert "search_to_absence" in rejected[0]


def test_a_cut_merely_clipping_a_protected_edge_is_also_refused():
    """Trimming instead of dropping would still shorten the journey the narration
    describes, which is the thing being protected."""
    kept, rejected = apply_protection(
        [Range(39.0, 41.0)], [Range(0.0, 40.0, "search_to_absence")]
    )
    assert kept == []
    assert rejected


def test_the_cut_map_shifts_later_cuts_by_what_was_already_removed():
    cl = Cutlist(
        source=Path("x.mov"),
        source_duration_s=100.0,
        cuts=[Range(10.0, 12.0, "page_load_wait"), Range(50.0, 51.0, "page_load_wait")],
    )
    rows = cl.to_manifest()
    assert rows[0]["raw_start"] == 10.0 and rows[0]["edit_start"] == 10.0
    # The second cut sits 2s earlier on the edit timeline, because the first is gone.
    assert rows[1]["raw_start"] == 50.0 and rows[1]["edit_start"] == 48.0


def test_removing_most_of_the_recording_is_refused(monkeypatch):
    """A capture that is mostly silence went wrong; cutting it down would hide that."""
    monkeypatch.setattr(
        "auditreel.finish.cutlist.audio_levels",
        lambda *a, **k: _levels([(0.5, 2), (0.0, 20)]),
    )
    with pytest.raises(CutlistError) as exc:
        build(Path("x.mov"), duration_s=22.0, protected=[], has_audio=True)
    assert "went wrong" in str(exc.value)
    assert f"{MAX_REMOVED_FRACTION:.0%}" in str(exc.value)


def test_a_recording_with_no_audio_track_yields_no_cuts_rather_than_an_error():
    """The Playwright capture lane records video only, and a screen recording with no
    audio has no audio dead air to find. That is a well-defined answer — no cuts — not
    a failure. Raising here made the whole v5 seam unbuildable from its only working
    capture lane, and the reason never reached the operator."""
    cl = build(Path("silent.mov"), duration_s=81.2, protected=[], has_audio=False)

    assert cl.cuts == []
    assert cl.removed_fraction == 0.0
    # Silence about why nothing was cut is how "no cuts" gets read as "nothing to cut".
    assert any("no audio track" in note for note in cl.rejected)


def test_a_soundless_recording_is_detected_from_the_file_itself(tmp_path):
    """`build` must not need to be told; a caller that forgets is the caller that hits
    the crash this replaced."""
    clip = tmp_path / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "color=c=gray:s=320x180:d=3:r=30", "-c:v", "libx264", str(clip)],
        check=True, capture_output=True,
    )
    assert has_audio_stream(clip) is False
    assert build(clip, duration_s=3.0, protected=[]).cuts == []


def test_report_records_what_was_refused_as_well_as_what_was_cut(tmp_path):
    cl = Cutlist(
        source=Path("x.mov"),
        source_duration_s=100.0,
        cuts=[Range(10.0, 12.0, "page_load_wait")],
        protected=[Range(0.0, 5.0, "cold_open")],
        rejected=["1.00-2.00s left intact: inside protected range 'cold_open'"],
    )
    data = json.loads(write_report(cl, tmp_path / "cutlist.json").read_text())
    assert data["removed_s"] == 2.0
    assert data["refused"]
    assert data["protected"][0]["label"] == "cold_open"


# ------------------------------------------------------------- real binary


@needs_auto_editor
def test_auto_editor_analyses_a_real_clip_without_writing_one(tmp_path):
    """`levels` is read-only by construction: it has no output parameter, so this path
    physically cannot modify or replace the master."""
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", "color=c=gray:s=320x180:d=6:r=30",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
         "-af", "volume=enable='between(t,2,4)':volume=0",
         "-c:v", "libx264", "-c:a", "aac", "-shortest", str(clip)],
        check=True, capture_output=True,
    )
    before = clip.read_bytes()

    levels = audio_levels(clip, timebase=TB)
    assert len(levels) > 100

    gaps = find_dead_air(levels, TB, threshold=0.04)
    assert any(g.start > 1.0 and g.end < 5.0 for g in gaps), [
        (round(g.start, 2), round(g.end, 2)) for g in gaps
    ]
    assert clip.read_bytes() == before, "analysis must never modify the source"
