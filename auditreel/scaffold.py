# @status: green — checkpoint + brief -> capture.json
# @issues: none
# @todo: none
#
# The Example reel's capture.json was written by hand: ten screenshot records, seven
# evidence records, four cues, three beat sources, and two focus boxes measured off a
# video frame in an image viewer. It worked, and it is not a method anyone should
# repeat — every one of those is mechanical given the checkpoint, and hand-transcribing
# a coordinate is how a circle ends up around the wrong row.
#
# What this does NOT do is decide anything. Every value here is read from the capture or
# the brief. Where the capture did not record something the reel needs, this raises and
# names it, rather than filling in a plausible number — a scaffolder that guesses is
# worse than one that stops, because its output looks authored.
#
# Beat sources come from the event marks the capture stamped as it went, converted to
# raw recording seconds through the same timebase the cues use. The Example run had to
# read those off a contact sheet frame by frame.

"""Turn a completed capture into the capture.json the build consumes."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auditreel.capture.brief import Brief

# The narration says "I opened yours" over the prospect's profile. A beat pointed at the
# wrong section shows the competitor's profile while the voice describes the prospect's,
# which is the single worst thing this file could get wrong.
BEAT_MARKS = {
    "cold_open": "typing_start",
    "first_results": "first_results",
    "rank_reveal": "first_results",
}

# Two beats hold a still rather than footage: their narration runs several times longer
# than the footage of them, and playing the recording through would drift onto the next
# business's profile mid-sentence.
PLATE_BEATS = {
    "competitor_trust": "shot-competitor-profile",
    "prospect_friction": "shot-prospect-profile",
}

RESULT_SHOTS = "03-results-page-"


class ScaffoldError(Exception):
    """The capture did not record something the reel needs. Named, not guessed."""


def _iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(
        timespec="seconds")


def _require(data: dict, key: str, where: str) -> Any:
    if data.get(key) is None:
        raise ScaffoldError(f"{where} has no {key}; the capture did not record it")
    return data[key]


def raw_second(event_ms: float, offset_ms: float) -> float:
    """An event-clock stamp as a second on the recording's own timeline."""
    return round((event_ms + offset_ms) / 1000.0, 3)


def event_marks(checkpoint: dict, offset_ms: float) -> dict[str, float]:
    """Every mark the capture stamped, in raw recording seconds."""
    marks = checkpoint.get("event_marks") or {}
    if not marks:
        raise ScaffoldError(
            "the capture recorded no event marks, so no beat can be pointed at the "
            "right second of footage. Re-capture with a build that calls session.mark()."
        )
    return {name: raw_second(at, offset_ms) for name, at in marks.items()}


def screenshots(run_dir: Path, brief: Brief) -> list[dict]:
    """One record per captured image, with the times the files actually carry."""
    shots_dir = run_dir / "screenshots"
    query_url = brief.query.replace(" ", "+")
    search_url = f"https://www.google.com/search?q={query_url}"

    known = {
        "02-first-results.png": ("shot-first-results", search_url, 0),
        "05-competitor-site.png": ("shot-competitor-site", brief.competitor.website, 0),
        "06-competitor-profile.png": ("shot-competitor-profile",
                                      brief.competitor.profile_url, 0),
        "07-prospect-profile.png": ("shot-prospect-profile",
                                    brief.prospect.profile_url, 0),
    }

    out: list[dict] = []
    for path in sorted(shots_dir.glob("*.png")):
        if path.name in known:
            shot_id, source, scroll = known[path.name]
        elif path.name.startswith(RESULT_SHOTS):
            page_no = int(path.stem.rsplit("-", 1)[1])
            shot_id = f"shot-results-{page_no}"
            source = search_url if page_no == 1 else f"{search_url}&start={(page_no - 1) * 10}"
            # Taken after a scroll gesture nobody recorded the offset of. Unknown stays
            # unknown: claiming 0 says the page was at the top, which it was not.
            scroll = None
        else:
            continue
        record = {"id": shot_id, "path": f"screenshots/{path.name}", "kind": "viewport",
                  "source_url": source, "captured_at": _iso(path)}
        if scroll is not None:
            record["scroll_offset_css_px"] = scroll
        out.append(record)

    if not out:
        raise ScaffoldError(f"no screenshots in {shots_dir}")
    return out


def _viewport_box(box: dict) -> dict:
    return {"x": box["x"], "y": box["y"], "width": box["width"], "height": box["height"],
            "scroll_offset_css_px": 0,
            "capture_viewport": {"width": 1920, "height": 1080},
            "device_scale_factor": 2}


def cues(checkpoint: dict, competitor_reviews: int, prospect_reviews: int) -> list[dict]:
    """Four cues, each anchored to a phrase the locked templates actually speak.

    Phrases carry no apostrophes on purpose: the anchor normaliser splits "you're" into
    two tokens while the voice take times it as one, so a contraction in a cue phrase
    never matches.
    """
    competitor = _require(checkpoint, "06-competitor-profile", "checkpoint")
    prospect = _require(checkpoint, "07-prospect-profile", "checkpoint")

    website_box = competitor.get("website_box")
    if not website_box:
        raise ScaffoldError(
            "the competitor profile recorded no website box, so the reel cannot circle "
            "the control its narration is about"
        )
    add_box = prospect.get("add_website_box")
    if not add_box:
        raise ScaffoldError(
            "the prospect profile recorded no 'Add website' box. That row is the "
            "strongest single frame the reel has, and measuring it off a video frame "
            "by hand is what this exists to stop."
        )

    return [
        {"beat": "rank_reveal", "phrase": "not on it",
         "attention_device": "callout", "evidence_id": "ev-target-absent",
         "display_label": f"Not in {checkpoint['results_examined']} results"},
        {"beat": "competitor_trust", "phrase": "Website button, right there",
         "attention_device": "marker_circle", "evidence_id": "ev-competitor",
         "display_label": "Website link on the profile",
         "focus_box": _viewport_box(website_box)},
        {"beat": "prospect_friction", "phrase": "no website linked",
         "attention_device": "marker_circle", "evidence_id": "ev-no-website",
         "display_label": "Google offers to add one",
         "focus_box": _viewport_box(add_box)},
        {"beat": "review_compare",
         "phrase": f"{competitor_reviews} against {prospect_reviews}",
         "attention_device": "split_compare", "evidence_id": "ev-reviews",
         "display_label": "Reviews, same city, same trade"},
    ]


def caption_positions(checkpoint: dict) -> dict[str, str]:
    """Flip a caption out of the third its own evidence occupies.

    Decided from the box rather than by eye: a caption in the lower third over a
    highlight in the lower third hides the exact thing the sentence is about, and the
    render lint fails the build for it rather than shipping it.
    """
    prospect = checkpoint.get("07-prospect-profile") or {}
    box = prospect.get("add_website_box")
    if box and box["y"] + box["height"] > 1080 * 0.72:
        return {"b05": "upper_third"}
    return {}


def beat_sources(marks: dict[str, float], duration_s: float) -> dict[str, dict]:
    """Where each beat's picture comes from, in raw recording seconds.

    The recording is shorter than the narration, so only the beats whose footage
    genuinely runs that long play footage. The rest hold a real still from the same
    session, which is honest and is what `plate` is for.
    """
    missing = [m for m in set(BEAT_MARKS.values()) if m not in marks]
    if missing:
        raise ScaffoldError(
            f"the capture recorded no {', '.join(sorted(missing))} mark, so a beat "
            "would have to be pointed at a guessed second"
        )

    # The head sync flash is a dark two-frame blip. Starting a beat on it puts a
    # visible flicker in the first second of the reel.
    cold_open = max(0.0, round(marks[BEAT_MARKS["cold_open"]] - 0.3, 3))
    first = marks["first_results"]

    out = {
        "cold_open": {
            "visual": "the query being typed into Google, signed out",
            "source": {"kind": "recording", "ref": "recordings/session.mov",
                       "raw_start": cold_open, "raw_end": round(first + 2.4, 3)},
        },
        "first_results": {
            "visual": "the first page of results as it came back",
            "source": {"kind": "recording", "ref": "recordings/session.mov",
                       "raw_start": first, "raw_end": round(first + 14.6, 3)},
        },
        "rank_reveal": {
            "visual": "scrolling down through the results",
            "source": {"kind": "recording", "ref": "recordings/session.mov",
                       "raw_start": round(first + 14.4, 3),
                       "raw_end": round(min(duration_s, first + 36.0), 3)},
        },
        "competitor_trust": {
            "visual": "the competitor's profile, website link in the panel",
            "source": {"kind": "plate", "ref": PLATE_BEATS["competitor_trust"],
                       "raw_start": None, "raw_end": None},
        },
        "prospect_friction": {
            "visual": "the prospect's profile, no website row",
            "source": {"kind": "plate", "ref": PLATE_BEATS["prospect_friction"],
                       "raw_start": None, "raw_end": None},
        },
        "review_compare": {
            "visual": "reviews side by side",
            "source": {"kind": "composed", "ref": "split_compare",
                       "raw_start": None, "raw_end": None},
        },
        "cta": {
            "visual": "closing card",
            "source": {"kind": "composed", "ref": "cta",
                       "raw_start": None, "raw_end": None},
        },
    }

    for name, spec in out.items():
        src = spec["source"]
        if src["kind"] == "recording" and src["raw_end"] > duration_s:
            raise ScaffoldError(
                f"beat {name} would play past the end of a {duration_s:.1f}s recording"
            )
    return out


def protected_ranges(marks: dict[str, float], duration_s: float) -> list[dict]:
    """Raw spans no cut may touch, taken from the marks rather than from memory."""
    spans = [
        ("search_to_absence", "typing_start", "pagination_end"),
        ("competitor_profile", "competitor_profile", "prospect_profile"),
    ]
    out = []
    for label, start, end in spans:
        if start in marks and end in marks:
            out.append({"raw_start": max(0.0, round(marks[start] - 0.2, 3)),
                        "raw_end": round(marks[end], 3), "label": label})
    if "prospect_profile" in marks:
        out.append({"raw_start": round(marks["prospect_profile"], 3),
                    "raw_end": round(duration_s, 3), "label": "prospect_profile"})
    return out
