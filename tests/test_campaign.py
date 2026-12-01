"""Campaign pipeline readiness policy."""

from pathlib import Path

import pytest

from auditreel import tts
from auditreel.campaign import (
    animated_thumbnail,
    campaign_voice_cost,
    generate_campaign_voice_takes,
    readiness_findings,
    validate_entity_id,
    verify_reference_baseline,
)


def test_entity_id_rejects_path_traversal_before_artifact_creation():
    assert validate_entity_id("demo-entity") == "demo-entity"
    with pytest.raises(ValueError):
        validate_entity_id("../../outside")


def test_campaign_ready_requires_hyperframes_fish_audio_exact_timing_and_duration():
    assert readiness_findings(
        renderer="hyperframes", engine_name="fish_audio", duration=55,
        alignment_approx=False, claim_errors=[], manifest_errors=[], audio={
            "integrated_lufs": -16.1, "true_peak_dbtp": -1.2,
        }
    ) == []


def test_final_duration_must_land_inside_fifty_to_fifty_eight_seconds():
    findings = readiness_findings(
        renderer="hyperframes", engine_name="fish_audio", duration=60.1,
        alignment_approx=False, claim_errors=[], manifest_errors=[], audio={
            "integrated_lufs": -16, "true_peak_dbtp": -1.2,
        },
    )
    assert any("50-58s" in item["message"] for item in findings)


def test_legacy_or_approximate_voice_is_blocking():
    findings = readiness_findings(
        renderer="legacy", engine_name="macsay", duration=55,
        alignment_approx=True, claim_errors=[], manifest_errors=[], audio={
            "integrated_lufs": -16, "true_peak_dbtp": -1.1,
        }
    )
    assert sum(item["severity"] == "critical" for item in findings) >= 2


def test_replayed_evidence_is_preview_only():
    findings = readiness_findings(
        renderer="hyperframes", engine_name="fish_audio", duration=55,
        alignment_approx=False, claim_errors=[], manifest_errors=[], audio={
            "integrated_lufs": -16, "true_peak_dbtp": -1.1,
        }, evidence_source="replay",
    )
    assert any("fresh capture" in item["message"] for item in findings)


def test_bad_duration_claim_or_audio_blocks_release():
    findings = readiness_findings(
        renderer="hyperframes", engine_name="fish_audio", duration=120,
        alignment_approx=False, claim_errors=["unsupported claim"],
        manifest_errors=["cue overlap"], audio={
            "integrated_lufs": -20, "true_peak_dbtp": 0,
        }
    )
    messages = " ".join(item["message"] for item in findings)
    assert "duration" in messages
    assert "unsupported claim" in messages
    assert "cue overlap" in messages
    assert "loudness" in messages
    assert "peak" in messages


def test_post_generated_audio_retiming_is_always_blocking():
    findings = readiness_findings(
        renderer="hyperframes", engine_name="fish_audio", duration=55,
        alignment_approx=False, claim_errors=[], manifest_errors=[],
        audio={"integrated_lufs": -16, "true_peak_dbtp": -1.2},
        audio_retimed=True,
    )
    assert any("retiming" in item["message"] for item in findings)


def test_browser_must_remain_visible_for_at_least_seventy_percent():
    findings = readiness_findings(
        renderer="hyperframes", engine_name="fish_audio", duration=55,
        alignment_approx=False, claim_errors=[], manifest_errors=[], audio={
            "integrated_lufs": -16, "true_peak_dbtp": -1.2,
        }, browser_visible_percent=69.9,
    )
    assert any("browser visibility" in item["message"] for item in findings)


def test_reference_baseline_hash_is_immutable(tmp_path):
    baseline = tmp_path / "final.MP4"
    baseline.write_bytes(b"approved reference")
    import hashlib
    digest = hashlib.sha256(baseline.read_bytes()).hexdigest()
    assert verify_reference_baseline(baseline, digest) == digest
    baseline.write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="hash changed"):
        verify_reference_baseline(baseline, digest)


def test_animated_thumbnail_is_generated_without_attaching_mp4(tmp_path):
    captured = {}
    class Result:
        returncode = 0
        stderr = ""
    def runner(command, **kwargs):
        captured["command"] = command
        (tmp_path / "thumb.gif").write_bytes(b"GIF89a")
        return Result()
    result = animated_thumbnail("final.mp4", tmp_path / "thumb.gif", runner=runner)
    assert result.name == "thumb.gif"
    assert "fps=8" in " ".join(captured["command"])


def test_campaign_generates_three_full_context_takes_and_selects_best_native_timing(
        tmp_path, monkeypatch):
    class Engine:
        ext = "mp3"
        voice_id = "22222222222222222222222222222222"
        model = "s2.1-pro-free"
        voice_name = "Main man voice"

        def __init__(self, take_id="base"):
            self.take_id = take_id

        def for_take(self, spec):
            return Engine(spec.take_id)

    durations = {"A": 57.0, "B": 54.0, "C": 56.0}
    cadence = {
        57.0: (157.0, [280, 430], 95.0),
        54.0: (160.0, [300, 450], 110.0),
        56.0: (164.0, [270, 390], 125.0),
    }
    calls = []

    def synthesize(engine, beat_texts, out_path, parts_dir, *, max_chars):
        calls.append((engine.take_id, tuple(beat_texts), Path(out_path).name))
        text = "\n\n".join(beat_texts.values())
        duration = durations[engine.take_id]
        step = duration / len(text)
        alignment = {
            "characters": list(text),
            "character_start_times_seconds": [i * step for i in range(len(text))],
            "character_end_times_seconds": [(i + 1) * step for i in range(len(text))],
            "approx": False,
            "source": "fish_word_segments",
        }
        return tts.MasterAudio(out_path, duration, alignment, {}, [])

    def metrics(_text, alignment):
        duration = alignment["character_end_times_seconds"][-1]
        wpm, pauses, variability = cadence[duration]
        return {
            "timestamp_complete": True,
            "duration_seconds": duration,
            "words_per_minute": wpm,
            "sentence_pause_ms": pauses,
            "max_silence_ms": max(pauses),
            "pause_variability_ms": variability,
        }

    monkeypatch.setattr(tts, "cadence_metrics", metrics)
    beat_texts = {"audit": " ".join(f"word{i}" for i in range(140)) + "."}
    master, engine, report = generate_campaign_voice_takes(
        Engine(), beat_texts, tmp_path, max_chars=1800, synthesizer=synthesize,
    )

    assert [item[0] for item in calls] == ["A", "B", "C"]
    assert engine.take_id == "B"
    assert master.duration == 54
    assert report["selected_take_id"] == "B"
    assert all(item["timestamp_complete"] for item in report["takes"])


def test_paid_fish_budget_accounts_for_all_three_campaign_takes():
    assert campaign_voice_cost("hello", "s2.1-pro-free") == 0
    assert campaign_voice_cost("hello", "s2.1-pro") == pytest.approx(
        3 * len("hello".encode("utf-8")) / 1_000_000 * 15
    )
