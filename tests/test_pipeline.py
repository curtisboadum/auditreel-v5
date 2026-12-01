# @status: green, exercises auditreel/pipeline.py pure helpers
# @issues: none
# @todo: none

"""pipeline.py, orchestration helpers (offsets, clip assembly, engine pick)."""

import dataclasses
import os

import pytest

from auditreel import pipeline
from auditreel.compose import SceneClip
from auditreel.facts import AuditFacts, CompetitorFacts


def test_scene_offsets_are_cumulative():
    order = ["intro", "their_listing", "gap"]
    durations = {"intro": 10.0, "their_listing": 20.0, "gap": 15.0}
    offsets = pipeline.scene_offsets(order, durations)
    assert offsets == {"intro": 0.0, "their_listing": 10.0, "gap": 30.0}


def test_caption_scenes_pairs_offset_with_alignment():
    order = ["intro", "gap"]
    durations = {"intro": 5.0, "gap": 4.0}
    alignments = {"intro": {"a": 1}, "gap": {"b": 2}}
    scenes = pipeline.caption_scenes(order, alignments, durations)
    assert scenes == [
        {"offset": 0.0, "alignment": {"a": 1}},
        {"offset": 5.0, "alignment": {"b": 2}},
    ]


def test_build_clips_orders_and_tags_kinds():
    order = ["intro", "their_listing"]
    video_map = {"intro": ("card_intro.png", "still"),
                 "their_listing": ("scene_their.mp4", "clip")}
    audio_map = {"intro": ("a_intro.m4a", 9.0),
                 "their_listing": ("a_their.m4a", 21.0)}
    clips = pipeline.build_clips(order, video_map, audio_map)
    assert clips == [
        SceneClip("card_intro.png", "a_intro.m4a", "still", 9.0),
        SceneClip("scene_their.mp4", "a_their.m4a", "clip", 21.0),
    ]


def test_fish_cost_uses_utf8_bytes_and_free_model_costs_zero():
    assert pipeline.estimate_tts_cost("café", "s2.1-pro", "fish_audio") == pytest.approx(
        5 / 1_000_000 * 15
    )
    assert pipeline.estimate_tts_cost("café", "s2.1-pro-free", "fish_audio") == 0


def test_select_engine_uses_macsay_without_key(monkeypatch):
    monkeypatch.setattr(pipeline.tts, "resolve_fish_audio_key", lambda *a, **k: None)
    settings = _settings()
    engine, name = pipeline.select_engine(settings, force=None)
    assert name == "macsay"
    assert engine.ext == "m4a"


def test_select_engine_uses_fish_audio_with_key(monkeypatch):
    monkeypatch.setattr(pipeline.tts, "resolve_fish_audio_key", lambda *a, **k: "fish-x")
    settings = _settings()
    engine, name = pipeline.select_engine(settings, force=None)
    assert name == "fish_audio"
    assert engine.ext == "opus"
    assert engine.voice_name == "Professional Business Advisor"
    assert engine.model == "s2.1-pro-free"


def test_force_macsay_ignores_key(monkeypatch):
    monkeypatch.setattr(pipeline.tts, "resolve_fish_audio_key", lambda *a, **k: "fish-x")
    engine, name = pipeline.select_engine(_settings(), force="macsay")
    assert name == "macsay"


class _FakeEngine:
    ext = "mp3"
    model = "eleven_flash_v2_5"

    def __init__(self, fail_keys=()):
        self.calls = []
        self.fail_keys = set(fail_keys)

    def synthesize(self, text, path):
        self.calls.append(text)
        open(path, "w").write("x")
        if text in self.fail_keys:
            raise RuntimeError(f"synth failed for {text}")
        from auditreel.tts import SceneAudio
        return SceneAudio(path, 1.0, {
            "characters": ["x"], "character_start_times_seconds": [0.0],
            "character_end_times_seconds": [1.0]}, len(text))


class _SpyLedger:
    def __init__(self, cap=5.0, spend=0.0):
        self.checks, self.records = [], []
        self._cap, self._spend = cap, spend

    def check(self, cost):
        self.checks.append(cost)

    def record(self, *args):
        self.records.append(args)

    def remaining(self):
        return self._cap - self._spend


def test_tts_precheck_and_records_once_per_scene(tmp_path):
    script = {k: k for k in pipeline.SCENE_ORDER}
    engine, ledger = _FakeEngine(), _SpyLedger()
    pipeline._stage_tts(engine, "elevenlabs", script, str(tmp_path), ledger, resume=False)
    assert len(ledger.checks) == 1  # one aggregate pre-check
    assert len(ledger.records) == len(pipeline.SCENE_ORDER)  # billed per scene


def test_tts_precheck_excludes_cached_scenes(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.compose, "ffprobe_duration", lambda p: 1.0)
    script = {k: k for k in pipeline.SCENE_ORDER}
    for k in ("intro", "cta"):  # pre-cache two scenes (with matching input hash)
        (tmp_path / f"audio_{k}.mp3").write_text("x")
        (tmp_path / f"align_{k}.json").write_text(
            '{"characters":["x"],"character_start_times_seconds":[0.0],'
            '"character_end_times_seconds":[1.0]}')
        (tmp_path / f"audio_{k}.hash").write_text(pipeline._content_hash(script[k]))
    engine, ledger = _FakeEngine(), _SpyLedger()
    pipeline._stage_tts(engine, "elevenlabs", script, str(tmp_path), ledger, resume=True)
    assert len(engine.calls) == len(pipeline.SCENE_ORDER) - 2  # only uncached synthesized
    uncached = sum(len(k) for k in pipeline.SCENE_ORDER if k not in ("intro", "cta"))
    assert ledger.checks[0] == uncached / 1000 * pipeline._rate("eleven_flash_v2_5")


def test_tts_does_not_bill_a_non_5xx_failure(tmp_path):
    # A plain failure (or 4xx/quota) is NOT billed; scenes that succeeded before
    # it ARE. This is the 401-on-quota case that must not over-count the cap.
    script = {k: k for k in pipeline.SCENE_ORDER}
    engine, ledger = _FakeEngine(fail_keys={"gap"}), _SpyLedger()
    with pytest.raises(RuntimeError):
        pipeline._stage_tts(engine, "elevenlabs", script, str(tmp_path), ledger, resume=False)
    assert not any(rec[2] == len("gap") for rec in ledger.records)
    assert any(rec[2] == len("intro") for rec in ledger.records)  # earlier success billed


def test_tts_bills_a_5xx_failure(tmp_path):
    import requests

    class _E5xx(_FakeEngine):
        def synthesize(self, text, path):
            self.calls.append(text)
            open(path, "w").write("x")
            if text in self.fail_keys:
                resp = requests.Response()
                resp.status_code = 502
                raise requests.HTTPError("server error", response=resp)
            from auditreel.tts import SceneAudio
            return SceneAudio(path, 1.0, {"characters": ["x"],
                              "character_start_times_seconds": [0.0],
                              "character_end_times_seconds": [1.0]}, len(text))

    engine, ledger = _E5xx(fail_keys={"intro"}), _SpyLedger()
    with pytest.raises(requests.HTTPError):
        pipeline._stage_tts(engine, "elevenlabs", {k: k for k in pipeline.SCENE_ORDER},
                            str(tmp_path), ledger, resume=False)
    assert any(rec[2] == len("intro") for rec in ledger.records)  # 5xx = billed


def test_resume_regenerates_audio_when_narration_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.compose, "ffprobe_duration", lambda p: 1.0)
    script = {k: k for k in pipeline.SCENE_ORDER}

    engine1 = _FakeEngine()
    pipeline._stage_tts(engine1, "macsay", script, str(tmp_path), None, resume=False)
    assert len(engine1.calls) == len(pipeline.SCENE_ORDER)

    # Same script on resume: nothing re-synthesized (hashes match).
    engine2 = _FakeEngine()
    pipeline._stage_tts(engine2, "macsay", script, str(tmp_path), None, resume=True)
    assert engine2.calls == []

    # One scene's text changed: only that scene is re-synthesized.
    changed = dict(script, gap="a totally different gap line")
    engine3 = _FakeEngine()
    pipeline._stage_tts(engine3, "macsay", changed, str(tmp_path), None, resume=True)
    assert engine3.calls == ["a totally different gap line"]


def _demo_facts(**over):
    base = dict(
        entity_id="lead1", name="Example Dry Roofing", trade="roofing", city="Tampa",
        state="FL", rating=4.5, review_count=201, website="https://x.com",
        website_status="DEAD", maps_url="https://maps/x", flaw=None,
        flaw_confidence=None, best_review=None, owner_name=None, owner_verified=False,
        score=82, competitor=CompetitorFacts("c", "Sample Peak Roofing", 1892, 4.8, "https://maps/w"),
    )
    base.update(over)
    return AuditFacts(**base)


def test_resume_rerenders_cards_when_context_changes(tmp_path, monkeypatch):
    calls = []

    def fake_render(af, settings, out_dir):
        paths = {}
        for k in pipeline.CARD_SCENES:
            p = os.path.join(out_dir, f"card_{k}.png")
            open(p, "w").write("png")
            paths[k] = p
        calls.append(1)
        return paths

    monkeypatch.setattr(pipeline.cards, "render_cards", fake_render)
    settings = {"brand": {"cta_url": "https://cal.com/x"}}

    pipeline._stage_cards(_demo_facts(), settings, str(tmp_path), resume=False)
    assert len(calls) == 1
    pipeline._stage_cards(_demo_facts(), settings, str(tmp_path), resume=True)
    assert len(calls) == 1  # unchanged context -> reused
    pipeline._stage_cards(_demo_facts(review_count=999), settings, str(tmp_path), resume=True)
    assert len(calls) == 2  # changed gap number -> re-rendered


import contextlib


@contextlib.contextmanager
def _fake_session(headless=True):
    yield object()


def test_verify_facts_updates_numbers_and_passes_gap(monkeypatch):
    af = _demo_facts(review_count=201,
                     competitor=CompetitorFacts("c", "Sample Peak", 1892, 4.8, "u"))
    monkeypatch.setattr(pipeline.recorder, "browser_session", _fake_session)
    scraped = iter([{"review_count": 210, "rating": 4.6}, {"review_count": 1900, "rating": 4.8}])
    monkeypatch.setattr(pipeline.recorder, "scrape_listing_stats",
                        lambda s, u, name=None: next(scraped))
    out = pipeline._verify_facts_live(af, {"facts": {"verify_live": True, "min_gap_ratio": 2.0}}, True)
    assert out.review_count == 210 and out.rating == 4.6
    assert out.competitor.review_count == 1900


def test_verify_facts_halts_when_live_gap_breaks(monkeypatch):
    af = _demo_facts(review_count=201,
                     competitor=CompetitorFacts("c", "W", 1892, 4.8, "u"))
    monkeypatch.setattr(pipeline.recorder, "browser_session", _fake_session)
    scraped = iter([{"review_count": 1900}, {"review_count": 1892}])  # lead caught up
    monkeypatch.setattr(pipeline.recorder, "scrape_listing_stats", lambda s, u, name=None: next(scraped))
    with pytest.raises(pipeline.facts_mod.NotVideoReadyError):
        pipeline._verify_facts_live(af, {"facts": {"verify_live": True, "min_gap_ratio": 2.0}}, True)


def test_verify_facts_keeps_stored_on_empty_scrape(monkeypatch):
    af = _demo_facts(review_count=201,
                     competitor=CompetitorFacts("c", "W", 1892, 4.8, "u"))
    monkeypatch.setattr(pipeline.recorder, "browser_session", _fake_session)
    monkeypatch.setattr(pipeline.recorder, "scrape_listing_stats", lambda s, u, name=None: {})
    out = pipeline._verify_facts_live(af, {"facts": {"verify_live": True, "min_gap_ratio": 2.0}}, True)
    assert out.review_count == 201 and out.competitor.review_count == 1892


def test_verify_facts_noop_when_disabled():
    af = _demo_facts()
    assert pipeline._verify_facts_live(af, {"facts": {"verify_live": False}}, True) is af


def test_verify_flips_stale_no_site_when_live_site_found(monkeypatch):
    # Stored audit says no website, but the live listing shows a working site.
    af = _demo_facts(website=None, website_status="NONE", review_count=55,
                     competitor=CompetitorFacts("c", "Big Co", 1519, 4.9, "u"))
    assert af.has_website is False
    monkeypatch.setattr(pipeline.recorder, "browser_session", _fake_session)
    scraped = iter([{"review_count": 55, "website": "blueworkscompany.example"},
                    {"review_count": 1519}])
    monkeypatch.setattr(pipeline.recorder, "scrape_listing_stats",
                        lambda s, u, name=None: next(scraped))
    monkeypatch.setattr(pipeline, "_probe_website_live", lambda url, timeout=8: True)
    out = pipeline._verify_facts_live(
        af, {"facts": {"verify_live": True, "min_gap_ratio": 2.0}}, True)
    assert out.has_website is True
    assert out.website == "https://blueworkscompany.example"


def test_probe_website_is_three_state(monkeypatch):
    import requests

    class _Resp:
        def __init__(self, code, content):
            self.status_code = code
            self.content = content

    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(200, b"x" * 600))
    assert pipeline._probe_website_live("http://x") is True
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(200, b"x" * 10))
    assert pipeline._probe_website_live("http://x") is None  # tiny body
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(404, b"x" * 600))
    assert pipeline._probe_website_live("http://x") is False
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(403, b"x" * 600))
    assert pipeline._probe_website_live("http://x") is None  # blocked

    def _conn(*a, **k):
        raise requests.ConnectionError("dns")

    monkeypatch.setattr(requests, "get", _conn)
    assert pipeline._probe_website_live("http://x") is False

    def _timeout(*a, **k):
        raise requests.Timeout("slow")

    monkeypatch.setattr(requests, "get", _timeout)
    assert pipeline._probe_website_live("http://x") is None


def _settings():
    return {
        "paths": {"dotenv": ".env"},
        "tts": {
            "provider": "fish_audio", "model": "s2.1-pro-free",
            "voice_id": "ea39972cd0e349878e9fe34096d87d2a",
            "voice_name": "Professional Business Advisor",
            "temperature": 0.55, "top_p": 0.75, "speed": 0.97,
            "volume": 0, "normalize_loudness": True,
            "chunk_length": 200, "mp3_bitrate": 192, "latency": "normal",
            "key_names": ["fish_audio_apikey", "FISH_API_KEY"],
            "say_rate": 170,
        },
    }
