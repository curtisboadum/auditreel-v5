# @status: green — ASR verification gate tests
# @issues: none
# @todo: none
#
# The comparison logic is tested without invoking whisper, so these run everywhere and
# in milliseconds. The binary itself is exercised separately in the live finish lane.

"""Numbers exact, names phonetic, general words tolerant."""

from __future__ import annotations

import pytest

from auditreel.finish.asr_gate import (
    MAX_WER,
    compare,
    levenshtein,
    normalise,
    soundex,
    words_to_numbers,
)

# The real rendered narration, so the gate is measured against the script the reel
# actually speaks. On a 17-word sample a single substitution is already 5.9% WER; on
# the real 284-word script the 5% bar leaves room for ASR noise without hiding a
# wrong number, which is the whole balance this gate is trying to strike.
from auditreel.narration.compose import load_templates, render
from tests.test_narration_compose import EVIDENCE, SLOTS

SCRIPT = " ".join(b.text for b in render(load_templates(), SLOTS, EVIDENCE))
NAMES = ["Sample Key Roofing"]


def _spoken(script: str = SCRIPT) -> str:
    """A believable clean transcript: no punctuation, digits instead of number words."""
    from auditreel.finish.asr_gate import words_to_numbers

    return words_to_numbers(script)


def test_spoken_numbers_fold_to_digits():
    assert "554" in words_to_numbers("five hundred and fifty-four")
    assert "32" in words_to_numbers("thirty-two")
    assert "60" in words_to_numbers("sixty")


def test_digits_and_words_compare_equal_after_normalising():
    assert normalise("thirty-two reviews") == normalise("32 reviews")


def test_a_clean_transcript_passes():
    result = compare(SCRIPT, _spoken(), NAMES)
    assert result.passed, result.reasons()


def test_a_wrong_number_fails_even_though_the_wer_is_tiny():
    """One digit in 284 words is a rounding error to WER, and a false claim about a
    real business. The number check exists precisely because WER would wave it past."""
    result = compare(SCRIPT, _spoken().replace(" 32 ", " 33 "), NAMES)
    assert not result.passed
    assert "32" in result.missing_numbers
    assert result.wer < MAX_WER, "the point of this test is that WER alone would pass it"


def test_a_mispronounced_name_passes_if_it_still_sounds_right():
    # Substitute in the script BEFORE folding: _spoken() lowercases, so replacing on
    # its output silently matches nothing and the test passes without testing anything.
    result = compare(SCRIPT, _spoken(SCRIPT.replace("Sample Key Roofing", "Sample Kee Ruffing")), NAMES)
    assert not result.mismatched_names, result.mismatched_names


def test_a_genuinely_wrong_name_fails():
    result = compare(SCRIPT, _spoken(SCRIPT.replace("Sample Key Roofing", "Silver Lake Plumbing")), NAMES)
    assert result.mismatched_names
    assert not result.passed


def test_a_name_the_script_never_says_is_not_demanded_of_the_audio():
    """The prospect's own name is in the manifest but in none of the locked templates,
    so the reel never speaks it. Asking the transcript for it fails a flawless take for
    the one thing it could not possibly have done, and the operator is left reading
    'Example sounds like back' about audio that is exactly right."""
    result = compare(SCRIPT, _spoken(), [*NAMES, "Example & Sons Roofing Company"])

    assert not result.mismatched_names, result.mismatched_names
    assert result.passed


def test_a_name_the_script_does_say_is_still_checked():
    """The filter must key off the script, not off whether the audio happens to match —
    otherwise it would excuse every mispronunciation it was built to catch."""
    result = compare(
        SCRIPT,
        _spoken(SCRIPT.replace("Sample Key Roofing", "Silver Lake Plumbing")),
        [*NAMES, "Example & Sons Roofing Company"],
    )
    flagged = {part for part, _ in result.mismatched_names}

    assert "Key" in flagged
    assert "Example" not in flagged


def test_garbled_audio_trips_the_word_error_rate():
    result = compare(SCRIPT, "um so anyway the thing about it is basically", NAMES)
    assert result.wer > MAX_WER
    assert not result.passed


def test_reasons_name_every_distinct_failure():
    result = compare(SCRIPT, "completely different words entirely", NAMES)
    joined = " ".join(result.reasons())
    assert "word error rate" in joined
    assert "554" in joined or "32" in joined


@pytest.mark.parametrize(
    "a,b",
    [("Miller", "Miler"), ("Roofing", "Ruffing"), ("Orlando", "Orlandoh")],
)
def test_soundex_treats_plausible_mispronunciations_as_the_same(a, b):
    assert soundex(a) == soundex(b)


def test_soundex_separates_genuinely_different_names():
    assert soundex("Example") != soundex("Peterson")


def test_levenshtein_basics():
    assert levenshtein(["a", "b"], ["a", "b"]) == 0
    assert levenshtein(["a", "b"], ["a", "c"]) == 1
    assert levenshtein([], ["a", "b"]) == 2
