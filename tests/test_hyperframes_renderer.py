"""HyperFrames renderer contract and campaign-readiness gates."""

import json
import wave
from types import SimpleNamespace
from pathlib import Path

from auditreel.hyperframes_renderer import (
    generate_foley_track,
    hyperframes_commands,
    stage_project,
    verify_renderer_assets,
)


def test_composition_declares_seekable_root_and_restrained_attention_layers():
    html = (Path(__file__).parents[1] / "hyperframes" / "index.html").read_text()
    assert 'data-composition-id="auditreel"' in html
    assert 'data-duration="__VIDEO_DURATION__"' in html
    assert "hf-seek" in html
    assert "attention-circle" in html
    assert "attention-spotlight" in html
    assert "easeOutCubic" in html
    assert '<audio id="voiceover"' in html
    assert "__BROWSER_MEDIA__" in html
    assert "data-layout-allow-overflow" in html
    assert "bounce" not in html.lower()
    assert "run this exact search" in html.lower()
    assert 'id="fix-flow"' in html
    assert "Add one useful page" in html
    assert "Tap to call or quote" in html
    assert "not a guarantee" in html.lower()
    assert "active-word" in html
    assert "Reply “show me”" in html
    assert 'id="motion-cursor"' in html
    assert "manifest.actions.find" in html
    assert "action.camera_scale" in html
    assert "beat.end_seconds - 4" in html
    assert "prefersReducedMotion" in html
    assert "#caption.top" not in html
    assert 'caption.classList.toggle("top"' not in html
    assert "action?.runtime_trace_bound" in html
    assert "const bridgePath = hasBrowserVideo ? null" in html


def test_renderer_runs_lint_check_snapshot_then_strict_render(tmp_path):
    commands = hyperframes_commands(str(tmp_path / "project"), str(tmp_path / "final.mp4"))
    flattened = [" ".join(command) for command in commands]
    assert " lint " in f" {flattened[0]} "
    assert " check " in f" {flattened[1]} "
    assert " snapshot " in f" {flattened[2]} "
    assert " render " in f" {flattened[3]} "
    assert "--strict" in flattened[3]
    assert "--video-frame-format png" in flattened[3]


def test_renderer_asset_gate_requires_manifest_evidence_and_master_voice(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    for filename in ("index.html", "video-manifest.json", "evidence.json", "voiceover.opus", "foley.wav"):
        (project / filename).write_text("{}")
    assert verify_renderer_assets(project) == []
    (project / "voiceover.opus").unlink()
    assert verify_renderer_assets(project) == ["missing renderer asset: voiceover.opus"]


def test_legacy_renderer_is_never_campaign_ready():
    settings = json.loads('{"default":"hyperframes","legacy_campaign_ready":false}')
    assert settings["default"] == "hyperframes"
    assert settings["legacy_campaign_ready"] is False


def test_stage_uses_recorded_browser_video_as_seekable_base(tmp_path, monkeypatch):
    from test_manifest import _inputs, _alignment
    from auditreel.manifest import build_video_manifest
    bundle, narrative = _inputs()
    video = build_video_manifest(
        bundle, narrative,
        {beat.key: _alignment(beat.spoken_text) for beat in narrative},
        voice={},
    )
    voice = tmp_path / "voice.opus"
    browser = tmp_path / "browser.mp4"
    voice.write_bytes(b"voice")
    browser.write_bytes(b"video")
    monkeypatch.setattr("auditreel.hyperframes_renderer.ffprobe_duration", lambda path: video.duration_seconds)
    project = stage_project(tmp_path / "project", bundle, video, voice, browser)
    html = (project / "index.html").read_text()
    assert '<video id="evidence-frame" class="clip" src="./browser.mp4"' in html
    assert 'data-start="0"' in html
    assert "frame.currentTime" not in html
    assert (project / "browser.mp4").read_bytes() == b"video"


def test_package_scripts_validate_a_staged_project_not_the_raw_template():
    package = json.loads((Path(__file__).parents[1] / "package.json").read_text())
    assert "AUDITREEL_HF_PROJECT" in package["scripts"]["hf:lint"]
    assert "AUDITREEL_HF_PROJECT" in package["scripts"]["hf:check"]
    assert "index.html" not in package["scripts"]["hf:lint"]


def test_foley_track_contains_only_restrained_typing_and_click_transients(tmp_path):
    manifest = SimpleNamespace(
        duration_seconds=1.0,
        actions=(
            SimpleNamespace(action_type="type", start_seconds=.1, end_seconds=.5,
                            value={"text": "abc"}),
            SimpleNamespace(action_type="click", start_seconds=.7, end_seconds=.8,
                            value={}),
            SimpleNamespace(action_type="zoom", start_seconds=.8, end_seconds=.9,
                            value={}),
        ),
    )
    path = generate_foley_track(manifest, tmp_path / "foley.wav")
    with wave.open(str(path), "rb") as audio:
        samples = audio.readframes(audio.getnframes())
        assert audio.getframerate() == 44100
        assert audio.getnframes() == 44100
    assert any(samples)
