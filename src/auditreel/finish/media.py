"""Small media probes shared by the finishing stage."""

from __future__ import annotations

import subprocess
from pathlib import Path


def ffprobe_duration(path: str | Path) -> float:
    """Container duration in seconds, read by ffprobe."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(proc.stdout.strip())
