# @status: green — recording/event-log clock reconciliation (plan section 3b)
# @issues: none
# @todo: none
#
# The screen recorder and the DOM event log run on independent clocks. `screencapture`
# starts when the OS gets around to it, not when the shell command returns, and that
# slack is hundreds of milliseconds — comfortably more than the +/-250ms cue tolerance
# the SOP demands. Binding cues without reconciling the two is how a circle appears
# before the word that motivates it.
#
# So the page flashes its own background at a known event-log timestamp, and the
# recording is searched for that flash. The difference is the offset.
#
# Two flashes, head and tail. One gives an offset; two also prove the clocks did not
# drift apart during the capture. If they disagree by more than a frame, the run stops:
# there is no such thing as a partially trustworthy timeline.

"""Locate sync flashes in a recording and derive the capture-to-recording offset."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

# The flash is a full-viewport white frame held for two frames. Two rather than one
# because a single frame can land between sampled frames on a variable-rate recording.
FLASH_HOLD_FRAMES = 2

# The marker is DARK by default, not white. Every page this pipeline records is a
# Google page, and Google pages sit around luma 230; a white overlay on one clears
# it by about five units against a detection threshold of forty. The first live
# Example capture recorded both markers perfectly and found neither.
# "auto" measures the page and paints the opposite. A single fixed colour cannot
# work across one session: this pipeline's captures visit Google Search rendering
# in dark theme (luma ~51) and a Maps profile rendering white (~230), so whichever
# colour is chosen is invisible against one of them.
DEFAULT_FLASH_COLOUR = "auto"

FLASH_JS = """
(() => {
  const requested = '%s';
  let colour = requested;
  if (requested === 'auto') {
    // A transparent background is not a dark one. Google Maps leaves body at
    // rgba(0,0,0,0) over a white canvas; reading that as black picks a white
    // marker for a white page, which is how the tail marker scored 28 against a
    // threshold of 40 and was lost.
    const read = el => {
      if (!el) return null;
      const p = ((getComputedStyle(el).backgroundColor || '').match(/[\\d.]+/g) || [])
        .map(Number);
      if (p.length < 3) return null;
      if (p.length >= 4 && p[3] < 0.5) return null;
      return 0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2];
    };
    let luma = read(document.body);
    if (luma === null) luma = read(document.documentElement);
    if (luma === null) luma = 255;   // an unpainted browser canvas is white
    colour = luma > 128 ? '#000' : '#fff';
  }
  const el = document.createElement('div');
  el.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:' + colour + ';';
  document.documentElement.appendChild(el);
  const t = performance.timeOrigin + performance.now();
  setTimeout(() => el.remove(), %d);
  return t;
})()
"""

MAX_DRIFT_FRAMES = 1
MIN_CONFIDENCE = 0.9

# A screen recording opens on the compositor's first paint and settles to the page's
# own background within a few frames. That transition is an artifact of the recorder
# starting, never a marker — and in the live Example capture it scored 187.8 and
# out-ranked a genuine flash. Markers are always fired after a deliberate settle, so
# nothing real is lost by ignoring the lead-in.
LEAD_IN_S = 0.5


class TimebaseUnresolved(Exception):
    """Raised when the offset cannot be established. Never fall back to a guess."""


@dataclass(frozen=True)
class Flash:
    """A detected flash in the recording."""

    frame: int
    time_s: float
    luma: float
    prominence: float


@dataclass(frozen=True)
class Timebase:
    offset_ms: float
    confidence: float
    drift_frames: float
    method: str = "luma_flash_v1"

    def to_manifest(self) -> dict:
        return {
            "offset_ms": round(self.offset_ms, 2),
            "confidence": round(self.confidence, 4),
            "drift_frames": round(self.drift_frames, 3),
            "method": self.method,
        }


def flash_script(hold_ms: int = 70, colour: str = DEFAULT_FLASH_COLOUR) -> str:
    """JavaScript that flashes the viewport and returns the wall-clock time it did so.

    `colour` exists so the marker can contrast with whatever is behind it. It must
    be far from the page's own luma in one direction or the other; matching it is
    the same as not flashing at all.
    """
    return FLASH_JS % (colour, hold_ms)


def frame_luma_series(video: Path) -> list[tuple[float, float]]:
    """Mean luma per frame, as (timestamp, luma). Uses ffmpeg's signalstats so the
    detection depends on decoded pixels rather than on anything we assume about them."""
    # `movie=...,signalstats` with no stream selector: a screen recording has no audio
    # track, and asking for v+a fails the whole graph. `pts_time` rather than the
    # deprecated `pkt_pts_time`, which returns nothing on ffmpeg 8.
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error", "-f", "lavfi",
            f"movie={video},signalstats",
            "-show_entries", "frame=pts_time:frame_tags=lavfi.signalstats.YAVG",
            "-of", "json",
        ],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise TimebaseUnresolved(f"could not read luma from {video}: {proc.stderr[:200]}")

    frames = json.loads(proc.stdout).get("frames", [])
    series: list[tuple[float, float]] = []
    for i, f in enumerate(frames):
        tags = f.get("tags", {})
        yavg = tags.get("lavfi.signalstats.YAVG")
        if yavg is None:
            continue
        ts = f.get("pts_time") or f.get("pkt_pts_time")
        series.append((float(ts) if ts is not None else float(i), float(yavg)))
    return series


def find_flashes(series: list[tuple[float, float]], expected: int = 2) -> list[Flash]:
    """Find isolated luma spikes in either direction.

    A flash is a frame far from its local neighbourhood, not merely a bright or dark
    one — a white results page is bright all the way through, and a navigation can
    hold a dark frame for a while. Direction is not assumed: against Google's white
    pages the marker is darker than its surroundings, and requiring "brighter" is
    what made both markers of the first live Example capture undetectable.

    Picking the wrong pair remains safe rather than silent: `resolve` compares the
    two offsets and stops the run if they disagree by more than a frame.
    """
    if len(series) < 5:
        raise TimebaseUnresolved("recording too short to contain sync flashes")

    lumas = [y for _, y in series]
    window = max(5, len(series) // 40)

    def median(values: list[float]) -> float | None:
        return sorted(values)[len(values) // 2] if values else None

    candidates: list[Flash] = []
    for i, (ts, y) in enumerate(series):
        if ts < LEAD_IN_S:
            continue
        lo = max(0, i - window)
        hi = min(len(series), i + window + 1)
        before = median([lumas[j] for j in range(lo, i - FLASH_HOLD_FRAMES)])
        after = median([lumas[j] for j in range(i + FLASH_HOLD_FRAMES + 1, hi)])
        sides = [s for s in (before, after) if s is not None]
        if not sides:
            continue
        # A marker is a brief excursion that RETURNS, so it stands apart from the
        # frames on both sides of it. A navigation is a step: it differs from the
        # side it came from and matches the side it went to. Taking the smaller of
        # the two distances scores the flash and discards the step.
        prominence = min(abs(y - s) for s in sides)
        if prominence > 40:
            candidates.append(Flash(frame=i, time_s=ts, luma=y, prominence=prominence))

    # Collapse each multi-frame flash to its brightest frame.
    collapsed: list[Flash] = []
    for c in sorted(candidates, key=lambda f: f.frame):
        if collapsed and c.frame - collapsed[-1].frame <= FLASH_HOLD_FRAMES + 1:
            if c.prominence > collapsed[-1].prominence:
                collapsed[-1] = c
            continue
        collapsed.append(c)

    if len(collapsed) < expected:
        raise TimebaseUnresolved(
            f"found {len(collapsed)} sync flash(es), expected {expected}. "
            "Without both markers the offset is a guess, and a guessed offset puts "
            "highlights on the wrong words."
        )
    return sorted(collapsed, key=lambda f: f.prominence, reverse=True)[:expected]


def resolve(
    video: Path,
    head_event_ms: float,
    tail_event_ms: float,
    fps: float,
) -> Timebase:
    """Derive the offset from two flashes, and refuse if the clocks disagree.

    `*_event_ms` are wall-clock milliseconds recorded by the page when it flashed.
    """
    flashes = sorted(find_flashes(frame_luma_series(video)), key=lambda f: f.time_s)
    head, tail = flashes[0], flashes[1]

    # Both offsets map "page said it flashed" onto "recording shows the flash".
    head_offset = head.time_s * 1000 - head_event_ms
    tail_offset = tail.time_s * 1000 - tail_event_ms

    drift_ms = tail_offset - head_offset
    drift_frames = drift_ms / (1000.0 / fps)

    if abs(drift_frames) > MAX_DRIFT_FRAMES:
        raise TimebaseUnresolved(
            f"head and tail sync flashes disagree by {drift_frames:.2f} frames "
            f"({drift_ms:.0f}ms); limit is {MAX_DRIFT_FRAMES}. The recording and the "
            "event log drifted apart, so no single offset describes this capture."
        )

    # Confidence tracks how cleanly the dimmer of the two flashes stood out; a marker
    # that barely cleared the threshold is not one to bind a whole reel to.
    weakest = min(head.prominence, tail.prominence)
    confidence = min(1.0, weakest / 120.0)
    if confidence < MIN_CONFIDENCE:
        raise TimebaseUnresolved(
            f"sync flash detection confidence {confidence:.2f} below {MIN_CONFIDENCE}; "
            "the markers were not distinct enough to trust."
        )

    return Timebase(
        offset_ms=(head_offset + tail_offset) / 2,
        confidence=confidence,
        drift_frames=drift_frames,
    )


def apply_offset(event_ms: float, tb: Timebase) -> float:
    """Convert a page event time into a position on the recording timeline, in seconds."""
    return (event_ms + tb.offset_ms) / 1000.0
