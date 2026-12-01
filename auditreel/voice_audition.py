"""Audition reviewed Fish Audio voices with one identical sales passage."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from auditreel import config, costs, tts

AUDITION_PASSAGE = (
    "Look at what a customer sees before they ever call you. On the search I ran, "
    "I passed seven businesses before I found your profile. That does not say they "
    "do better work. It says they get the first chance to earn the customer's trust."
)


def run(settings: dict, out_dir: str, *, limit: int = 3) -> dict:
    tts_settings = settings["tts"]
    key = tts.resolve_fish_audio_key(
        names=tts_settings.get("key_names"),
        dotenv_path=settings["paths"].get("dotenv", ".env"),
    )
    if not key:
        raise RuntimeError("Fish Audio key unavailable")
    selected = [
        {"name": item["name"], "voice_id": item["id"]}
        for item in tts_settings.get("audition_candidates", ())[:limit]
    ]
    if not selected:
        raise RuntimeError("no reviewed Fish Audio audition voices are configured")

    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    ledger = costs.CostLedger.open(
        ledger_script=settings["paths"].get("cost_ledger"),
        state_dir=settings["paths"]["state_dir"],
    )
    estimate_each = 0.0 if tts_settings["model"] == "s2.1-pro-free" else (
        tts_settings.get("price_per_m_utf8_bytes", 15.0)
        * len(AUDITION_PASSAGE.encode("utf-8")) / 1_000_000
    )
    ledger.check(estimate_each * len(selected))
    samples = []
    for index, voice in enumerate(selected, 1):
        engine = tts.FishAudioTTS(
            key, voice["voice_id"], model=tts_settings["model"],
            voice_name=voice["name"],
            temperature=tts_settings.get("temperature", 0.55),
            top_p=tts_settings.get("top_p", 0.75),
            speed=tts_settings.get("speed", 0.97),
            volume=tts_settings.get("volume", 0),
            normalize_loudness=tts_settings.get("normalize_loudness", True),
            chunk_length=tts_settings.get("chunk_length", 200),
            mp3_bitrate=tts_settings.get("mp3_bitrate", 192),
            latency=tts_settings.get("latency", "normal"),
        )
        path = output / f"{index:02d}-{voice['name'].lower().replace(' ', '-')[:48]}.mp3"
        result = engine.synthesize(AUDITION_PASSAGE, str(path))
        ledger.record("auditreel-voice-audition", engine.model,
                      len(AUDITION_PASSAGE), 0, estimate_each)
        samples.append({
            **voice,
            "path": str(path),
            "duration_seconds": result.duration,
            "passage": AUDITION_PASSAGE,
        })
    report = {
        "schema": "auditreel.voice-audition/v1",
        "settings": {
            "provider": "fish_audio",
            "model": tts_settings["model"],
            "temperature": tts_settings.get("temperature", 0.55),
            "top_p": tts_settings.get("top_p", 0.75),
            "speed": tts_settings.get("speed", 0.97),
        },
        "selected_default": samples[0]["name"],
        "samples": samples,
    }
    (output / "audition.json").write_text(json.dumps(report, indent=2, sort_keys=True))
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-voice-audition")
    parser.add_argument("--settings")
    parser.add_argument("--out", default="out/voice-audition")
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args(argv)
    report = run(config.load_settings(args.settings), args.out, limit=args.limit)
    print(json.dumps({
        "selected_default": report["selected_default"],
        "samples": [{"name": item["name"], "path": item["path"],
                     "duration_seconds": item["duration_seconds"]}
                    for item in report["samples"]],
    }, indent=2))
    return 0
