"""Stage and render the evidence manifest through pinned HyperFrames."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import wave
from array import array
from pathlib import Path

from auditreel.evidence import EvidenceBundle
from auditreel.manifest import VideoManifest
from auditreel.compose import ffprobe_duration

REPO_ROOT = Path(__file__).resolve().parents[1]
HYPERFRAMES_BIN = REPO_ROOT / "node_modules" / ".bin" / "hyperframes"
TEMPLATE = REPO_ROOT / "hyperframes" / "index.html"


def generate_foley_track(manifest: VideoManifest, output_path: str | Path) -> Path:
    """Create restrained, deterministic typing/click transients; no decorative swooshes."""
    rate = 44_100
    frame_count = max(1, round(float(manifest.duration_seconds) * rate))
    samples = array("h", [0]) * frame_count

    def add_tap(at: float, *, frequency: float, amplitude: float, seconds: float) -> None:
        start = max(0, round(at * rate))
        count = max(1, round(seconds * rate))
        for offset in range(min(count, frame_count - start)):
            envelope = math.exp(-7 * offset / count)
            value = int(32767 * amplitude * envelope
                        * math.sin(2 * math.pi * frequency * offset / rate))
            index = start + offset
            samples[index] = max(-32768, min(32767, samples[index] + value))

    for action in manifest.actions:
        if action.action_type == "type":
            characters = [item for item in str(action.value.get("text") or "") if not item.isspace()]
            span = max(.1, action.end_seconds - action.start_seconds)
            for index, _ in enumerate(characters):
                at = action.start_seconds + span * (index + 1) / (len(characters) + 1)
                add_tap(at, frequency=1450 + (index % 4) * 90, amplitude=.055, seconds=.012)
        elif action.action_type == "click":
            add_tap(getattr(action, "anchor_seconds", action.start_seconds),
                    frequency=980, amplitude=.075, seconds=.022)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(samples.tobytes())
    return output


def verify_renderer_assets(project_dir: str | Path) -> list[str]:
    root = Path(project_dir)
    required = ("index.html", "video-manifest.json", "evidence.json", "voiceover.opus", "foley.wav")
    return [f"missing renderer asset: {name}" for name in required if not (root / name).is_file()]


def stage_project(project_dir: str | Path, evidence: EvidenceBundle,
                  manifest: VideoManifest, voiceover_path: str | Path,
                  browser_video_path: str | Path | None = None) -> Path:
    root = Path(project_dir)
    assets = root / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    shutil.copy2(voiceover_path, root / "voiceover.opus")
    generate_foley_track(manifest, root / "foley.wav")
    html = TEMPLATE.read_text()
    if browser_video_path:
        shutil.copy2(browser_video_path, root / "browser.mp4")
        media = (
            '<video id="evidence-frame" class="clip" src="./browser.mp4" muted preload="auto" '
            f'data-start="0" data-duration="{manifest.duration_seconds:.6f}" '
            'data-track-index="0"></video>'
        )
    else:
        media = '<img id="evidence-frame" alt="Captured public audit evidence" />'
    html = html.replace("__BROWSER_MEDIA__", media)
    html = html.replace("__VIDEO_DURATION__", f"{manifest.duration_seconds:.6f}")
    html = html.replace("__VOICE_DURATION__", f"{ffprobe_duration(str(voiceover_path)):.6f}")
    (root / "index.html").write_text(html)
    evidence_data = evidence.to_dict()
    for screenshot in evidence_data["screenshots"]:
        source = Path(screenshot["path"])
        if source.is_file():
            destination = assets / f"{screenshot['evidence_id'].replace('.', '-')}{source.suffix or '.png'}"
            shutil.copy2(source, destination)
            screenshot["render_path"] = destination.relative_to(root).as_posix()
    (root / "evidence.json").write_text(json.dumps(evidence_data, indent=2, sort_keys=True))
    (root / "video-manifest.json").write_text(
        json.dumps(manifest.to_dict(), indent=2, sort_keys=True)
    )
    errors = verify_renderer_assets(root)
    if errors:
        raise RuntimeError("; ".join(errors))
    return root


def hyperframes_commands(project_dir: str, final_path: str) -> list[list[str]]:
    executable = str(HYPERFRAMES_BIN)
    snapshots = str(Path(project_dir) / "snapshots")
    return [
        [executable, "lint", project_dir],
        [executable, "check", project_dir, "--at-transitions", "--caption-zone",
         "x0=0;y0=.82;x1=1;y1=1;severity=error;seek=.25,.75", "--frame-check",
         "severity=error;seek=.25,.75;tol=4"],
        [executable, "snapshot", project_dir, "--frames", "9", "--output", snapshots,
         "--describe", "false"],
        [executable, "render", project_dir, "--output", final_path, "--fps", "30",
         "--quality", "high", "--workers", "2", "--strict",
         "--video-frame-format", "png", "--skill", "general-video"],
    ]


def render(project_dir: str | Path, final_path: str | Path, *,
           runner=subprocess.run) -> list[dict]:
    errors = verify_renderer_assets(project_dir)
    if errors:
        raise RuntimeError("; ".join(errors))
    logs = []
    for command in hyperframes_commands(str(project_dir), str(final_path)):
        process = runner(command, cwd=REPO_ROOT, capture_output=True, text=True, timeout=1800)
        logs.append({
            "command": command[1],
            "returncode": process.returncode,
            "stdout": process.stdout[-8000:],
            "stderr": process.stderr[-8000:],
        })
        if process.returncode != 0:
            tail = "\n".join((process.stderr or process.stdout).splitlines()[-30:])
            raise RuntimeError(f"HyperFrames {command[1]} failed:\n{tail}")
    return logs
