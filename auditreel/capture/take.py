# @status: green — turn a raw session recording into a verified one
# @issues: none
# @todo: none
#
# A take used to be accepted on the capture script's exit code, which only reports
# that the browser reached the end of the sequence. Whether the recording can
# actually carry cues is a different question, answered by decoding it.
#
# All four of the first Example takes exited 0 and were unusable — white markers on
# white pages, a marker lost to a navigation step, a marker lost to the opening
# paint. Each was discovered long after the browser had closed, and one good take
# was deleted in the meantime to make room for the next attempt. So verification
# runs immediately, and nothing is cleared until a take has passed.

"""Transcode a session recording and prove it can carry a timeline."""

from __future__ import annotations

import subprocess
from pathlib import Path

from auditreel.capture import timebase


class TakeUnusable(Exception):
    """Raised when a recording cannot carry cues. Never downgraded to a warning."""


def newest_recording(directory: Path, suffix: str = ".webm") -> Path:
    """The most recent raw recording in `directory`.

    Raises rather than returning None: a caller handed None would happily "verify"
    nothing and report a pass.
    """
    files = sorted(Path(directory).glob(f"*{suffix}"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise TakeUnusable(f"no {suffix} recording in {directory}")
    return files[-1]


def transcode(src: Path, dst: Path, fps: int = 30) -> Path:
    """VP8 session capture to h264 at the render frame rate."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src),
         "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", "-r", str(fps), str(dst)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise TakeUnusable(f"could not transcode {src.name}: {proc.stderr[:300]}")
    return dst


def verify(mov: Path, head_event_ms: float, tail_event_ms: float,
           fps: int = 30) -> timebase.Timebase:
    """Resolve the timebase, or refuse the take.

    This is the independent check on the capture: the session that produced the
    recording has no say in whether it passed.
    """
    try:
        return timebase.resolve(mov, head_event_ms, tail_event_ms, fps=float(fps))
    except timebase.TimebaseUnresolved as exc:
        raise TakeUnusable(str(exc)) from exc


def prepare(raw_dir: Path, out_mov: Path, head_event_ms: float,
            tail_event_ms: float, fps: int = 30) -> tuple[Path, timebase.Timebase]:
    """Newest recording -> transcoded -> verified. Raises TakeUnusable on any step."""
    raw = newest_recording(raw_dir)
    mov = transcode(raw, out_mov, fps=fps)
    return mov, verify(mov, head_event_ms, tail_event_ms, fps=fps)
