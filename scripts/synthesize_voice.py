# @status: green — one full-context Fish take, measured before it is trusted
# @issues: none
# @todo: none
#
# One request for the whole narration, never one per beat. Section joins are audible
# and, worse, they make the word timeline a concatenation of independently-clocked
# takes — which is precisely the thing the cue binder assumes it does not have.
#
# The narration text is not written here. It is rendered from the locked templates
# against the slots in slots.json, so the audio and the manifest are guaranteed to be
# reading from the same source. Anything that reaches Fish has already passed the
# language linter.
#
# This is the run's first real spend, so it refuses to overwrite an existing take
# unless asked: re-synthesising by accident costs money and invalidates every cue
# timing already bound to the previous one.

"""Synthesise the reel's narration in a single Fish Audio request."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditreel import tts
from auditreel.narration.compose import (
    load_templates,
    recency_sentence,
    render_and_gate,
    website_state_sentence,
    word_count,
)

REPO = Path(__file__).resolve().parents[1]

MODEL = "s2.1-pro-free"
SPEED = 0.83


def narration(run_dir: Path) -> tuple[list, str]:
    """Render the locked templates against this run's captured slots."""
    spec = json.loads((run_dir / "slots.json").read_text())
    tpl = load_templates()

    slots = dict(spec["slots"])
    slots["website_state"] = website_state_sentence(tpl, slots.pop("website_state_enum"))
    slots["recency_note"] = recency_sentence(tpl, slots.pop("recency_verdict", "inconclusive"))

    beats = render_and_gate(tpl, slots, spec["evidence_for_slot"])
    words = word_count(beats)
    low, high = tpl["target_words"]
    if not low <= words <= high:
        raise SystemExit(
            f"narration is {words} words; the template's own budget is {low}-{high}. "
            "Synthesising outside it produces a reel that cannot hit 95-110s."
        )
    return beats, " ".join(b.text for b in beats)


def to_wav(src: Path, dst: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src),
         "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(dst)],
        check=True,
    )


def measure(wav: Path) -> dict:
    """Loudness of the take itself, before any bed is mixed under it."""
    from auditreel.finish import mix

    loud = mix.measure_loudness(wav)
    return {"lufs": round(loud.integrated_lufs, 2),
            "true_peak_db": round(loud.true_peak_db, 2)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--force", action="store_true",
                    help="re-synthesise over an existing take (costs money, rebinds cues)")
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    master = run_dir / "voice-master.wav"
    if master.exists() and not args.force:
        print(f"{master} already exists; not spending again. Pass --force to replace it.")
        return 0

    voice_id = os.environ.get("AUDITREEL_FISH_VOICE_ID", "").strip()
    if not voice_id:
        raise SystemExit("set AUDITREEL_FISH_VOICE_ID to a voice you are authorised to use; nothing was sent")

    beats, text = narration(run_dir)
    print(f"narration: {len(beats)} sentences, {len(text.split())} words")

    key = tts.resolve_fish_audio_key(dotenv_path=REPO / ".env")
    if not key:
        raise SystemExit("no Fish Audio key; nothing was sent")

    engine = tts.FishAudioTTS(api_key=key, voice_id=voice_id, model=MODEL, speed=SPEED)
    raw = run_dir / "voice-master.opus"
    print(f"requesting one full-context take from {engine}")
    scene = engine.synthesize(text, str(raw))

    alignment = scene.alignment
    if alignment.get("approx"):
        raise SystemExit("Fish returned approximate timings; refusing to bind cues to them")

    to_wav(raw, master)
    # The ASR gate measures the stem, not the mix. Identical content today; a separate
    # file so a later music pass cannot silently change what the gate is reading.
    to_wav(raw, run_dir / "narration-stem.wav")
    (run_dir / "word-timestamps.json").write_text(json.dumps(alignment, indent=2) + "\n")

    metrics = measure(master)
    metrics.update({
        "provider": "fish_audio", "voice_id": voice_id, "model": MODEL,
        "speed": SPEED, "approx_timestamps": False, "sections": 1,
        "duration_s": round(scene.duration, 3),
        "wpm": round(len(text.split()) * 60 / scene.duration, 1) if scene.duration else 0.0,
    })
    (run_dir / "voice.json").write_text(json.dumps(metrics, indent=2) + "\n")

    print(f"  {scene.duration:.2f}s, {metrics['wpm']} wpm, "
          f"{metrics['lufs']} LUFS, peak {metrics['true_peak_db']} dBTP")
    print(f"  {len(alignment.get('characters', []))} character segments, approx=False")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
