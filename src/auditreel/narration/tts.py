# @status: green, covered by tests/test_tts.py
# @issues: none
# @todo: none

"""Text-to-speech engines with renderer-compatible character alignment.

Fish Audio is the campaign provider. Its timestamp stream supplies exact word
segments, which are converted to the character shape consumed by captions and
visual cues. macOS ``say`` remains an explicitly non-campaign-ready fallback;
ElevenLabs remains only as legacy regression coverage.
"""

from __future__ import annotations

import base64
import json
import re
import shlex
import shutil
import statistics
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import requests

from auditreel.finish.media import ffprobe_duration

ELEVENLABS_BASE = "https://api.elevenlabs.io/v1/text-to-speech"
ELEVENLABS_VOICES = "https://api.elevenlabs.io/v2/voices"
ELEVENLABS_SHARED_VOICES = "https://api.elevenlabs.io/v1/shared-voices"
FISH_TTS_TIMESTAMPS = "https://api.fish.audio/v1/tts/stream/with-timestamp"


class FullContextRejected(RuntimeError):
    """Fish rejected or could not align the full contextual narration."""


@dataclass
class SceneAudio:
    path: str
    duration: float
    alignment: dict
    char_count: int


@dataclass
class MasterAudio:
    path: str
    duration: float
    alignment: dict
    beat_alignments: dict[str, dict]
    sections: list[dict]


@dataclass(frozen=True)
class VoiceTakeSpec:
    take_id: str
    speed: float
    temperature: float
    top_p: float

    def to_dict(self) -> dict:
        return {
            "take_id": self.take_id,
            "speed": self.speed,
            "temperature": self.temperature,
            "top_p": self.top_p,
        }


def campaign_voice_take_specs() -> tuple[VoiceTakeSpec, ...]:
    return (
        VoiceTakeSpec("A", 0.94, 0.70, 0.70),
        VoiceTakeSpec("B", 0.92, 0.75, 0.80),
        VoiceTakeSpec("C", 0.96, 0.65, 0.65),
    )


class TTSEngine(Protocol):
    ext: str

    def synthesize(self, text: str, out_path: str) -> SceneAudio: ...


# --- key resolution --------------------------------------------------------

def resolve_elevenlabs_key(names, brain_secret_bin="brain-secret",
                           security_bin="/usr/bin/security", env=None,
                           runner=subprocess.run):
    """Resolve the ElevenLabs key from brain-secret, then Keychain, then env.

    Returns the key string (in memory only) or None. The key is never persisted
    or logged.
    """
    import os

    env = os.environ if env is None else env
    for name in names:
        try:
            proc = runner([brain_secret_bin, "get", name],
                          capture_output=True, text=True, timeout=20)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    for name in names:
        try:
            proc = runner([security_bin, "find-generic-password", "-s", name, "-w"],
                          capture_output=True, text=True, timeout=20)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    for var in dict.fromkeys(("ELEVENLABS_API_KEY", *names)):  # dedupe env probes
        if env.get(var):
            return env[var]
    return None


def _dotenv_values(path: str | Path) -> dict[str, str]:
    """Parse inert KEY=VALUE lines without evaluating shell syntax."""
    dotenv_path = Path(path)
    if not dotenv_path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in dotenv_path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, separator, raw_value = line.partition("=")
        name = name.strip()
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue
        try:
            tokens = shlex.split(raw_value, comments=True, posix=True)
        except ValueError as exc:
            raise ValueError(f"invalid dotenv value for {name}") from exc
        values[name] = " ".join(tokens)
    return values


def resolve_fish_audio_key(*, names=None, dotenv_path: str | Path = ".env", env=None):
    """Resolve a Fish key from process env, then a local dotenv file.

    The parser never sources the file, performs interpolation, or mutates the
    process environment. The returned secret stays in memory only.
    """
    import os

    env = os.environ if env is None else env
    names = tuple(names or (
        "fish_audio_apikey", "FISH_AUDIO_API_KEY", "FISH_API_KEY",
    ))
    for name in names:
        if env.get(name):
            return env[name]
    values = _dotenv_values(dotenv_path)
    for name in names:
        if values.get(name):
            return values[name]
    return None


# --- alignment helpers -----------------------------------------------------

def approx_char_alignment(text, duration):
    """Distribute ``duration`` across characters (spaces zero-width in time),
    yielding a character alignment shaped like ElevenLabs' so captions.py can
    consume it unchanged."""
    chars = list(text)
    weights = [0.0 if c.isspace() else 1.0 for c in chars]
    total = sum(weights) or 1.0
    unit = duration / total
    starts, ends, t = [], [], 0.0
    for w in weights:
        starts.append(t)
        t += unit * w
        ends.append(t)
    return {
        "characters": chars,
        "character_start_times_seconds": starts,
        "character_end_times_seconds": ends,
        # Marks this alignment as evenly-approximated (not real per-char timing),
        # so word-accurate features can tell it apart from ElevenLabs output.
        "approx": True,
    }


def _normalized_word(value: str) -> str:
    return "".join(character.casefold() for character in value if character.isalnum())


def fish_segments_to_alignment(text: str, segments: list[dict]) -> dict:
    """Map Fish word segments onto the exact narration characters.

    Fish normalizes punctuation in its transcript (for example ``I've`` may be
    returned as ``Ive``). Matching therefore uses only alphanumeric characters,
    while timing still covers the original punctuation. Any lexical mismatch
    raises instead of manufacturing approximate campaign timing.
    """
    characters = list(text)
    starts: list[float | None] = [None] * len(characters)
    ends: list[float | None] = [None] * len(characters)
    cursor = 0
    last_end = 0.0

    for segment in segments:
        expected = _normalized_word(str(segment.get("text") or ""))
        if not expected:
            continue
        while cursor < len(characters) and not characters[cursor].isalnum():
            cursor += 1
        first = cursor
        actual = ""
        final_alnum = None
        while cursor < len(characters) and len(actual) < len(expected):
            if characters[cursor].isalnum():
                actual += characters[cursor].casefold()
                final_alnum = cursor
            cursor += 1
        if actual != expected or final_alnum is None:
            context = "".join(characters[max(0, first - 18):min(len(characters), cursor + 18)])
            raise ValueError(
                "Fish timestamp words do not match narration: "
                f"expected segment {expected!r}, matched {actual!r} near {context!r}"
            )

        start = float(segment["start"])
        end = float(segment["end"])
        if start < last_end - 0.001 or end < start:
            raise ValueError("Fish timestamps are not monotonic")
        span = list(range(first, final_alnum + 1))
        unit = (end - start) / max(len(span), 1)
        for offset, index in enumerate(span):
            starts[index] = start + (unit * offset)
            ends[index] = start + (unit * (offset + 1))
        last_end = end

    if any(character.isalnum() and starts[index] is None
           for index, character in enumerate(characters)):
        raise ValueError("Fish timestamp words do not match narration")
    for index in range(len(characters)):
        if starts[index] is not None:
            continue
        previous = next((ends[position] for position in range(index - 1, -1, -1)
                         if ends[position] is not None), None)
        following = next((starts[position] for position in range(index + 1, len(characters))
                          if starts[position] is not None), None)
        boundary = float(previous if previous is not None else following or 0.0)
        starts[index] = boundary
        ends[index] = boundary
    return {
        "characters": characters,
        "character_start_times_seconds": [float(value) for value in starts],
        "character_end_times_seconds": [float(value) for value in ends],
        "approx": False,
        "source": "fish_word_segments",
    }


def cadence_metrics(text: str, alignment: dict) -> dict:
    """Measure pace and pause variation from the provider-native timeline."""
    characters = list(alignment.get("characters") or ())
    starts = list(alignment.get("character_start_times_seconds") or ())
    ends = list(alignment.get("character_end_times_seconds") or ())
    complete = (
        "".join(characters) == text
        and len(characters) == len(starts) == len(ends)
        and alignment.get("source") == "fish_word_segments"
        and alignment.get("approx") is False
        and all(float(start) <= float(end) for start, end in zip(starts, ends))
    )
    matches = list(re.finditer(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)?", text))
    duration = float(ends[-1]) if ends else 0.0
    word_pauses = []
    for first, second in zip(matches, matches[1:]):
        pause = float(starts[second.start()]) - float(ends[first.end() - 1])
        word_pauses.append(max(0.0, pause) * 1000)
    sentence_pauses = []
    for match in re.finditer(r"[.!?](?=\s|$)", text):
        next_word = next((word for word in matches if word.start() > match.start()), None)
        if next_word is not None:
            pause = float(starts[next_word.start()]) - float(ends[match.start()])
            sentence_pauses.append(round(max(0.0, pause) * 1000))
    return {
        "timestamp_complete": complete,
        "duration_seconds": duration,
        "words_per_minute": (len(matches) * 60 / duration if duration else 0.0),
        "sentence_pause_ms": sentence_pauses,
        "pause_variability_ms": (
            statistics.pstdev(word_pauses) if len(word_pauses) > 1 else 0.0
        ),
        "max_silence_ms": max(word_pauses, default=0.0),
    }


def select_best_voice_take(candidates: list[dict]) -> dict:
    eligible = []
    for item in candidates:
        duration = float(item.get("duration_seconds") or 0)
        wpm = float(item.get("words_per_minute") or 0)
        sentence_pauses = [float(value) for value in item.get("sentence_pause_ms") or ()]
        max_silence = float(item.get("max_silence_ms") or 0)
        if (
            item.get("timestamp_complete") is True
            and 50 <= duration <= 58
            and 155 <= wpm <= 165
            and sentence_pauses
            and all(250 <= pause <= 650 for pause in sentence_pauses)
            and (len(sentence_pauses) < 2 or max(sentence_pauses) - min(sentence_pauses) >= 80)
            and max_silence <= 1400
        ):
            eligible.append(item)
    if not eligible:
        raise RuntimeError(
            "no native Fish take passed exact alignment, 50-58 second duration, "
            "155-165 WPM, varied 250-650ms sentence-pause, and silence gates"
        )

    def score(item: dict) -> float:
        wpm = float(item.get("words_per_minute") or 0)
        variability = float(item.get("pause_variability_ms") or 0)
        duration = float(item.get("duration_seconds") or 0)
        return abs(wpm - 160) * 2 + abs(variability - 110) * .2 + abs(duration - 54)

    return min(eligible, key=score)


class FishAudioTTS:
    """Fish Audio timestamped SSE TTS using a fixed, reviewed public voice."""

    ext = "opus"

    def __init__(self, api_key, voice_id, model="s2.1-pro-free", *,
                 voice_name=None, temperature=0.55, top_p=0.75, speed=0.97,
                 volume=0, normalize_loudness=True, chunk_length=200,
                 mp3_bitrate=192, latency="normal", condition_on_previous_chunks=True):
        self.__key = api_key
        self.voice_id = voice_id
        self.voice_name = voice_name
        self.model = model
        self.temperature = temperature
        self.top_p = top_p
        self.speed = speed
        self.volume = volume
        self.normalize_loudness = normalize_loudness
        self.chunk_length = chunk_length
        self.mp3_bitrate = mp3_bitrate
        self.latency = latency
        self.condition_on_previous_chunks = condition_on_previous_chunks

    def __repr__(self):
        return f"FishAudioTTS(voice_id={self.voice_id!r}, model={self.model!r})"

    def for_take(self, spec: VoiceTakeSpec) -> "FishAudioTTS":
        """Clone the reviewed voice with one approved prosody profile."""
        return FishAudioTTS(
            api_key=self.__key,
            voice_id=self.voice_id,
            voice_name=self.voice_name,
            model=self.model,
            temperature=spec.temperature,
            top_p=spec.top_p,
            speed=spec.speed,
            volume=self.volume,
            normalize_loudness=self.normalize_loudness,
            chunk_length=self.chunk_length,
            mp3_bitrate=self.mp3_bitrate,
            latency=self.latency,
            condition_on_previous_chunks=self.condition_on_previous_chunks,
        )

    def synthesize(self, text, out_path) -> SceneAudio:
        response = requests.post(
            FISH_TTS_TIMESTAMPS,
            headers={
                "Authorization": f"Bearer {self.__key}",
                "Content-Type": "application/json",
                "model": self.model,
            },
            json={
                "text": text,
                "reference_id": self.voice_id,
                "temperature": self.temperature,
                "top_p": self.top_p,
                "prosody": {
                    "speed": self.speed,
                    "volume": self.volume,
                    "normalize_loudness": self.normalize_loudness,
                },
                "chunk_length": self.chunk_length,
                "normalize": True,
                "format": "opus",
                "sample_rate": 48000,
                "mp3_bitrate": self.mp3_bitrate,
                "latency": self.latency,
                "condition_on_previous_chunks": self.condition_on_previous_chunks,
            },
            stream=True,
            timeout=180,
        )
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            status = getattr(response, "status_code", None)
            if status in {400, 413, 422}:
                raise FullContextRejected("Fish rejected full-context narration") from exc
            raise
        audio_chunks: list[bytes] = []
        alignment_by_chunk: dict[int, dict] = {}
        for line in response.iter_lines(decode_unicode=True):
            if isinstance(line, bytes):
                line = line.decode("utf-8")
            if not line or not line.startswith("data:"):
                continue
            event = json.loads(line.removeprefix("data:").lstrip())
            audio_chunks.append(base64.b64decode(event["audio_base64"]))
            if event.get("alignment") is not None:
                chunk_seq = int(event["chunk_seq"])
                # Fish emits cumulative alignment snapshots for a chunk. The
                # documented contract is replacement, not segment merging.
                alignment_by_chunk[chunk_seq] = {
                    "offset": float(event["chunk_audio_offset_sec"]),
                    "segments": [dict(segment) for segment in
                                 event["alignment"].get("segments") or ()],
                    "content": str(event.get("content") or ""),
                }
        if not audio_chunks:
            raise RuntimeError("Fish Audio returned no audio chunks")
        if not alignment_by_chunk:
            raise RuntimeError("Fish Audio returned no timestamp alignment")

        segments = []
        for chunk_seq in sorted(alignment_by_chunk):
            item = alignment_by_chunk[chunk_seq]
            native_segments = sorted(
                item["segments"],
                key=lambda segment: (float(segment["start"]), float(segment["end"])),
            )
            for segment in native_segments:
                segments.append({
                    "text": segment["text"],
                    "start": float(segment["start"]) + item["offset"],
                    "end": float(segment["end"]) + item["offset"],
                })
        try:
            alignment = fish_segments_to_alignment(text, segments)
        except ValueError as exc:
            raise FullContextRejected("Fish timestamp words do not match narration") from exc
        Path(out_path).write_bytes(b"".join(audio_chunks))
        duration = max((segment["end"] for segment in segments), default=0.0)
        return SceneAudio(out_path, duration, alignment, len(text))


# --- ElevenLabs ------------------------------------------------------------

class ElevenLabsTTS:
    ext = "mp3"

    def __init__(self, api_key, voice_id, model="eleven_flash_v2_5",
                 stability=0.45, similarity_boost=0.75, style=0.25,
                 speaker_boost=True, speed=0.97, voice_name=None):
        # Stored under a private, non-obvious slot and kept out of repr.
        self.__key = api_key
        self.voice_id = voice_id
        self.model = model
        self.stability = stability
        self.similarity_boost = similarity_boost
        self.style = style
        self.speaker_boost = speaker_boost
        self.speed = speed
        self.voice_name = voice_name

    def __repr__(self):  # never leak the key
        return f"ElevenLabsTTS(voice_id={self.voice_id!r}, model={self.model!r})"

    def synthesize(self, text, out_path) -> SceneAudio:
        url = f"{ELEVENLABS_BASE}/{self.voice_id}/with-timestamps"
        resp = requests.post(
            url,
            headers={"xi-api-key": self.__key, "content-type": "application/json"},
            json={
                "text": text,
                "model_id": self.model,
                "voice_settings": {
                    "stability": self.stability,
                    "similarity_boost": self.similarity_boost,
                    "style": self.style,
                    "use_speaker_boost": self.speaker_boost,
                    "speed": self.speed,
                },
            },
            timeout=120,
        )
        resp.raise_for_status()
        data = resp.json()
        audio = base64.b64decode(data["audio_base64"])
        Path(out_path).write_bytes(audio)
        alignment = data["alignment"]
        ends = alignment.get("character_end_times_seconds") or [0.0]
        duration = ends[-1]
        return SceneAudio(out_path, duration, alignment, len(text))


def split_tts_sections(text: str, max_chars: int = 800) -> list[str]:
    """Split on sentence boundaries and never exceed the stable-VO limit."""
    if max_chars < 40:
        raise ValueError("max_chars must be at least 40")
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part.strip()]
    sections: list[str] = []
    current = ""
    for sentence in sentences:
        chunks = []
        remaining = sentence
        while len(remaining) > max_chars:
            split_at = remaining.rfind(" ", 0, max_chars + 1)
            split_at = split_at if split_at > 0 else max_chars
            chunks.append(remaining[:split_at])
            remaining = remaining[split_at:].lstrip()
        if remaining:
            chunks.append(remaining)
        for chunk in chunks:
            candidate = f"{current} {chunk}".strip()
            if current and len(candidate) > max_chars:
                sections.append(current)
                current = chunk
            else:
                current = candidate
    if current:
        sections.append(current)
    return sections


def merge_alignments(alignments: list[dict], separator: str = " ") -> dict:
    """Concatenate character alignments and offset each section in time."""
    characters: list[str] = []
    starts: list[float] = []
    ends: list[float] = []
    offset = 0.0
    approximate = False
    for index, alignment in enumerate(alignments):
        section_chars = list(alignment.get("characters") or ())
        section_starts = list(alignment.get("character_start_times_seconds") or ())
        section_ends = list(alignment.get("character_end_times_seconds") or ())
        if not (len(section_chars) == len(section_starts) == len(section_ends)):
            raise ValueError("alignment arrays differ in length")
        if index and separator:
            characters.extend(separator)
            starts.extend([offset] * len(separator))
            ends.extend([offset] * len(separator))
        characters.extend(section_chars)
        starts.extend(offset + float(value) for value in section_starts)
        ends.extend(offset + float(value) for value in section_ends)
        if section_ends:
            offset += float(section_ends[-1])
        approximate = approximate or bool(alignment.get("approx"))
    return {
        "characters": characters,
        "character_start_times_seconds": starts,
        "character_end_times_seconds": ends,
        "approx": approximate,
    }


def select_voice(voices: list[dict], candidates: list[str]) -> dict | None:
    """Select by explicit ordered name, never by fuzzy or cloned-voice guess."""
    by_name = {str(item.get("name") or "").casefold(): item for item in voices}
    for candidate in candidates:
        voice = by_name.get(candidate.casefold())
        if voice and voice.get("voice_id"):
            return {"name": voice["name"], "voice_id": voice["voice_id"]}
    return None


def fetch_voice_catalog(api_key: str, *, http_get=requests.get) -> list[dict]:
    response = http_get(
        ELEVENLABS_VOICES,
        headers={"xi-api-key": api_key},
        params={"page_size": 100},
        timeout=30,
    )
    response.raise_for_status()
    return list(response.json().get("voices") or ())


def fetch_shared_voices(api_key: str, search: str, *,
                        http_get=requests.get) -> list[dict]:
    response = http_get(
        ELEVENLABS_SHARED_VOICES,
        headers={"xi-api-key": api_key},
        params={"search": search, "page_size": 100, "language": "en"},
        timeout=30,
    )
    response.raise_for_status()
    return list(response.json().get("voices") or ())


def add_shared_voice(api_key: str, public_owner_id: str, voice_id: str,
                     name: str, *, http_post=requests.post) -> dict:
    response = http_post(
        f"https://api.elevenlabs.io/v1/voices/add/{public_owner_id}/{voice_id}",
        headers={"xi-api-key": api_key, "content-type": "application/json"},
        json={"new_name": name, "bookmarked": True},
        timeout=30,
    )
    response.raise_for_status()
    return {"name": name, "voice_id": response.json()["voice_id"]}


def _ffconcat_path(path: str) -> str:
    """Quote one absolute path for FFmpeg's concat demuxer syntax."""
    return "'" + str(Path(path).resolve()).replace("'", "'\\''") + "'"


def synthesize_master_voiceover(engine: TTSEngine, beat_texts: dict[str, str],
                                out_path: str, parts_dir: str, *,
                                max_chars: int = 800,
                                separator: str = "\n\n",
                                runner=subprocess.run) -> MasterAudio:
    """Synthesize one contextual narration, with a two-paragraph retry only.

    Beat alignments are sliced from the provider's continuous timestamp stream,
    so captions and browser actions keep exact narration anchors without
    resetting prosody at every sentence or beat.
    """
    parts_root = Path(parts_dir)
    parts_root.mkdir(parents=True, exist_ok=True)
    if not beat_texts:
        raise ValueError("voiceover has no sections")
    keys = list(beat_texts)
    full_text = separator.join(beat_texts.values())
    full_path = parts_root / f"000-full-context.{engine.ext}"
    section_manifest: list[dict] = []
    try:
        result = engine.synthesize(full_text, str(full_path))
        shutil.copy2(result.path, out_path)
        master_alignment = result.alignment
        section_manifest.append({
            "beat_keys": keys,
            "text": full_text,
            "char_count": result.char_count,
            "duration_seconds": result.duration,
            "path": result.path,
            "mode": "full_context",
        })
    except FullContextRejected:
        split_index = max(1, (len(keys) + 1) // 2)
        groups = (keys[:split_index], keys[split_index:])
        results = []
        for index, group in enumerate(groups):
            if not group:
                continue
            paragraph = separator.join(beat_texts[key] for key in group)
            part_path = parts_root / f"{index:03d}-paragraph.{engine.ext}"
            part = engine.synthesize(paragraph, str(part_path))
            results.append(part)
            section_manifest.append({
                "beat_keys": list(group),
                "text": paragraph,
                "char_count": part.char_count,
                "duration_seconds": part.duration,
                "path": part.path,
                "mode": "two_paragraph_retry",
            })
        concat_path = parts_root / "voiceover.concat.txt"
        concat_path.write_text("".join(f"file {_ffconcat_path(item.path)}\n" for item in results))
        command = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_path),
            "-vn", "-c:a", "libmp3lame", "-b:a", "192k", out_path,
        ]
        process = runner(command, capture_output=True, text=True, timeout=600)
        if process.returncode != 0:
            tail = "\n".join(process.stderr.splitlines()[-20:])
            raise RuntimeError(f"master voiceover concat failed:\n{tail}")
        master_alignment = merge_alignments([item.alignment for item in results], separator=separator)

    characters = list(master_alignment.get("characters") or ())
    if "".join(characters) != full_text:
        raise RuntimeError("master alignment does not match contextual narration")
    starts = list(master_alignment["character_start_times_seconds"])
    ends = list(master_alignment["character_end_times_seconds"])
    beat_alignments: dict[str, dict] = {}
    cursor = 0
    for key in keys:
        text = beat_texts[key]
        end = cursor + len(text)
        timeline_start = starts[cursor] if cursor < len(starts) else 0.0
        # Preserve the master take's absolute section position. The first beat
        # begins at video time zero but keeps any provider-native lead-in in its
        # local character timestamps; later beats start at their true audio time.
        base = 0.0 if cursor == 0 else timeline_start
        beat_alignments[key] = {
            "characters": characters[cursor:end],
            "character_start_times_seconds": [value - base for value in starts[cursor:end]],
            "character_end_times_seconds": [value - base for value in ends[cursor:end]],
            "approx": bool(master_alignment.get("approx")),
            "source": master_alignment.get("source", "contextual_master"),
            "timeline_start_seconds": 0.0 if cursor == 0 else timeline_start,
            "separator_length": len(separator),
        }
        cursor = end + len(separator)
    duration = (master_alignment.get("character_end_times_seconds") or [0.0])[-1]
    return MasterAudio(
        path=out_path,
        duration=float(duration),
        alignment=master_alignment,
        beat_alignments=beat_alignments,
        sections=section_manifest,
    )


# --- macOS say fallback ----------------------------------------------------

class MacSayTTS:
    ext = "m4a"

    def __init__(self, voice=None, rate=None):
        self.voice = voice
        self.rate = rate  # words per minute; None = system default

    def synthesize(self, text, out_path) -> SceneAudio:
        with tempfile.NamedTemporaryFile(suffix=".aiff", delete=False) as tf:
            aiff = tf.name
        try:
            say_cmd = ["say", "-o", aiff]
            if self.voice:
                say_cmd += ["-v", self.voice]
            if self.rate:
                say_cmd += ["-r", str(self.rate)]
            say_cmd += [text]
            subprocess.run(say_cmd, check=True, capture_output=True, timeout=120)
            subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", aiff, out_path],
                           check=True, capture_output=True, timeout=120)
        finally:
            Path(aiff).unlink(missing_ok=True)
        duration = ffprobe_duration(out_path)
        alignment = approx_char_alignment(text, duration)
        return SceneAudio(out_path, duration, alignment, len(text))
