# @status: green — manifest assembly tests
# @issues: none
# @todo: none
#
# The builder is where a wrong timing becomes a highlight on the wrong word, so the
# assertions here are mostly about refusing to guess.

"""Cues bind to real spoken timings, or the build stops."""

from __future__ import annotations

import pytest

from auditreel.captions import WordTiming
from auditreel.manifest_v5 import (
    ManifestBuildError,
    Span,
    anchor_phrase,
    build_beats,
    build_captions,
    build_cues,
    load_words,
    resolve_overlaps,
    sentence_spans,
)
from auditreel.narration.compose import RenderedBeat


def _words(text: str, start: float = 0.0, per_word: float = 0.4) -> list[WordTiming]:
    out, t = [], start
    for token in text.split():
        out.append(WordTiming(token, round(t, 3), round(t + per_word * 0.85, 3)))
        t += per_word
    return out


SCRIPT_A = "These are the businesses Google showed me first"
SCRIPT_B = "On your profile that button is not there"
WORDS = _words(f"{SCRIPT_A} {SCRIPT_B}")

BEATS = [
    RenderedBeat("first_results", "b01", SCRIPT_A, "direct_observation", True, ["ev-order"]),
    RenderedBeat("prospect_friction", "b02", SCRIPT_B, "direct_observation", False, ["ev-no-website"]),
]


# ----------------------------------------------------------- sentence spans


def test_sentences_get_consecutive_non_overlapping_spans():
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    assert len(spans) == 2
    assert spans[0].end <= spans[1].start


def test_the_first_span_starts_at_the_first_word():
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    assert spans[0].start == WORDS[0].start


CONTRACTED = [
    RenderedBeat("rank_reveal", "b01", "You're not on it. I don't know why.",
                 "direct_observation", True, ["ev-target-absent"]),
    RenderedBeat("cta", "b02", "So run it yourself and I'll tell you.",
                 "cta", False, ["ev-order"]),
]


def test_contractions_count_as_the_one_word_the_voice_actually_says():
    """The word stream is whitespace-delimited, so "You're" is one timed word. Counting
    the script by punctuation-stripped tokens instead made it two, and every contraction
    pushed the cursor a word further from the audio until the take "ran out" — on a take
    that was complete. Real narration is full of contractions; the fixtures were not."""
    words = _words(" ".join(b.text for b in CONTRACTED))
    spans = sentence_spans(words, [b.text for b in CONTRACTED])

    assert len(spans) == 2
    assert spans[0].start == words[0].start
    # The second sentence starts on "So", not four words into it.
    assert spans[1].start == words[len(CONTRACTED[0].text.split())].start
    assert spans[1].end == words[-1].end


def test_captions_cover_a_contracted_script_without_drifting():
    words = _words(" ".join(b.text for b in CONTRACTED))
    spans = sentence_spans(words, [b.text for b in CONTRACTED])
    events = build_captions(words, CONTRACTED, spans)

    spoken = " ".join(e["text"] for e in events)
    assert spoken == " ".join(b.text for b in CONTRACTED)


def test_a_take_shorter_than_the_script_is_refused():
    """The voice and the script disagreeing is a real failure, not something to pad."""
    with pytest.raises(ManifestBuildError) as exc:
        sentence_spans(_words("only four words here"), [b.text for b in BEATS])
    assert "disagree" in str(exc.value)


# ---------------------------------------------------------------- anchoring


def test_a_phrase_anchors_to_when_it_was_actually_spoken():
    span = anchor_phrase(WORDS, "Google showed me first")
    expected = next(w for w in WORDS if w.text == "Google")
    assert span.start == expected.start


def test_anchoring_ignores_punctuation_and_case():
    assert anchor_phrase(WORDS, "google, SHOWED me!").start > 0


def test_a_phrase_that_was_never_spoken_stops_the_build():
    """Falling back to the beat start would put a highlight on the wrong words."""
    with pytest.raises(ManifestBuildError) as exc:
        anchor_phrase(WORDS, "completely different phrase")
    assert "not spoken" in str(exc.value)


def test_anchoring_can_be_confined_to_one_sentence():
    """'that button is not there' must resolve inside its own sentence, not an earlier
    one that happens to repeat a word."""
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    span = anchor_phrase(WORDS, "that button is not there", within=spans[1])
    assert span.start >= spans[1].start


# -------------------------------------------------------------------- cues


CUE_SPECS = [
    {
        "sentence_id": "b01",
        "phrase": "Google showed me first",
        "attention_device": "spotlight",
        "evidence_id": "ev-order",
        "display_label": "Shown first",
    },
    {
        "sentence_id": "b02",
        "phrase": "that button is not there",
        "attention_device": "marker_circle",
        "evidence_id": "ev-no-website",
        "display_label": "No website row",
    },
]


def test_cues_lead_the_phrase_so_the_eye_arrives_with_the_word():
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    cues = build_cues(WORDS, BEATS, spans, CUE_SPECS)
    phrase_start = anchor_phrase(WORDS, CUE_SPECS[0]["phrase"], within=spans[0]).start
    assert cues[0]["cue_start"] <= phrase_start
    assert phrase_start - cues[0]["cue_start"] <= 0.16


def test_cues_never_start_before_their_own_sentence():
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    cues = build_cues(WORDS, BEATS, spans, CUE_SPECS)
    by_id = {b.sentence_id: s for b, s in zip(BEATS, spans)}
    for cue in cues:
        assert cue["cue_start"] >= by_id[cue["sentence_id"]].start


def test_a_cue_on_an_unknown_sentence_is_refused():
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    with pytest.raises(ManifestBuildError):
        build_cues(WORDS, BEATS, spans, [{**CUE_SPECS[0], "sentence_id": "b99"}])


def test_overlapping_cues_are_separated_by_trimming_the_hold():
    """SOP Step 32: one device at a time. The hold is padding, so it gives way first."""
    cues = resolve_overlaps([
        {"cue_start": 0.0, "cue_end": 5.0, "highlight_duration_ms": 5000},
        {"cue_start": 3.0, "cue_end": 7.0, "highlight_duration_ms": 4000},
    ])
    assert cues[0]["cue_end"] <= cues[1]["cue_start"]


def test_trimming_never_shortens_a_cue_below_a_readable_minimum():
    cues = resolve_overlaps([
        {"cue_start": 0.0, "cue_end": 5.0, "highlight_duration_ms": 5000},
        {"cue_start": 0.1, "cue_end": 7.0, "highlight_duration_ms": 6900},
    ])
    assert cues[0]["cue_end"] - cues[0]["cue_start"] >= 0.4


# ------------------------------------------------------------------- beats


SOURCES = {
    "first_results": {"visual": "results", "source": {"kind": "recording", "ref": "r.mov", "raw_start": 0.0, "raw_end": 4.0}},
    "prospect_friction": {"visual": "profile", "source": {"kind": "plate", "ref": "shot-1", "raw_start": None, "raw_end": None}},
}


def test_beats_are_butted_together_with_no_gaps():
    """A gap is a frame with nothing on it, and the lint rejects those."""
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    beats = build_beats(BEATS, spans, SOURCES, total_duration_s=10.0)
    assert beats[0]["end"] == beats[1]["start"]
    assert beats[0]["start"] == 0.0


def test_the_last_beat_runs_to_the_declared_duration():
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    beats = build_beats(BEATS, spans, SOURCES, total_duration_s=10.0)
    assert beats[-1]["end"] == 10.0


def test_a_beat_without_a_declared_visual_is_refused():
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    with pytest.raises(ManifestBuildError) as exc:
        build_beats(BEATS, spans, {"first_results": SOURCES["first_results"]})
    assert "prospect_friction" in str(exc.value)


# ---------------------------------------------------------------- captions


def test_captions_are_short_groups_carrying_their_sentence_id():
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    events = build_captions(WORDS, BEATS, spans)
    assert events
    assert all(len(e["text"].split()) <= 4 for e in events)
    assert {e["sentence_id"] for e in events} == {"b01", "b02"}


def test_caption_position_can_be_flipped_per_sentence():
    """SOP Step 33: move the caption when the evidence is where it would sit."""
    spans = sentence_spans(WORDS, [b.text for b in BEATS])
    events = build_captions(WORDS, BEATS, spans, positions={"b02": "upper_third"})
    assert all(e["position"] == "upper_third" for e in events if e["sentence_id"] == "b02")
    assert all(e["position"] == "lower_third" for e in events if e["sentence_id"] == "b01")


# ------------------------------------------------------------------- words


def test_estimated_timings_are_refused_outright():
    """The exact-timestamp gap is what blocked an earlier run; it stays closed."""
    with pytest.raises(ManifestBuildError) as exc:
        load_words({"approx": True, "characters": [], "character_start_times_seconds": [],
                    "character_end_times_seconds": []})
    assert "estimated" in str(exc.value)


def test_real_character_timings_fold_into_words():
    alignment = {
        "approx": False,
        "characters": list("hi there"),
        "character_start_times_seconds": [i * 0.1 for i in range(8)],
        "character_end_times_seconds": [i * 0.1 + 0.08 for i in range(8)],
    }
    words = load_words(alignment)
    assert [w.text for w in words] == ["hi", "there"]
