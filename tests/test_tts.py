# @status: green, exercises auditreel/tts.py
# @issues: none
# @todo: none

"""tts.py, Fish Audio/legacy ElevenLabs/macOS `say` implementations."""

import base64
import json
import shutil

import pytest

from auditreel.narration import tts

HAVE_SAY = shutil.which("say") is not None and shutil.which("afconvert") is not None


# --- key resolution --------------------------------------------------------

class _Runner:
    """Fake subprocess runner: returns a secret only for a named lookup."""

    def __init__(self, hits):
        self.hits = hits  # {arg_substring: secret}
        self.calls = []

    def __call__(self, args, **kw):
        self.calls.append(args)
        joined = " ".join(args)
        for needle, secret in self.hits.items():
            if needle in joined:
                return _Proc(0, secret + "\n")
        return _Proc(1, "")


class _Proc:
    def __init__(self, code, out):
        self.returncode = code
        self.stdout = out
        self.stderr = ""


def test_resolve_key_prefers_brain_secret():
    runner = _Runner({"brain-secret get elevenlabs": "sk-brain"})
    key = tts.resolve_elevenlabs_key(
        names=["elevenlabs"], brain_secret_bin="brain-secret",
        security_bin="/usr/bin/security", env={}, runner=runner,
    )
    assert key == "sk-brain"


def test_resolve_key_falls_back_to_security_then_env():
    runner = _Runner({"find-generic-password -s elevenlabs": "sk-keychain"})
    key = tts.resolve_elevenlabs_key(
        names=["elevenlabs"], env={}, runner=runner,
    )
    assert key == "sk-keychain"

    empty = _Runner({})
    key2 = tts.resolve_elevenlabs_key(
        names=["elevenlabs"], env={"ELEVENLABS_API_KEY": "sk-env"}, runner=empty,
    )
    assert key2 == "sk-env"


def test_resolve_key_returns_none_when_absent():
    key = tts.resolve_elevenlabs_key(names=["elevenlabs"], env={}, runner=_Runner({}))
    assert key is None


def test_resolve_fish_key_reads_existing_lowercase_dotenv_without_mutating_env(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "UNRELATED=value\n"
        "fish_audio_apikey='fish-secret' # user supplied key\n"
    )
    env = {}
    key = tts.resolve_fish_audio_key(
        dotenv_path=dotenv,
        env=env,
        names=["fish_audio_apikey", "FISH_AUDIO_API_KEY", "FISH_API_KEY"],
    )
    assert key == "fish-secret"
    assert env == {}


def test_resolve_fish_key_prefers_environment_over_dotenv(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("fish_audio_apikey=from-file\n")
    key = tts.resolve_fish_audio_key(
        dotenv_path=dotenv,
        env={"FISH_API_KEY": "from-env"},
        names=["FISH_API_KEY", "fish_audio_apikey"],
    )
    assert key == "from-env"


# --- approximate alignment (offline fallback) ------------------------------

def test_approx_char_alignment_spans_duration_and_matches_text():
    text = "hi there friend"
    align = tts.approx_char_alignment(text, duration=3.0)
    assert align["characters"] == list(text)
    starts = align["character_start_times_seconds"]
    ends = align["character_end_times_seconds"]
    assert starts[0] == 0.0
    assert abs(ends[-1] - 3.0) < 1e-6
    # Monotonic non-decreasing.
    assert all(a <= b for a, b in zip(starts, starts[1:]))


def test_approx_alignment_feeds_caption_word_grouping():
    from auditreel import captions

    align = tts.approx_char_alignment("one two three", duration=3.0)
    words = captions.words_from_alignment(align)
    assert [w.text for w in words] == ["one", "two", "three"]
    assert words[0].start == 0.0
    assert words[-1].end == pytest.approx(3.0, abs=1e-6)


# --- Fish Audio (no network; monkeypatched HTTP) ---------------------------

def test_fish_word_segments_become_exact_character_alignment():
    alignment = tts.fish_segments_to_alignment(
        "Hello, world.",
        [
            {"text": "Hello", "start": 0.0, "end": 0.4},
            {"text": "world", "start": 0.5, "end": 0.9},
        ],
    )
    assert alignment["characters"] == list("Hello, world.")
    assert alignment["character_start_times_seconds"][0] == pytest.approx(0.0)
    assert alignment["character_end_times_seconds"][4] == pytest.approx(0.4)
    assert alignment["character_start_times_seconds"][7] == pytest.approx(0.5)
    assert alignment["character_end_times_seconds"][-1] == pytest.approx(0.9)
    assert alignment["approx"] is False
    assert alignment["source"] == "fish_word_segments"


def test_fish_alignment_accepts_apostrophe_normalization():
    alignment = tts.fish_segments_to_alignment(
        "I've checked it.",
        [
            {"text": "Ive", "start": 0.0, "end": 0.3},
            {"text": "checked", "start": 0.3, "end": 0.8},
            {"text": "it", "start": 0.8, "end": 1.0},
        ],
    )
    assert "".join(alignment["characters"]) == "I've checked it."
    assert alignment["approx"] is False


def test_fish_audio_stream_appends_audio_and_replaces_alignment_snapshots(tmp_path, monkeypatch):
    events = [
        {
            "audio_base64": base64.b64encode(b"ID3-a").decode(),
            "content": "Hello world",
            "alignment": {
                "audio_duration": 0.4,
                "segments": [{"text": "Hello", "start": 0.0, "end": 0.4}],
            },
            "chunk_seq": 0,
            "chunk_audio_offset_sec": 0.0,
        },
        {
            "audio_base64": base64.b64encode(b"-b").decode(),
            "content": "Hello world",
            "alignment": {
                "audio_duration": 0.9,
                "segments": [
                    {"text": "Hello", "start": 0.0, "end": 0.4},
                    {"text": "world", "start": 0.5, "end": 0.9},
                ],
            },
            "chunk_seq": 0,
            "chunk_audio_offset_sec": 0.0,
        },
    ]
    captured = {}

    class Response:
        def raise_for_status(self):
            pass

        def iter_lines(self, decode_unicode=False):
            assert decode_unicode is True
            return [f"data: {json.dumps(event)}" for event in events]

    def post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return Response()

    monkeypatch.setattr(tts.requests, "post", post)
    engine = tts.FishAudioTTS(
        api_key="fish-secret",
        voice_id="advisor-id",
        voice_name="Professional Business Advisor",
        model="s2.1-pro",
    )
    output = tmp_path / "voice.opus"
    result = engine.synthesize("Hello world", str(output))

    assert output.read_bytes() == b"ID3-a-b"
    assert result.duration == pytest.approx(0.9)
    assert result.alignment["approx"] is False
    assert len(result.alignment["characters"]) == len("Hello world")
    assert captured["stream"] is True
    assert captured["headers"]["Authorization"] == "Bearer fish-secret"
    assert captured["headers"]["model"] == "s2.1-pro"
    assert captured["json"]["reference_id"] == "advisor-id"
    assert captured["json"]["format"] == "opus"
    assert captured["json"]["sample_rate"] == 48000
    assert captured["json"]["prosody"]["speed"] == 0.97
    assert "fish-secret" not in repr(engine)


def test_fish_audio_replaces_partial_terminal_alignment_snapshot_and_blocks(tmp_path, monkeypatch):
    events = [
        {
            "audio_base64": base64.b64encode(b"ID3-a").decode(),
            "alignment": {"segments": [
                {"text": "One", "start": 0.0, "end": 0.3},
                {"text": "complete", "start": 0.3, "end": 0.8},
            ]},
            "chunk_seq": 0,
            "chunk_audio_offset_sec": 0.0,
        },
        {
            "audio_base64": base64.b64encode(b"-b").decode(),
            "alignment": {"segments": [
                {"text": "sentence", "start": 0.8, "end": 1.2},
            ]},
            "chunk_seq": 0,
            "chunk_audio_offset_sec": 0.0,
        },
    ]

    class Response:
        def raise_for_status(self):
            pass

        def iter_lines(self, decode_unicode=False):
            return [f"data: {json.dumps(event)}" for event in events]

    monkeypatch.setattr(tts.requests, "post", lambda *args, **kwargs: Response())
    with pytest.raises(tts.FullContextRejected, match="timestamp words do not match narration"):
        tts.FishAudioTTS("secret", "voice").synthesize(
            "One complete sentence", str(tmp_path / "voice.opus")
        )


def test_fish_audio_never_manufactures_a_missing_tail_word(tmp_path, monkeypatch):
    event = {
        "audio_base64": base64.b64encode(b"ID3-audio").decode(),
        "content": "One complete sentence",
        "alignment": {
            "audio_duration": 1.2,
            "segments": [
                {"text": "One", "start": 0.0, "end": 0.3},
                {"text": "complete", "start": 0.3, "end": 0.8},
            ],
        },
        "chunk_seq": 0,
        "chunk_audio_offset_sec": 0.0,
    }

    class Response:
        def raise_for_status(self):
            pass

        def iter_lines(self, decode_unicode=False):
            return [f"data: {json.dumps(event)}"]

    monkeypatch.setattr(tts.requests, "post", lambda *args, **kwargs: Response())
    with pytest.raises(tts.FullContextRejected, match="timestamp words do not match narration"):
        tts.FishAudioTTS("secret", "voice").synthesize(
            "One complete sentence", str(tmp_path / "voice.opus")
        )


def test_fish_audio_fails_closed_when_timestamp_text_does_not_match(tmp_path, monkeypatch):
    event = {
        "audio_base64": base64.b64encode(b"audio").decode(),
        "content": "different",
        "alignment": {
            "audio_duration": 0.5,
            "segments": [{"text": "different", "start": 0.0, "end": 0.5}],
        },
        "chunk_seq": 0,
        "chunk_audio_offset_sec": 0.0,
    }

    class Response:
        def raise_for_status(self):
            pass

        def iter_lines(self, decode_unicode=False):
            return [f"data: {json.dumps(event)}"]

    monkeypatch.setattr(tts.requests, "post", lambda *args, **kwargs: Response())
    engine = tts.FishAudioTTS("secret", "voice")
    with pytest.raises(RuntimeError, match="timestamp words do not match narration"):
        engine.synthesize("expected", str(tmp_path / "voice.mp3"))


def test_campaign_voice_takes_lock_the_three_human_cadence_options():
    assert [item.to_dict() for item in tts.campaign_voice_take_specs()] == [
        {"take_id": "A", "speed": 0.94, "temperature": 0.70, "top_p": 0.70},
        {"take_id": "B", "speed": 0.92, "temperature": 0.75, "top_p": 0.80},
        {"take_id": "C", "speed": 0.96, "temperature": 0.65, "top_p": 0.65},
    ]


def test_cadence_metrics_require_native_complete_timestamps_and_score_natural_pauses():
    text = "One clear point. Another useful point."
    alignment = tts.fish_segments_to_alignment(text, [
        {"text": "One", "start": 0.0, "end": 0.25},
        {"text": "clear", "start": 0.33, "end": 0.62},
        {"text": "point", "start": 0.69, "end": 0.98},
        {"text": "Another", "start": 1.31, "end": 1.70},
        {"text": "useful", "start": 1.79, "end": 2.10},
        {"text": "point", "start": 2.22, "end": 2.55},
    ])

    metrics = tts.cadence_metrics(text, alignment)

    assert metrics["timestamp_complete"] is True
    assert metrics["sentence_pause_ms"] == [330]
    assert metrics["pause_variability_ms"] > 0
    assert metrics["words_per_minute"] > 0


def test_take_selection_blocks_incomplete_alignment_and_prefers_target_cadence():
    selected = tts.select_best_voice_take([
        {"take_id": "A", "timestamp_complete": True, "words_per_minute": 162,
         "pause_variability_ms": 30, "duration_seconds": 57,
         "sentence_pause_ms": [280, 370], "max_silence_ms": 800},
        {"take_id": "B", "timestamp_complete": True, "words_per_minute": 160,
         "pause_variability_ms": 115, "duration_seconds": 55,
         "sentence_pause_ms": [310, 450], "max_silence_ms": 700},
        {"take_id": "C", "timestamp_complete": False, "words_per_minute": 140,
         "pause_variability_ms": 140, "duration_seconds": 55,
         "sentence_pause_ms": [300], "max_silence_ms": 700},
    ])
    assert selected["take_id"] == "B"

    with pytest.raises(RuntimeError, match="native Fish take"):
        tts.select_best_voice_take([
            {"take_id": "A", "timestamp_complete": False, "words_per_minute": 140,
             "pause_variability_ms": 100, "duration_seconds": 70},
        ])


# --- ElevenLabs legacy regression (no network; monkeypatched HTTP) ---------

def test_elevenlabs_writes_mp3_and_alignment(tmp_path, monkeypatch):
    fake_audio = b"ID3fake-mp3-bytes"
    payload = {
        "audio_base64": base64.b64encode(fake_audio).decode(),
        "alignment": {
            "characters": list("hi"),
            "character_start_times_seconds": [0.0, 0.2],
            "character_end_times_seconds": [0.2, 0.5],
        },
    }

    class _Resp:
        status_code = 200

        def json(self):
            return payload

        def raise_for_status(self):
            pass

    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _Resp()

    monkeypatch.setattr(tts.requests, "post", fake_post)

    engine = tts.ElevenLabsTTS(api_key="sk-test", voice_id="VID", model="eleven_flash_v2_5")
    out = tmp_path / "a.mp3"
    result = engine.synthesize("hi", str(out))

    assert out.read_bytes() == fake_audio
    assert result.alignment["characters"] == ["h", "i"]
    assert result.char_count == 2
    assert result.duration == pytest.approx(0.5)
    # Correct endpoint + auth header + voice settings.
    assert "with-timestamps" in captured["url"] and "VID" in captured["url"]
    assert captured["headers"]["xi-api-key"] == "sk-test"
    assert captured["json"]["model_id"] == "eleven_flash_v2_5"
    assert captured["json"]["voice_settings"]["stability"] == 0.45
    assert captured["json"]["voice_settings"]["similarity_boost"] == 0.75
    assert captured["json"]["voice_settings"]["speed"] == 0.97


def test_split_sections_stays_under_provider_limit_and_preserves_text():
    text = " ".join(["This is one evidence-backed sentence."] * 80)
    sections = tts.split_tts_sections(text, max_chars=300)
    assert len(sections) > 1
    assert all(len(section) <= 300 for section in sections)
    assert " ".join(sections) == text


def test_offset_alignment_builds_continuous_master_timeline():
    first = tts.approx_char_alignment("one", 1.0)
    second = tts.approx_char_alignment("two", 2.0)
    merged = tts.merge_alignments([first, second], separator=" ")
    assert "".join(merged["characters"]) == "one two"
    assert merged["character_start_times_seconds"][4] == pytest.approx(1.0)
    assert merged["character_end_times_seconds"][-1] == pytest.approx(3.0)


def test_voice_priority_resolves_trusted_advisor_then_hale_then_bryan():
    voices = [
        {"name": "Bryan", "voice_id": "b"},
        {"name": "The Trusted Business Advisor", "voice_id": "trusted"},
        {"name": "Hale", "voice_id": "h"},
    ]
    selected = tts.select_voice(voices, [
        "The Trusted Business Advisor", "Hale", "Bryan"
    ])
    assert selected == {"name": "The Trusted Business Advisor", "voice_id": "trusted"}


def test_voice_priority_returns_none_when_no_candidate_is_available():
    assert tts.select_voice([{"name": "Test Voice", "voice_id": "old"}], ["Hale"]) is None


def test_shared_voice_search_and_add_use_documented_endpoints():
    calls = []

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self.payload

    def get(url, **kwargs):
        calls.append(("get", url, kwargs))
        return Response({"voices": [{"name": "Jon", "voice_id": "shared"}]})

    def post(url, **kwargs):
        calls.append(("post", url, kwargs))
        return Response({"voice_id": "saved"})

    voices = tts.fetch_shared_voices("secret", "business advisor", http_get=get)
    saved = tts.add_shared_voice(
        "secret", "owner", "shared", "Jon", http_post=post
    )
    assert voices[0]["voice_id"] == "shared"
    assert saved == {"name": "Jon", "voice_id": "saved"}
    assert calls[0][1].endswith("/v1/shared-voices")
    assert "/v1/voices/add/owner/shared" in calls[1][1]
    assert calls[1][2]["json"]["bookmarked"] is True


def test_master_voice_uses_one_contextual_request_and_returns_per_beat_alignment(tmp_path):
    class Engine:
        ext = "mp3"
        voice_name = "Hale"

        def __init__(self):
            self.calls = []

        def synthesize(self, text, out_path):
            self.calls.append(text)
            from pathlib import Path
            Path(out_path).write_bytes(b"audio")
            alignment = tts.approx_char_alignment(text, 1.0)
            return tts.SceneAudio(out_path, 1.0, alignment, len(text))

    def runner(command, **kwargs):
        from pathlib import Path
        Path(command[-1]).write_bytes(b"master")
        return _Proc(0, "")

    engine = Engine()
    result = tts.synthesize_master_voiceover(
        engine,
        {"cold_open": "One sentence.", "cta": "Book ten minutes."},
        str(tmp_path / "voiceover.mp3"),
        str(tmp_path / "parts"),
        runner=runner,
    )
    assert result.path.endswith("voiceover.mp3")
    assert result.duration == pytest.approx(1.0)
    assert set(result.beat_alignments) == {"cold_open", "cta"}
    assert "".join(result.alignment["characters"]) == "One sentence.\n\nBook ten minutes."
    assert engine.calls == ["One sentence.\n\nBook ten minutes."]
    assert result.sections[0]["mode"] == "full_context"


def test_master_voice_retries_as_two_contextual_paragraphs_only_after_rejection(tmp_path):
    class Engine:
        ext = "mp3"

        def __init__(self):
            self.calls = []

        def synthesize(self, text, out_path):
            from pathlib import Path
            self.calls.append(text)
            if len(self.calls) == 1:
                raise tts.FullContextRejected("provider rejected full context")
            Path(out_path).write_bytes(b"audio")
            return tts.SceneAudio(out_path, 1.0, tts.approx_char_alignment(text, 1.0), len(text))

    def runner(command, **kwargs):
        from pathlib import Path
        Path(command[-1]).write_bytes(b"master")
        return _Proc(0, "")

    engine = Engine()
    result = tts.synthesize_master_voiceover(
        engine,
        {"hook": "One short hook.", "search": "Show the live search.", "cta": "Decide for yourself."},
        str(tmp_path / "voiceover.mp3"),
        str(tmp_path / "parts"),
        runner=runner,
    )
    assert len(engine.calls) == 3
    assert all(section["mode"] == "two_paragraph_retry" for section in result.sections)


def test_elevenlabs_never_logs_key(tmp_path, monkeypatch):
    # The api_key must not be stored as a plain attribute name that could leak;
    # it is only sent in the request header.
    def fake_post(url, headers=None, json=None, timeout=None):
        class _R:
            status_code = 200
            def json(self_inner):
                return {"audio_base64": base64.b64encode(b"x").decode(),
                        "alignment": {"characters": ["x"],
                                      "character_start_times_seconds": [0.0],
                                      "character_end_times_seconds": [0.1]}}
            def raise_for_status(self_inner):
                pass
        return _R()

    monkeypatch.setattr(tts.requests, "post", fake_post)
    engine = tts.ElevenLabsTTS(api_key="sk-secret", voice_id="V", model="eleven_flash_v2_5")
    engine.synthesize("x", str(tmp_path / "a.mp3"))
    # repr must not expose the key.
    assert "sk-secret" not in repr(engine)


# --- macOS say fallback (real, offline) ------------------------------------

@pytest.mark.smoke
@pytest.mark.skipif(not HAVE_SAY, reason="say/afconvert not available")
def test_macsay_synthesizes_real_audio(tmp_path):
    engine = tts.MacSayTTS()
    out = tmp_path / f"a.{engine.ext}"
    result = engine.synthesize("Hey, this is a quick two minute audit.", str(out))
    assert out.exists() and out.stat().st_size > 0
    assert result.duration > 0.5
    assert result.alignment["characters"]
    assert result.char_count == len("Hey, this is a quick two minute audit.")
    # Alignment ends near the true audio duration.
    assert abs(result.alignment["character_end_times_seconds"][-1] - result.duration) < 0.01
