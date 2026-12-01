# @status: green — independent ASR verification of the narration (plan section 7)
# @issues: none
# @todo: none
#
# Nothing in the pipeline currently checks that the voice actually SAID what the script
# says. Fish can swallow a syllable, stress a name wrong, or turn "thirty-two" into
# "thirty-three", and every downstream gate would still pass because they all read the
# script rather than the audio.
#
# So: transcribe the narration stem with whisper.cpp and compare against the script.
# Three different bars, because the three kinds of error do not cost the same.
#
#   general words - WER <= 5%. Small ASR errors on filler words are not worth blocking.
#   proper nouns  - phonetic match required. "Garsia" is fine; "Marcia" is not.
#   numbers       - exact. A wrong review count is a false claim about a real business.

"""Verify the rendered narration against its script with local ASR."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MODEL = Path.home() / ".cache" / "whisper-cpp" / "ggml-small.en.bin"

MAX_WER = 0.05

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}


class ASRUnavailable(Exception):
    pass


def words_to_numbers(text: str) -> str:
    """Fold spoken numbers into digits so "five hundred and fifty-four" and "554"
    compare equal. Without this the number gate would fire on every single reel."""
    tokens = re.split(r"[\s-]+", text.lower())
    out: list[str] = []
    current: int | None = None
    total = 0

    def flush() -> None:
        nonlocal current, total
        if current is not None or total:
            out.append(str(total + (current or 0)))
        current, total = None, 0

    for tok in tokens:
        word = tok.strip(".,!?;:")
        if word in _UNITS:
            current = (current or 0) + _UNITS[word]
        elif word in _TENS:
            current = (current or 0) + _TENS[word]
        elif word == "hundred" and current is not None:
            current *= 100
        elif word == "thousand":
            total += (current or 0) * 1000
            current = None
        elif word == "and" and current is not None:
            continue  # "five hundred and fifty-four"
        else:
            flush()
            if word:
                out.append(word)
    flush()
    return " ".join(out)


def soundex(word: str) -> str:
    """Classic Soundex. Enough to tell a mispronounced name from a wrong one, without
    pulling in a phonetics dependency for four comparisons per reel."""
    word = re.sub(r"[^a-z]", "", word.lower())
    if not word:
        return ""
    codes = {
        **dict.fromkeys("bfpv", "1"), **dict.fromkeys("cgjkqsxz", "2"),
        **dict.fromkeys("dt", "3"), **dict.fromkeys("l", "4"),
        **dict.fromkeys("mn", "5"), **dict.fromkeys("r", "6"),
    }
    first, prev = word[0].upper(), codes.get(word[0], "")
    digits = []
    for ch in word[1:]:
        code = codes.get(ch, "")
        if code and code != prev:
            digits.append(code)
        if ch not in "hw":
            prev = code
    return (first + "".join(digits) + "000")[:4]


def normalise(text: str) -> list[str]:
    text = words_to_numbers(text)
    text = re.sub(r"[^\w\s]", " ", text.lower())
    return text.split()


def levenshtein(a: list[str], b: list[str]) -> int:
    if not a:
        return len(b)
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


@dataclass
class ASRResult:
    wer: float
    reference_words: int
    transcript: str
    missing_numbers: list[str] = field(default_factory=list)
    mismatched_names: list[tuple[str, str]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (
            self.wer <= MAX_WER
            and not self.missing_numbers
            and not self.mismatched_names
        )

    def reasons(self) -> list[str]:
        out = []
        if self.wer > MAX_WER:
            out.append(f"word error rate {self.wer:.1%} exceeds {MAX_WER:.0%}")
        for n in self.missing_numbers:
            out.append(f"number {n!r} from the script is not in the spoken audio")
        for expected, got in self.mismatched_names:
            out.append(f"proper noun {expected!r} sounds like {got!r} in the audio")
        return out


def transcribe(audio: Path, model: Path = DEFAULT_MODEL) -> str:
    """Local, argv-only, no network. Fails loudly rather than skipping the gate."""
    if not model.exists():
        raise ASRUnavailable(
            f"whisper model missing at {model}. The ASR gate cannot run, and a gate "
            "that cannot run counts as a failure, never a pass."
        )
    out_prefix = audio.with_suffix("")
    subprocess.run(
        ["whisper-cli", "-m", str(model), "-f", str(audio),
         "-oj", "-of", str(out_prefix), "-np", "-l", "en"],
        check=True, capture_output=True,
    )
    data = json.loads(Path(f"{out_prefix}.json").read_text())
    return " ".join(seg.get("text", "") for seg in data.get("transcription", [])).strip()


def compare(script: str, transcript: str, proper_nouns: list[str]) -> ASRResult:
    ref, hyp = normalise(script), normalise(transcript)
    wer = levenshtein(ref, hyp) / max(1, len(ref))

    # Numbers must survive exactly; a wrong review count is a false claim.
    script_numbers = [w for w in ref if w.isdigit()]
    spoken_numbers = [w for w in hyp if w.isdigit()]
    missing = [n for n in script_numbers if n not in spoken_numbers]

    # Names only have to sound right. And only names the script actually speaks can
    # be listened for: the manifest carries the prospect's own name, but no locked
    # template interpolates it, so demanding it of the transcript fails a flawless take
    # for the one thing it could not have done.
    hyp_codes = {soundex(w) for w in hyp}
    ref_codes = {soundex(w) for w in ref}
    mismatched = []
    for name in proper_nouns:
        for part in name.split():
            code = soundex(part)
            if code and code not in ref_codes:
                continue
            if code and code not in hyp_codes:
                closest = min(hyp, key=lambda w: levenshtein(list(w), list(part.lower())), default="")
                mismatched.append((part, closest))
    return ASRResult(
        wer=wer,
        reference_words=len(ref),
        transcript=transcript,
        missing_numbers=missing,
        mismatched_names=mismatched,
    )


def verify(audio: Path, script: str, proper_nouns: list[str], model: Path = DEFAULT_MODEL) -> ASRResult:
    return compare(script, transcribe(audio, model), proper_nouns)
