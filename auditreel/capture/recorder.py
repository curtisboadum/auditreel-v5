# @status: green — screen recording lifecycle bound to one window
# @issues: none
# @todo: none
#
# Claude's browser pane cannot write images to disk, which killed two previous runs.
# The way through is macOS `screencapture -v`, aimed at the bounds of one Chrome window
# and nothing else. Never the whole screen: the desktop behind the browser is the
# operator's, and a reel that leaks it is worse than a reel that never got made.
#
# TCC preflight runs first and checks the recorder produces non-black frames, because
# an ungranted Screen Recording permission fails by silently recording a black
# rectangle — a failure that looks like success until the render.

"""Record one Chrome window to disk, with a permission check that actually checks."""

from __future__ import annotations

import json
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

# Imported rather than restated: the TCC preflight and the delivery check are asking
# the same question ("is this frame actually black?"), and two copies of the answer
# would drift the moment one of them was tuned.
from auditreel.finish.mix import MIN_BRIGHT_FRACTION as MIN_BRIGHT_PIXEL_FRACTION
from auditreel.finish.mix import MIN_MEAN_LUMA


class RecorderError(Exception):
    pass


class PermissionDenied(RecorderError):
    pass


@dataclass(frozen=True)
class WindowBounds:
    x: int
    y: int
    width: int
    height: int

    def as_region(self) -> str:
        return f"{self.x},{self.y},{self.width},{self.height}"


@dataclass
class Recording:
    path: Path
    bounds: WindowBounds
    started_at_ms: float
    _proc: subprocess.Popen


def bounds_script(title_contains: str = "") -> str:
    """The AppleScript that reads a Chrome window's bounds.

    Split out from the call so the generated source can be compiled in a test.
    With no title this must be a bare `first window` — `first window 1` is not
    valid AppleScript and fails to parse before it ever reaches Chrome.
    """
    if title_contains:
        escaped = title_contains.replace("\\", "\\\\").replace('"', '\\"')
        predicate = f' whose name contains "{escaped}"'
    else:
        predicate = ""
    return f"""
    tell application "Google Chrome"
        if (count of windows) = 0 then error "no Chrome windows open"
        set w to first window{predicate}
        set b to bounds of w
        return (item 1 of b as text) & "," & (item 2 of b as text) & "," & ¬
               (item 3 of b as text) & "," & (item 4 of b as text)
    end tell
    """


def chrome_window_bounds(title_contains: str = "") -> WindowBounds:
    """Bounds of the frontmost Chrome window, optionally one matching a title.

    Matching on title keeps the recorder aimed at the audit tab when other Chrome
    windows are open, rather than whichever window happens to be in front.
    """
    script = bounds_script(title_contains)
    proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RecorderError(f"could not read Chrome window bounds: {proc.stderr.strip()}")

    x1, y1, x2, y2 = (int(v) for v in proc.stdout.strip().split(","))
    return WindowBounds(x=x1, y=y1, width=x2 - x1, height=y2 - y1)


def _frame_stats(image: Path) -> tuple[float, float]:
    """Mean luma and the fraction of pixels above a visibility floor."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-f", "lavfi",
         f"movie={image},signalstats",
         "-show_entries", "frame_tags=lavfi.signalstats.YAVG,lavfi.signalstats.YMAX",
         "-of", "json"],
        capture_output=True, text=True, check=True,
    )
    frames = json.loads(proc.stdout).get("frames", [])
    if not frames:
        raise RecorderError(f"could not read {image}")
    tags = frames[0].get("tags", {})
    yavg = float(tags.get("lavfi.signalstats.YAVG", 0))
    ymax = float(tags.get("lavfi.signalstats.YMAX", 0))
    # YMAX stands in for "something bright exists"; a black frame has neither.
    return yavg, ymax / 255.0


def tcc_preflight(bounds: WindowBounds, scratch: Path) -> None:
    """Prove the recorder can actually see the screen before the run starts.

    Screen Recording denial does not raise — it yields black frames. Checking for
    content is the only way to tell the difference, and it must happen while there is
    still time to fix it.
    """
    scratch.parent.mkdir(parents=True, exist_ok=True)
    probe = scratch.parent / "tcc-probe.png"
    proc = subprocess.run(
        ["screencapture", "-x", "-R", bounds.as_region(), str(probe)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 or not probe.exists():
        raise PermissionDenied(
            f"screencapture failed: {proc.stderr.strip() or 'no output written'}"
        )

    mean, bright = _frame_stats(probe)
    probe.unlink(missing_ok=True)

    if mean < MIN_MEAN_LUMA or bright < MIN_BRIGHT_PIXEL_FRACTION:
        raise PermissionDenied(
            f"screen capture produced an effectively black frame "
            f"(mean luma {mean:.1f}, brightest {bright:.2f}). This is what Screen "
            "Recording denial looks like: the command succeeds and the pixels are "
            "empty. Grant it in System Settings > Privacy & Security > Screen "
            "Recording, then re-run."
        )


def start(path: Path, bounds: WindowBounds, show_clicks: bool = True) -> Recording:
    """Begin recording the given region. Returns once the recorder is actually running.

    `show_clicks` draws the OS click indicator, which reads as a real cursor doing real
    things rather than an overlay added later.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    args = ["screencapture", "-v", "-R", bounds.as_region()]
    if show_clicks:
        args.append("-k")
    args.append(str(path))

    started = time.time() * 1000
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    # screencapture takes a moment to attach; returning before then means the first
    # actions of the performance happen off-camera.
    deadline = time.time() + 5.0
    while time.time() < deadline:
        if proc.poll() is not None:
            err = (proc.stderr.read() or b"").decode(errors="replace")
            raise RecorderError(f"recorder exited immediately: {err.strip()}")
        if path.exists() and path.stat().st_size > 0:
            break
        time.sleep(0.1)
    else:
        raise RecorderError("recorder did not start writing within 5s")

    return Recording(path=path, bounds=bounds, started_at_ms=started, _proc=proc)


def stop(rec: Recording, timeout_s: float = 30.0) -> Path:
    """Stop cleanly so the container is finalised. A killed recorder leaves a file that
    ffprobe cannot read, which loses the whole capture."""
    if rec._proc.poll() is None:
        rec._proc.send_signal(signal.SIGINT)
        try:
            rec._proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            rec._proc.terminate()
            rec._proc.wait(timeout=10)
            raise RecorderError("recorder did not finalise the file in time")

    if not rec.path.exists() or rec.path.stat().st_size == 0:
        raise RecorderError(f"recording is empty: {rec.path}")
    return rec.path


def probe(path: Path) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=width,height,r_frame_rate", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(proc.stdout)
    stream = next((s for s in data.get("streams", []) if "width" in s), {})
    rate = stream.get("r_frame_rate", "0/1")
    num, _, den = rate.partition("/")
    fps = float(num) / float(den or 1)
    return {
        "duration_s": float(data.get("format", {}).get("duration", 0.0)),
        "width": stream.get("width"),
        "height": stream.get("height"),
        "fps": fps,
    }
