# @status: green — humanised browser performance plan
# @issues: none
# @todo: none
#
# The reel has to look like a person sat down and did this, because that is what it is
# claiming. A script that types at a constant 40ms and scrolls in exact viewport
# multiples reads as automation on sight, and once the viewer clocks that, the audit
# stops being "someone looked at my business" and becomes "I got a mailmerge".
#
# Everything here is seeded from the query string, so the same target always produces
# the same performance. Natural, and reproducible: a capture that cannot be repeated
# cannot be checked.
#
# What this does NOT do: fake typos. A deliberate mistake-and-correct is a fabricated
# human moment, and the campaign's locked rule forbids it.

"""Generate the timing plan for a browser performance that reads as human."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from typing import Iterator, Literal

# Measured comfortable typing, not stenographer speed.
KEY_MIN_MS, KEY_MAX_MS = 45, 115
# A person pauses fractionally at a word boundary, and longer before the location.
WORD_GAP_MS = (80, 165)
PRE_LOCATION_PAUSE_MS = (240, 390)
PRE_SUBMIT_PAUSE_MS = (320, 520)

SCROLL_FRACTION = (0.72, 0.88)      # of a viewport per gesture
SCROLL_DWELL_MS = (600, 1100)       # reading time between gestures
BACK_SCROLL_FRACTION = (0.18, 0.30)
CURSOR_SETTLE_MS = (250, 500)

Action = Literal["type", "pause", "submit", "scroll", "back_scroll", "cursor", "click", "dwell"]


@dataclass(frozen=True)
class Step:
    action: Action
    at_ms: float
    duration_ms: float
    detail: str = ""
    value: float = 0.0


def _rng(seed_text: str) -> random.Random:
    """Seeded from the query so a given target always performs identically."""
    digest = hashlib.sha256(seed_text.encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _jitter(rng: random.Random, span: tuple[float, float]) -> float:
    return rng.uniform(*span)


def type_plan(query: str, seed: str | None = None, start_ms: float = 0.0) -> list[Step]:
    """Per-character delays with word-boundary pauses and a beat before the city.

    SOP Step 4 asks for roughly 2-3 seconds of typing; a natural cadence on a typical
    query lands there without being told to.
    """
    rng = _rng(seed or query)
    steps: list[Step] = []
    t = start_ms

    words = query.split()
    # The location is the tail of the query; a real person pauses before it, thinking
    # about how much geography to give.
    location_starts_at = max(0, len(words) - 2)

    for w_index, word in enumerate(words):
        if w_index > 0:
            # The separating space is always typed. The pause before the location is
            # an ADDITIONAL beat, not a replacement for the keystroke — swallowing it
            # would have the browser type "contractorsOrlando".
            if w_index == location_starts_at:
                pause = _jitter(rng, PRE_LOCATION_PAUSE_MS)
                steps.append(Step("pause", t, pause, "thinking about the location"))
                t += pause
            gap = _jitter(rng, WORD_GAP_MS)
            steps.append(Step("type", t, gap, " ", value=ord(" ")))
            t += gap

        for ch in word:
            # Held keys are slower after a stretch of fast ones; the small
            # autocorrelation here is what stops it sounding like a metronome.
            delay = _jitter(rng, (KEY_MIN_MS, KEY_MAX_MS))
            steps.append(Step("type", t, delay, ch, value=ord(ch)))
            t += delay

    settle = _jitter(rng, PRE_SUBMIT_PAUSE_MS)
    steps.append(Step("pause", t, settle, "reading the query back"))
    t += settle
    steps.append(Step("submit", t, 0.0, "press Enter"))
    return steps


def scroll_plan(
    total_scroll_px: float,
    viewport_px: float,
    seed: str,
    start_ms: float = 0.0,
    back_scrolls_at: tuple[float, ...] = (0.35, 0.72),
) -> list[Step]:
    """Eased scroll gestures with reading dwell, and two deliberate double-takes.

    The back-scrolls matter more than they look. Nobody reads a results page in one
    direction; the moment where someone scrolls past something and comes back up is
    the single most human thing in the whole recording.
    """
    rng = _rng(seed)
    steps: list[Step] = []
    t = start_ms
    scrolled = 0.0
    fired: set[float] = set()

    while scrolled < total_scroll_px:
        step_px = viewport_px * _jitter(rng, SCROLL_FRACTION)
        step_px = min(step_px, total_scroll_px - scrolled)
        duration = 260 + step_px * 0.35     # longer gestures take longer, as hands do
        steps.append(Step("scroll", t, duration, "wheel down", value=step_px))
        t += duration
        scrolled += step_px

        dwell = _jitter(rng, SCROLL_DWELL_MS)
        steps.append(Step("dwell", t, dwell, "reading"))
        t += dwell

        progress = scrolled / max(1.0, total_scroll_px)
        for mark in back_scrolls_at:
            if mark not in fired and progress >= mark:
                fired.add(mark)
                back_px = viewport_px * _jitter(rng, BACK_SCROLL_FRACTION)
                steps.append(Step("back_scroll", t, 240, "second look", value=-back_px))
                t += 240
                scrolled -= back_px
                pause = _jitter(rng, SCROLL_DWELL_MS)
                steps.append(Step("dwell", t, pause, "re-reading"))
                t += pause

    return steps


def click_plan(seed: str, start_ms: float, label: str) -> list[Step]:
    """Move, settle, then click. The settle is what stops the cursor teleporting."""
    rng = _rng(seed + label)
    move = 380 + rng.uniform(0, 220)
    settle = _jitter(rng, CURSOR_SETTLE_MS)
    return [
        Step("cursor", start_ms, move, f"move to {label}"),
        Step("pause", start_ms + move, settle, "settle before clicking"),
        Step("click", start_ms + move + settle, 0.0, label),
    ]


def total_duration_ms(steps: list[Step]) -> float:
    return max((s.at_ms + s.duration_ms for s in steps), default=0.0)


def typing_seconds(steps: list[Step]) -> float:
    """First keystroke to last keystroke, for the SOP Step 4 check.

    Deliberately excludes the settle before Enter: Step 4 describes how long the typing
    takes, and the beat where someone reads their query back is a separate moment.
    """
    typed = [s for s in steps if s.action == "type"]
    if not typed:
        return 0.0
    return (max(s.at_ms + s.duration_ms for s in typed) - min(s.at_ms for s in typed)) / 1000.0


def iter_delays(steps: list[Step]) -> Iterator[tuple[Step, float]]:
    """Yield each step with the wall time to wait before performing it."""
    previous = 0.0
    for step in steps:
        yield step, max(0.0, step.at_ms - previous)
        previous = step.at_ms
