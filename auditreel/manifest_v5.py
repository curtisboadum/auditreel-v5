# @status: green — assemble a v5 manifest from captured evidence and real timings
# @issues: none
# @todo: none
#
# Everything the renderer shows is decided here, and every decision is traceable to a
# captured fact. Cue timings come from the voice's own word timestamps rather than from
# estimates, which is what makes the +/-250ms sync gate meaningful instead of aspirational.
#
# Reuses the v4 machinery that already worked: captions.words_from_alignment folds Fish's
# character-level timings into words, and captions.pack_events groups them 2-4 at a time.

"""Build the manifest the Remotion renderer consumes."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from auditreel.captions import WordTiming, pack_events, words_from_alignment
from auditreel.narration.compose import RenderedBeat

SCHEMA = "auditreel.video-manifest/v5"

# SOP Step 29 beat order. Narration beats map onto these one-to-one.
BEAT_ORDER = (
    "cold_open",
    "first_results",
    "rank_reveal",
    "competitor_trust",
    "prospect_friction",
    "review_compare",
    "cta",
)


class ManifestBuildError(Exception):
    pass


def _norm(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", text.lower()).split()


def _spoken_words(text: str) -> list[str]:
    """Words as the timestamp stream counts them: split on whitespace only.

    `_norm` splits on punctuation too, which is right for matching a phrase but wrong
    for counting: it turns "You're" into two tokens while the voice take times it as
    one. Counting that way walks the cursor one word further from the audio at every
    contraction, and a complete take eventually reports itself as too short.
    """
    return text.split()


@dataclass(frozen=True)
class Span:
    start: float
    end: float


def sentence_spans(words: Sequence[WordTiming], sentences: Sequence[str]) -> list[Span]:
    """Walk the word stream once, handing each sentence its own run of words.

    Consuming in order rather than searching per sentence: the narration is one
    continuous take, so sentence N+1 always begins after sentence N ends, and matching
    independently would let a repeated phrase pull a span backwards.
    """
    spans: list[Span] = []
    cursor = 0
    for sentence in sentences:
        needed = len(_spoken_words(sentence))
        if needed == 0:
            raise ManifestBuildError("empty narration sentence")
        if cursor + needed > len(words):
            raise ManifestBuildError(
                f"word timings ran out: {len(words)} words for narration needing "
                f"{cursor + needed}. The voice take and the script disagree."
            )
        run = words[cursor : cursor + needed]
        spans.append(Span(run[0].start, run[-1].end))
        cursor += needed
    return spans


def anchor_phrase(
    words: Sequence[WordTiming], phrase: str, within: Span | None = None
) -> Span:
    """Find a phrase in the spoken stream and return when it was actually said."""
    target = _norm(phrase)
    if not target:
        raise ManifestBuildError("cannot anchor an empty phrase")

    candidates = list(enumerate(words))
    if within is not None:
        candidates = [
            (i, w) for i, w in candidates
            if w.start >= within.start - 0.01 and w.end <= within.end + 0.01
        ]
    if not candidates:
        raise ManifestBuildError(f"no words available to anchor {phrase!r}")

    normalised = [(i, _norm(w.text)[0] if _norm(w.text) else "") for i, w in candidates]
    for pos in range(len(normalised) - len(target) + 1):
        window = [tok for _, tok in normalised[pos : pos + len(target)]]
        if window == target:
            first = words[normalised[pos][0]]
            last = words[normalised[pos + len(target) - 1][0]]
            return Span(first.start, last.end)

    raise ManifestBuildError(
        f"phrase {phrase!r} was not spoken in this take; a cue cannot be bound to it"
    )


def build_captions(
    words: Sequence[WordTiming],
    beats: Sequence[RenderedBeat],
    spans: Sequence[Span],
    positions: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """2-4 word caption groups, positioned to keep clear of live evidence."""
    positions = positions or {}
    events: list[dict[str, Any]] = []
    cursor = 0
    for beat, span in zip(beats, spans):
        count = len(_spoken_words(beat.text))
        run = list(words[cursor : cursor + count])
        cursor += count
        for ev in pack_events(run, max_words=4, max_seconds=2.6):
            events.append({
                "sentence_id": beat.sentence_id,
                "text": ev.text,
                "start": round(ev.start, 3),
                "end": round(ev.end, 3),
                "lines": 1 if len(ev.text) < 46 else 2,
                "position": positions.get(beat.sentence_id, "lower_third"),
            })
    return events


def build_beats(
    beats: Sequence[RenderedBeat],
    spans: Sequence[Span],
    sources: dict[str, dict],
    cameras: dict[str, dict] | None = None,
    total_duration_s: float | None = None,
) -> list[dict[str, Any]]:
    """One manifest beat per narration beat, spans taken from the real take.

    Beats are butted end to end rather than left with the natural gaps between
    sentences: a gap is a frame with nothing on it, and the lint rejects those.
    """
    cameras = cameras or {}
    out: list[dict[str, Any]] = []
    for i, (beat, span) in enumerate(zip(beats, spans)):
        if beat.beat not in sources:
            raise ManifestBuildError(f"no visual source declared for beat {beat.beat!r}")
        start = 0.0 if i == 0 else out[-1]["end"]
        is_last = i == len(beats) - 1
        end = (
            (total_duration_s if total_duration_s is not None else span.end)
            if is_last
            else spans[i + 1].start
        )
        out.append({
            "beat": beat.beat,
            "visual": sources[beat.beat].get("visual", beat.beat),
            "start": round(start, 3),
            "end": round(end, 3),
            "sentence_ids": [beat.sentence_id],
            "source": sources[beat.beat]["source"],
            "camera": cameras.get(beat.beat),
        })
    return out


def build_cues(
    words: Sequence[WordTiming],
    beats: Sequence[RenderedBeat],
    spans: Sequence[Span],
    cue_specs: Sequence[dict],
) -> list[dict[str, Any]]:
    """Bind each cue to the exact moment its phrase is spoken.

    A cue whose phrase is not in the take raises rather than falling back to the beat
    start: a highlight on the wrong words is worse than no highlight.
    """
    by_sentence = {b.sentence_id: s for b, s in zip(beats, spans)}
    cues: list[dict[str, Any]] = []

    for spec in cue_specs:
        sid = spec["sentence_id"]
        if sid not in by_sentence:
            raise ManifestBuildError(f"cue references unknown sentence {sid!r}")
        span = anchor_phrase(words, spec["phrase"], within=by_sentence[sid])

        # Devices land 100-150ms before the phrase so the eye arrives with the word,
        # and hold briefly after so the viewer can finish reading.
        lead_in = spec.get("lead_ms", 120) / 1000.0
        hold = spec.get("hold_ms", 700) / 1000.0
        start = max(by_sentence[sid].start, span.start - lead_in)
        end = span.end + hold

        cues.append({
            "sentence_id": sid,
            "start_word": spec["phrase"].split()[0],
            "end_word": spec["phrase"].split()[-1],
            "phrase": spec["phrase"],
            "cue_start": round(start, 3),
            "cue_end": round(end, 3),
            "attention_device": spec["attention_device"],
            "evidence_id": spec["evidence_id"],
            "display_label": spec["display_label"],
            "focus_box": spec.get("focus_box"),
            "anchor_method": "phrase_exact",
            "animate_in_ms": spec.get("animate_in_ms", 250),
            "highlight_duration_ms": int(round((end - start) * 1000)),
        })

    cues.sort(key=lambda c: c["cue_start"])
    return resolve_overlaps(cues)


def resolve_overlaps(cues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Trim a cue's tail where it would collide with the next one.

    SOP Step 32 allows one attention device at a time. The hold after a phrase is
    padding, so shortening it is the right thing to give up; if trimming the hold is
    not enough, the cues genuinely conflict and the lint should say so rather than
    have this quietly move a highlight off its word.
    """
    for a, b in zip(cues, cues[1:]):
        if a["cue_end"] > b["cue_start"]:
            a["cue_end"] = round(max(a["cue_start"] + 0.4, b["cue_start"] - 0.05), 3)
            a["highlight_duration_ms"] = int(round((a["cue_end"] - a["cue_start"]) * 1000))
    return cues


def assemble(
    *,
    run: str,
    entity_id: str,
    business: dict,
    capture: dict,
    media: dict,
    beats: list[dict],
    cues: list[dict],
    captions: list[dict],
    narration_sentences: list[dict],
    evidence_register: list[dict],
    issues: list[dict],
    competitor: dict,
    comparison: dict,
    cta: dict,
    audio: dict,
    voice: dict,
    duration_s: float,
    template_version: str,
    renderer_version: str = "4.0.448",
) -> dict[str, Any]:
    """Collect the finished parts into the manifest the renderer validates."""
    return {
        "schema": SCHEMA,
        "run": run,
        "entity_id": entity_id,
        "business": business,
        "capture": capture,
        "renderer": {
            "name": "remotion",
            "version": renderer_version,
            "commit": None,
            "render_hash": None,
        },
        "output": {"width": 1920, "height": 1080, "fps": 30, "duration_s": round(duration_s, 3)},
        "voice": voice,
        "media": media,
        "beats": beats,
        "cues": cues,
        "captions": captions,
        "narration": {
            "template_version": template_version,
            "linted": True,
            "sentences": narration_sentences,
        },
        "evidence_register": evidence_register,
        "issues": issues,
        "competitor": competitor,
        "comparison": comparison,
        "cta": cta,
        "audio": audio,
        "motion_grammar": {
            "max_zoom": 1.35,
            "one_device_at_a_time": True,
            "allowed_transitions": ["crossfade", "cut"],
        },
    }


def load_words(alignment: dict) -> list[WordTiming]:
    """Fish character timings to words. Estimated timings are refused outright."""
    if alignment.get("approx"):
        raise ManifestBuildError(
            "word timings are estimated (approx: true). Cues bound to guessed timings "
            "cannot meet the +/-250ms sync gate."
        )
    return words_from_alignment(alignment)
