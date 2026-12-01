# @status: green — synthesises a small but complete run directory for render smoke tests
# @issues: none
# @todo: none
#
# The contract fixture (build_fixture.py) proves the schema. This one proves the
# renderer: real files on disk, a real encode, real audio, exercised end to end without
# touching Google or Fish. Short on purpose — 15 seconds renders in seconds, and a smoke
# test nobody runs because it takes four minutes is not a smoke test.
#
# Regenerate with:  uv run python tests/fixtures/build_render_fixture.py

"""Build tests/fixtures/render-fixture/: assets plus a valid 15-second manifest."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
RUN = HERE / "render-fixture"

W, H, FPS = 1512, 858, 30
DURATION = 15.0
WHEN = "2026-08-01T22:15:00+00:00"


def _run(args: list[str]) -> None:
    subprocess.run(args, check=True, capture_output=True)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ------------------------------------------------------------------ assets


def _make_page_plate(path: Path, title: str, rows: int = 9) -> None:
    """A flat stand-in for a results page. Deliberately not a convincing fake Google
    page: this is test scaffolding, and a realistic forgery lying around is a hazard."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (W * 2, H * 2), (250, 250, 250))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W * 2, 150], fill=(232, 234, 237))
    d.text((60, 60), f"FIXTURE — {title}", fill=(20, 20, 20))
    for i in range(rows):
        top = 220 + i * 170
        d.rectangle([60, top, W * 2 - 60, top + 140], outline=(210, 213, 218), width=3)
        d.text((100, top + 40), f"Fixture business {i + 1}", fill=(30, 30, 30))
        d.text((100, top + 90), "4.8 (123) · Roofing contractor", fill=(110, 115, 120))
    img.save(path)


def _make_recording(path: Path, plate: Path) -> None:
    """Pan down a tall plate so the fixture has genuine frame-to-frame motion for
    OffthreadVideo to decode, rather than a still pretending to be a video."""
    crop = f"crop={W * 2}:{H * 2}:0:'min(max(0\\,(t-1)*90)\\,ih-{H * 2})'"
    _run(
        [
            "ffmpeg", "-y", "-loop", "1", "-i", str(plate),
            "-t", str(DURATION + 4),
            "-vf", f"scale={W * 2}:-1,{crop},scale={W}:{H},format=yuv420p",
            "-r", str(FPS), "-c:v", "libx264", "-crf", "20",
            str(path),
        ]
    )


def _make_audio(run: Path) -> None:
    audio = run / "audio"
    audio.mkdir(parents=True, exist_ok=True)
    # A quiet tone stands in for narration: silence would let an audio-present check
    # pass while proving nothing about the mix.
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=180:duration={DURATION}",
          "-af", "volume=-24dB", str(run / "voice-master.wav")])
    shutil.copy(run / "voice-master.wav", run / "narration-stem.wav")
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=90:duration={DURATION}",
          "-af", "volume=-40dB", str(audio / "bed.wav")])
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=1200:duration=0.06",
          "-af", "volume=-20dB", str(audio / "click.wav")])
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anoisesrc=duration=0.25:color=brown",
          "-af", "volume=-26dB,afade=t=out:st=0.05:d=0.2", str(audio / "whoosh.wav")])


# ------------------------------------------------------------------ manifest


def _box(x: float, y: float, w: float, h: float) -> dict[str, Any]:
    return {
        "x": x, "y": y, "width": w, "height": h,
        "scroll_offset_css_px": 0.0,
        "capture_viewport": {"width": W, "height": H},
        "device_scale_factor": 2,
    }


def _rec(a: float, b: float) -> dict[str, Any]:
    return {"kind": "recording", "ref": "recordings/session.mov", "raw_start": a, "raw_end": b}


def _beats() -> list[dict[str, Any]]:
    return [
        {
            "beat": "cold_open", "visual": "scrolling results", "start": 0.0, "end": 4.0,
            "sentence_ids": ["s01"], "source": _rec(0.0, 4.0), "camera": None,
        },
        {
            "beat": "prospect_friction", "visual": "profile plate, zoom to the missing row",
            "start": 4.0, "end": 8.0, "sentence_ids": ["s02"],
            "source": {"kind": "plate", "ref": "shot-profile", "raw_start": None, "raw_end": None},
            "camera": {"from_scale": 1.0, "to_scale": 1.15,
                       "target_box_id": "ev-no-website", "ease": "spring"},
        },
        {
            "beat": "cta", "visual": "CTA card", "start": 8.0, "end": 15.0,
            "sentence_ids": ["s03"],
            "source": {"kind": "composed", "ref": "cta", "raw_start": None, "raw_end": None},
            "camera": None,
        },
    ]


def _cues() -> list[dict[str, Any]]:
    return [
        {
            "sentence_id": "s01", "start_word": "these", "end_word": "first",
            "phrase": "these are shown first", "cue_start": 1.2, "cue_end": 3.2,
            "attention_device": "spotlight", "evidence_id": "ev-order",
            "display_label": "Shown first", "focus_box": None,
            "anchor_method": "phrase_exact", "animate_in_ms": 220,
            "highlight_duration_ms": 2000,
        },
        {
            "sentence_id": "s02", "start_word": "that", "end_word": "there",
            "phrase": "that button is not there", "cue_start": 5.0, "cue_end": 7.6,
            "attention_device": "marker_circle", "evidence_id": "ev-no-website",
            "display_label": "No website row", "focus_box": _box(420.0, 300.0, 320.0, 70.0),
            "anchor_method": "phrase_exact", "animate_in_ms": 260,
            "highlight_duration_ms": 2600,
        },
    ]


def _capture() -> dict[str, Any]:
    return {
        "session_class": "signed_out_us",
        "egress": {"ip_country": "US", "region": "Florida", "org": "fixture", "verified_at": WHEN},
        "viewport": {"width": W, "height": H},
        "device_scale_factor": 2,
        "geo_pin": None,
        "timebase": {"offset_ms": 0.0, "confidence": 1.0, "drift_frames": 0,
                     "method": "luma_flash_v1"},
        "captured_at": WHEN,
        "hygiene": {
            "ephemeral_profile": True, "focus_enabled": True, "autofill_disabled": True,
            "chrome_masked": True, "tcc_preflight_passed": True,
            "leak_scan_passed": True, "leak_scan_findings": [],
        },
    }


def _shot(run: Path, sid: str, path: Path, url: str) -> dict[str, Any]:
    return {
        "id": sid, "path": str(path.relative_to(run)), "kind": "full_page",
        "sha256": _sha(path), "captured_at": WHEN, "source_url": url,
        "scroll_offset_css_px": 0,
    }


def _media(run: Path) -> dict[str, Any]:
    rec = run / "recordings" / "session.mov"
    return {
        "raw_recording": {
            "path": "recordings/session.mov", "sha256": _sha(rec),
            "duration_s": DURATION + 4, "fps": float(FPS),
        },
        "cut_map": [],
        "protected_ranges": [{"raw_start": 0.0, "raw_end": 4.0, "label": "cold_open"}],
        "screenshots": [
            _shot(run, "shot-results", run / "screenshots" / "01-results.png",
                  "https://example.invalid/results"),
            _shot(run, "shot-profile", run / "screenshots" / "02-profile.png",
                  "https://example.invalid/profile"),
        ],
    }


def _narration() -> dict[str, Any]:
    s = lambda i, t, e, c, o: {
        "id": i, "text": t, "evidence_ids": e, "claim_type": c, "order_sensitive": o
    }
    return {
        "template_version": "fixture", "linted": True,
        "sentences": [
            s("s01", "This is what a customer sees first.", ["ev-order"], "direct_observation", True),
            s("s02", "On your profile, that button is not there.", ["ev-no-website"], "direct_observation", False),
            s("s03", "Run the search yourself.", ["ev-order"], "cta", False),
        ],
    }


def _evidence() -> list[dict[str, Any]]:
    def ev(i: str, k: str, summary: str) -> dict[str, Any]:
        return {
            "id": i, "kind": k, "source_url": "https://example.invalid/fixture",
            "captured_at": WHEN, "session_class": "signed_out_us", "summary": summary,
            "screenshot_ids": ["shot-results"], "sha256": None,
        }

    return [
        ev("ev-order", "search_result_order", "Fixture result order."),
        ev("ev-no-website", "profile_field", "Fixture profile has no website row."),
        ev("ev-reviews", "review_sample", "Fixture review counts."),
    ]


def _competitor() -> dict[str, Any]:
    return {
        "name": "Fixture Gold Roofing", "organic_position": 3,
        "profile_url": None, "website_url": None, "rating": 4.8, "review_count": 554,
        "selection_reason": "fixture",
        "comparability": {
            "ranked_above_target": True, "same_trade_category": True,
            "service_area_overlaps": True, "not_directory_or_marketplace": True,
            "website_http_200_twice": True, "probe_log": [],
        },
        "evidence_ids": ["ev-order"],
    }


def _audio_block() -> dict[str, Any]:
    return {
        "voice_master": "voice-master.wav", "narration_stem": "narration-stem.wav",
        "word_timestamps": "word-timestamps.json", "section_alignments": None,
        "bed": {"path": "audio/bed.wav", "gain_db": -30.0, "generated": True},
        "sfx": [
            {"at": 1.0, "kind": "click", "path": "audio/click.wav", "gain_db": -18.0},
            {"at": 4.0, "kind": "whoosh", "path": "audio/whoosh.wav", "gain_db": -20.0},
        ],
    }


def _captions() -> list[dict[str, Any]]:
    c = lambda i, t, a, b: {
        "sentence_id": i, "text": t, "start": a, "end": b, "lines": 1,
        "position": "lower_third",
    }
    return [
        c("s01", "This is what a customer sees first.", 0.4, 3.6),
        c("s02", "On your profile, that button is not there.", 4.4, 7.8),
        c("s03", "Run the search yourself.", 8.4, 11.4),
    ]


def _manifest(run: Path) -> dict[str, Any]:
    return {
        "schema": "auditreel.video-manifest/v5",
        "run": "render-fixture",
        "entity_id": "renderfixture0001",
        "business": {
            "name": "Fixture Roofing Company", "trade": "roofing contractors",
            "city": "Orlando", "state": "Florida",
            "query": "roofing contractors Orlando Florida",
            "phone": None, "profile_url": None,
        },
        "capture": _capture(),
        "renderer": {"name": "remotion", "version": "4.0.448", "commit": None, "render_hash": None},
        "output": {"width": 1920, "height": 1080, "fps": FPS, "duration_s": DURATION},
        "voice": {
            "provider": "fish_audio", "voice_id": "fixture", "model": "fixture",
            "speed": 1.0, "approx_timestamps": False, "wpm": 158.0,
            "lufs": -16.0, "true_peak_db": -1.5, "sections": 1,
        },
        "media": _media(run),
        "beats": _beats(),
        "cues": _cues(),
        "captions": _captions(),
        "narration": _narration(),
        "evidence_register": _evidence(),
        "issues": [
            {"type": "search_visibility", "severity": "high",
             "customer_impact": "Not reached by a scrolling customer.", "evidence_ids": ["ev-order"]},
            {"type": "no_website_linked", "severity": "high",
             "customer_impact": "No site to open from the profile.", "evidence_ids": ["ev-no-website"]},
        ],
        "competitor": _competitor(),
        "comparison": {
            "rows": [
                {"field": "review_count", "label": "Reviews", "left": 554, "right": 32,
                 "right_is_weaker": True, "count_up": True, "evidence_ids": ["ev-reviews"]},
            ]
        },
        "cta": {
            "url": "https://cal.com/flowaudit/audit",
            "visible_from": 8.0, "visible_to": 15.0,
            "lines": ["Run the search yourself.", "Comfortable? Ignore this.",
                      "Not comfortable? Book 10 minutes."],
        },
        "audio": _audio_block(),
        "motion_grammar": {"max_zoom": 1.35, "one_device_at_a_time": True,
                           "allowed_transitions": ["crossfade", "cut"]},
    }


def main() -> None:
    (RUN / "screenshots").mkdir(parents=True, exist_ok=True)
    (RUN / "recordings").mkdir(parents=True, exist_ok=True)

    pack = RUN / "screenshots" / "01-results.png"
    profile = RUN / "screenshots" / "02-profile.png"
    _make_page_plate(pack, "results")
    _make_page_plate(profile, "profile", rows=5)
    _make_recording(RUN / "recordings" / "session.mov", pack)
    _make_audio(RUN)
    (RUN / "word-timestamps.json").write_text(json.dumps({"approx": False, "words": []}) + "\n")

    (RUN / "video-manifest.json").write_text(json.dumps(_manifest(RUN), indent=2) + "\n")
    print(f"render fixture ready at {RUN}")


if __name__ == "__main__":
    main()
