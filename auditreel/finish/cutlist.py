# @status: green — dead-air analysis, upstream of the manifest
# @issues: none
# @todo: none
#
# Auto-editor 31.3.2, wrapped per the brain's toolchain policy: preview first, source
# preserved, protected ranges honoured, removal capped, and never an in-place edit.
#
# It runs BEFORE the manifest is built, not after the render. That ordering is the
# whole point. Every temporal and scroll-depth claim in the narration ("I went sixty
# deep") is measured against the raw recording, so if cuts were applied afterwards the
# spoken claim and the footage would quietly stop describing the same thing.
#
# What gets cut: page-load waits and the head/tail. What never gets cut: the
# search-to-scroll-to-absence segment, the cold open, the CTA, and any moment a
# narration sentence points at.

"""Find removable dead air with auto-editor, bounded by protected ranges."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# A capture that is more than a third dead air is a capture that went wrong; cutting it
# down silently would hide that.
MAX_REMOVED_FRACTION = 0.35
# Below this, a gap is a natural beat rather than dead air, and removing it makes the
# performance feel clipped.
MIN_GAP_S = 0.9


class CutlistError(Exception):
    pass


@dataclass(frozen=True)
class Range:
    start: float
    end: float
    label: str = ""

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def overlaps(self, other: "Range") -> bool:
        return self.start < other.end and other.start < self.end


@dataclass
class Cutlist:
    source: Path
    source_duration_s: float
    cuts: list[Range] = field(default_factory=list)
    protected: list[Range] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)

    @property
    def removed_s(self) -> float:
        return sum(c.duration for c in self.cuts)

    @property
    def removed_fraction(self) -> float:
        return self.removed_s / max(1e-9, self.source_duration_s)

    def to_manifest(self) -> list[dict]:
        """Cut map entries: raw span in, zero-length edit span out."""
        out = []
        shift = 0.0
        for cut in sorted(self.cuts, key=lambda c: c.start):
            out.append({
                "raw_start": round(cut.start, 3),
                "raw_end": round(cut.end, 3),
                "edit_start": round(cut.start - shift, 3),
                "edit_end": round(cut.start - shift, 3),
                "reason": cut.label or "page_load_wait",
            })
            shift += cut.duration
        return out


def audio_levels(video: Path, timebase: int = 30) -> list[float]:
    """Per-chunk loudness from auto-editor's own analyzer. Read-only: `levels` cannot
    write an output file, so this path can never touch the master."""
    proc = subprocess.run(
        ["auto-editor", "levels", str(video), "--edit", "audio", "-tb", str(timebase)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise CutlistError(f"auto-editor levels failed: {proc.stderr.strip()[:300]}")

    values: list[float] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("@"):
            continue
        try:
            values.append(float(line))
        except ValueError:
            continue
    if not values:
        raise CutlistError("auto-editor produced no level data")
    return values


def has_audio_stream(video: Path) -> bool:
    """Whether there is anything for the level analyser to measure at all."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=index", "-of", "csv=p=0", str(video)],
        capture_output=True, text=True,
    )
    return proc.returncode == 0 and bool(proc.stdout.strip())


def preview(video: Path, threshold: float = 0.04) -> str:
    """auto-editor's own preview. Recorded in the run for the audit trail; the cut
    decisions themselves come from `levels`, which is inspectable."""
    proc = subprocess.run(
        ["auto-editor", str(video), "--edit", f"audio:threshold={threshold}", "--preview"],
        capture_output=True, text=True,
    )
    return proc.stdout + proc.stderr


def find_dead_air(
    levels: list[float],
    timebase: int,
    threshold: float = 0.04,
    min_gap_s: float = MIN_GAP_S,
) -> list[Range]:
    """Contiguous runs below threshold, longer than a natural beat."""
    ranges: list[Range] = []
    run_start: int | None = None

    for i, level in enumerate([*levels, threshold + 1.0]):  # sentinel closes a trailing run
        if level < threshold:
            if run_start is None:
                run_start = i
        elif run_start is not None:
            start_s, end_s = run_start / timebase, i / timebase
            if end_s - start_s >= min_gap_s:
                ranges.append(Range(start_s, end_s, "page_load_wait"))
            run_start = None
    return ranges


def apply_protection(candidates: list[Range], protected: list[Range]) -> tuple[list[Range], list[str]]:
    """Drop any candidate that touches a protected range.

    Trimming rather than dropping was the obvious alternative, and it is wrong: a cut
    that clips the edge of the scroll segment still shortens the journey the narration
    describes.
    """
    kept, rejected = [], []
    for c in candidates:
        hit = next((p for p in protected if c.overlaps(p)), None)
        if hit:
            rejected.append(
                f"{c.start:.2f}-{c.end:.2f}s left intact: inside protected range {hit.label!r}"
            )
        else:
            kept.append(c)
    return kept, rejected


def build(
    video: Path,
    duration_s: float,
    protected: list[Range],
    threshold: float = 0.04,
    timebase: int = 30,
    has_audio: bool | None = None,
) -> Cutlist:
    """Analyse and decide, without writing a single frame."""
    # The Playwright capture lane records video only. A screen recording with no audio
    # has no audio dead air to find, which is an answer rather than a failure — but it
    # is one that has to be written down, or "no cuts" reads as "nothing to cut".
    if not (has_audio_stream(video) if has_audio is None else has_audio):
        return Cutlist(
            source=video,
            source_duration_s=duration_s,
            cuts=[],
            protected=protected,
            rejected=["no cuts proposed: the source has no audio track, so dead-air "
                      "detection does not apply to it"],
        )

    levels = audio_levels(video, timebase)
    candidates = find_dead_air(levels, timebase, threshold)
    kept, rejected = apply_protection(candidates, protected)

    cutlist = Cutlist(
        source=video,
        source_duration_s=duration_s,
        cuts=kept,
        protected=protected,
        rejected=rejected,
    )

    if cutlist.removed_fraction > MAX_REMOVED_FRACTION:
        raise CutlistError(
            f"cuts would remove {cutlist.removed_fraction:.0%} of the recording "
            f"(cap {MAX_REMOVED_FRACTION:.0%}). A capture this empty is a capture that "
            "went wrong, and trimming it down would hide that rather than fix it."
        )
    return cutlist


def write_report(cutlist: Cutlist, path: Path) -> Path:
    """The cut list is part of the audit trail: what was removed, and what was refused."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "source": str(cutlist.source),
        "source_duration_s": round(cutlist.source_duration_s, 3),
        "removed_s": round(cutlist.removed_s, 3),
        "removed_fraction": round(cutlist.removed_fraction, 4),
        "cuts": [{"start": c.start, "end": c.end, "reason": c.label} for c in cutlist.cuts],
        "protected": [{"start": p.start, "end": p.end, "label": p.label} for p in cutlist.protected],
        "refused": cutlist.rejected,
    }, indent=2) + "\n")
    return path
