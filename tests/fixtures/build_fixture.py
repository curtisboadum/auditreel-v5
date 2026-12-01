# @status: green — canonical v5 fixture builder
# @issues: none
# @todo: none
#
# One definition of "a valid manifest", used by the Python tests directly and dumped
# to manifest-v5-valid.json for the TypeScript tests. Two hand-written fixtures would
# drift the same way two hand-written schemas would.
#
# Regenerate with:  uv run python tests/fixtures/build_fixture.py

"""Build a schema-valid, invariant-clean AuditReel v5 manifest for tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
FIXTURE_JSON = HERE / "manifest-v5-valid.json"

SHA = "a" * 64
WHEN = "2026-08-01T22:15:00+00:00"
VIEWPORT = {"width": 1512, "height": 858}


def _business() -> dict[str, Any]:
    return {
        "name": "Fixture Roofing Company",
        "trade": "roofing contractors",
        "city": "Orlando",
        "state": "Florida",
        "query": "roofing contractors Orlando Florida",
        "phone": "+1 555-000-0000",
        "profile_url": "https://maps.google.com/?cid=1",
    }


def _capture() -> dict[str, Any]:
    return {
        "session_class": "signed_out_us",
        "egress": {
            "ip_country": "US",
            "region": "Florida",
            "org": "AS1234 Example",
            "verified_at": WHEN,
        },
        "viewport": dict(VIEWPORT),
        "device_scale_factor": 2,
        "geo_pin": {"lat": 28.5383, "lng": -81.3792, "label": "Orlando, FL"},
        "timebase": {
            "offset_ms": 412.0,
            "confidence": 0.99,
            "drift_frames": 0,
            "method": "luma_flash_v1",
        },
        "captured_at": WHEN,
        "hygiene": {
            "ephemeral_profile": True,
            "focus_enabled": True,
            "autofill_disabled": True,
            "chrome_masked": True,
            "tcc_preflight_passed": True,
            "leak_scan_passed": True,
            "leak_scan_findings": [],
        },
    }


def _shot(sid: str, path: str, kind: str, url: str) -> dict[str, Any]:
    return {
        "id": sid,
        "path": path,
        "kind": kind,
        "sha256": SHA,
        "captured_at": WHEN,
        "source_url": url,
        "scroll_offset_css_px": 0,
    }


def _media() -> dict[str, Any]:
    maps_url = "https://maps.google.com/?cid=1"
    return {
        "raw_recording": {
            "path": "recordings/session.mov",
            "sha256": SHA,
            "duration_s": 240.0,
            "fps": 30.0,
        },
        "cut_map": [
            {
                "raw_start": 118.0,
                "raw_end": 121.0,
                "edit_start": 118.0,
                "edit_end": 118.0,
                "reason": "page_load_wait",
            }
        ],
        "protected_ranges": [
            {"raw_start": 0.0, "raw_end": 96.0, "label": "search_to_absence"},
            {"raw_start": 200.0, "raw_end": 240.0, "label": "cta"},
        ],
        "screenshots": [
            _shot(
                "shot-pack",
                "screenshots/02-first-results.png",
                "full_page",
                "https://www.google.com/search?q=roofing+contractors",
            ),
            _shot(
                "shot-prospect-profile",
                "screenshots/10-prospect-profile.png",
                "full_page",
                maps_url,
            ),
            _shot(
                "shot-prospect-reviews-crop",
                "screenshots/11-prospect-reviews-crop.png",
                "cropped",
                maps_url,
            ),
        ],
    }


def _beat(
    name: str,
    visual: str,
    start: float,
    end: float,
    sids: list[str],
    source: dict[str, Any],
    camera: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "beat": name,
        "visual": visual,
        "start": start,
        "end": end,
        "sentence_ids": sids,
        "source": source,
        "camera": camera,
    }


def _rec(start: float, end: float) -> dict[str, Any]:
    return {
        "kind": "recording",
        "ref": "recordings/session.mov",
        "raw_start": start,
        "raw_end": end,
    }


def _plate(ref: str) -> dict[str, Any]:
    return {"kind": "plate", "ref": ref, "raw_start": None, "raw_end": None}


def _beats() -> list[dict[str, Any]]:
    return [
        _beat("cold_open", "Query typed and submitted", 0.0, 8.0, ["s01"], _rec(0.0, 8.0)),
        _beat("first_results", "First visible local results", 8.0, 22.0, ["s02"], _rec(8.0, 22.0)),
        _beat("rank_reveal", "Scroll the captured order; target absent", 22.0, 42.0, ["s03"], _rec(22.0, 42.0)),
        _beat(
            "competitor_trust",
            "Competitor profile: website button and booking link",
            42.0,
            62.0,
            ["s04"],
            _plate("shot-pack"),
            {"from_scale": 1.0, "to_scale": 1.2, "target_box_id": "ev-competitor-website", "ease": "spring"},
        ),
        _beat(
            "prospect_friction",
            "Prospect profile: no website row",
            62.0,
            80.0,
            ["s05"],
            _plate("shot-prospect-profile"),
            {"from_scale": 1.0, "to_scale": 1.15, "target_box_id": "ev-no-website", "ease": "spring"},
        ),
        _beat(
            "review_compare",
            "Side by side: review counts",
            80.0,
            92.0,
            ["s06"],
            _plate("shot-prospect-reviews-crop"),
        ),
        _beat(
            "cta",
            "Summary then CTA card",
            92.0,
            100.0,
            ["s07"],
            {"kind": "composed", "ref": "cta", "raw_start": None, "raw_end": None},
        ),
    ]


def _box(x: float, y: float, w: float, h: float) -> dict[str, Any]:
    return {
        "x": x,
        "y": y,
        "width": w,
        "height": h,
        "scroll_offset_css_px": 0.0,
        "capture_viewport": dict(VIEWPORT),
        "device_scale_factor": 2,
    }


def _cue(
    sid: str,
    phrase: str,
    start: float,
    end: float,
    device: str,
    evidence: str,
    label: str,
    box: dict[str, Any] | None,
    animate_in_ms: int = 250,
) -> dict[str, Any]:
    return {
        "sentence_id": sid,
        "start_word": phrase.split()[0],
        "end_word": phrase.split()[-1],
        "phrase": phrase,
        "cue_start": start,
        "cue_end": end,
        "attention_device": device,
        "evidence_id": evidence,
        "display_label": label,
        "focus_box": box,
        "anchor_method": "phrase_exact",
        "animate_in_ms": animate_in_ms,
        "highlight_duration_ms": int((end - start) * 1000),
    }


def _cues() -> list[dict[str, Any]]:
    return [
        _cue("s02", "these are the businesses shown first", 10.0, 13.0, "spotlight", "ev-pack-abovefold", "First results shown", None, 220),
        _cue("s04", "a website button", 46.0, 49.0, "marker_circle", "ev-competitor-website", "Website button present", _box(420.0, 300.0, 180.0, 56.0), 260),
        _cue("s05", "that button isn't there", 68.0, 71.5, "marker_circle", "ev-no-website", "No website row on the profile", _box(380.0, 420.0, 300.0, 64.0), 260),
        _cue("s06", "thirty-two against five hundred and fifty-four", 83.0, 88.0, "count_up", "ev-review-counts", "Review counts compared", None),
    ]


def _sentence(sid: str, text: str, evidence: list[str], claim: str, order: bool) -> dict[str, Any]:
    return {
        "id": sid,
        "text": text,
        "evidence_ids": evidence,
        "claim_type": claim,
        "order_sensitive": order,
    }


def _narration() -> dict[str, Any]:
    return {
        "template_version": "v5.0.0",
        "linted": True,
        "sentences": [
            _sentence("s01", "Look at what a customer sees before they ever call you.", ["ev-pack-abovefold"], "direct_observation", False),
            _sentence("s02", "These are the businesses Google showed me first.", ["ev-pack-abovefold"], "direct_observation", True),
            _sentence("s03", "I went through sixty results and yours is not in them.", ["ev-target-absent"], "direct_observation", True),
            _sentence("s04", "This profile has a website button and a booking link.", ["ev-competitor-website"], "direct_observation", False),
            _sentence("s05", "On your profile, that button is not there.", ["ev-no-website"], "direct_observation", False),
            _sentence("s06", "Your profile shows thirty-two reviews against five hundred and fifty-four.", ["ev-review-counts"], "comparison", False),
            _sentence("s07", "Run the search yourself, and if you are comfortable with it, ignore this.", ["ev-target-absent"], "cta", False),
        ],
    }


def _ev(eid: str, kind: str, url: str, summary: str, shots: list[str]) -> dict[str, Any]:
    return {
        "id": eid,
        "kind": kind,
        "source_url": url,
        "captured_at": WHEN,
        "session_class": "signed_out_us",
        "summary": summary,
        "screenshot_ids": shots,
        "sha256": SHA,
    }


def _evidence_register() -> list[dict[str, Any]]:
    maps1 = "https://maps.google.com/?cid=1"
    return [
        _ev("ev-pack-abovefold", "search_result_order", "https://www.google.com/search?q=roofing", "First visible local results in displayed order.", ["shot-pack"]),
        _ev("ev-target-absent", "target_absence", "https://www.google.com/localservices", "Target absent from 60 captured organic results.", ["shot-pack"]),
        _ev("ev-competitor-website", "competitor_profile", "https://maps.google.com/?cid=2", "Competitor profile shows a Website button and a booking link.", ["shot-pack"]),
        _ev("ev-no-website", "profile_field", maps1, "No authority row on the prospect profile; websiteLinkCount 0.", ["shot-prospect-profile"]),
        _ev("ev-review-counts", "review_sample", maps1, "Prospect 32 reviews; competitor 554.", ["shot-prospect-reviews-crop"]),
    ]


def _issues() -> list[dict[str, Any]]:
    return [
        {
            "type": "search_visibility",
            "severity": "high",
            "customer_impact": "A customer scrolling the local results does not reach this business.",
            "evidence_ids": ["ev-target-absent"],
        },
        {
            "type": "no_website_linked",
            "severity": "high",
            "customer_impact": "A customer who wants details cannot open a site from the profile.",
            "evidence_ids": ["ev-no-website"],
        },
        {
            "type": "low_review_volume",
            "severity": "medium",
            "customer_impact": "Less visible social proof than the business shown earlier.",
            "evidence_ids": ["ev-review-counts"],
        },
    ]


def _competitor() -> dict[str, Any]:
    return {
        "name": "Fixture Gold Roofing",
        "organic_position": 3,
        "profile_url": "https://maps.google.com/?cid=2",
        "website_url": "https://example.com",
        "rating": 4.8,
        "review_count": 554,
        "selection_reason": "Same trade and city, ranked above the target, working site.",
        "comparability": {
            "ranked_above_target": True,
            "same_trade_category": True,
            "service_area_overlaps": True,
            "not_directory_or_marketplace": True,
            "website_http_200_twice": True,
            "probe_log": ["200 @ 22:00:00Z", "200 @ 22:01:30Z"],
        },
        "evidence_ids": ["ev-competitor-website"],
    }


def _comparison() -> dict[str, Any]:
    """Like-for-like only: each row names one field and carries both sides of it."""
    return {
        "rows": [
            {
                "field": "review_count",
                "label": "Reviews",
                "left": 554,
                "right": 32,
                "right_is_weaker": True,
                "count_up": True,
                "evidence_ids": ["ev-review-counts"],
            },
            {
                "field": "rating",
                "label": "Rating",
                "left": "4.8",
                "right": "4.7",
                "right_is_weaker": False,
                "count_up": False,
                "evidence_ids": ["ev-review-counts"],
            },
            {
                "field": "website_button",
                "label": "Website button",
                "left": "Present",
                "right": "Not present",
                "right_is_weaker": True,
                "count_up": False,
                "evidence_ids": ["ev-no-website", "ev-competitor-website"],
            },
        ]
    }


def _captions() -> list[dict[str, Any]]:
    return [
        {
            "sentence_id": "s01",
            "text": "Look at what a customer sees before they ever call you.",
            "start": 0.2,
            "end": 4.0,
            "lines": 2,
            "position": "lower_third",
        },
        {
            "sentence_id": "s02",
            "text": "These are the businesses Google showed me first.",
            "start": 8.5,
            "end": 13.0,
            "lines": 1,
            "position": "lower_third",
        },
        {
            "sentence_id": "s05",
            "text": "On your profile, that button isn't there.",
            "start": 67.0,
            "end": 71.5,
            "lines": 1,
            "position": "upper_third",
        },
    ]


def _audio() -> dict[str, Any]:
    return {
        "voice_master": "voice-master.wav",
        "narration_stem": "narration-stem.wav",
        "word_timestamps": "word-timestamps.json",
        "section_alignments": "section-alignments.json",
        "bed": {"path": "audio/bed.wav", "gain_db": -30.0, "generated": True},
        "sfx": [
            {"at": 6.4, "kind": "click", "path": "audio/click.wav", "gain_db": -18.0},
            {"at": 42.2, "kind": "whoosh", "path": "audio/whoosh.wav", "gain_db": -20.0},
        ],
    }


def build() -> dict[str, Any]:
    """A minimal reel that still exercises every gate: three issues, a competitor, an
    order-sensitive claim on a signed-out US capture, and non-overlapping cues."""
    return {
        "schema": "auditreel.video-manifest/v5",
        "run": "fixture-run",
        "entity_id": "fixture000000000",
        "business": _business(),
        "capture": _capture(),
        "renderer": {"name": "remotion", "version": "4.0.448", "commit": None, "render_hash": None},
        "output": {"width": 1920, "height": 1080, "fps": 30, "duration_s": 100.0},
        "voice": {
            "provider": "fish_audio",
            "voice_id": "11111111111111111111111111111111",
            "model": "s2.1-pro-free",
            "speed": 0.83,
            "approx_timestamps": False,
            "wpm": 158.0,
            "lufs": -16.1,
            "true_peak_db": -1.5,
            "sections": 1,
        },
        "media": _media(),
        "beats": _beats(),
        "cues": _cues(),
        "captions": _captions(),
        "narration": _narration(),
        "evidence_register": _evidence_register(),
        "issues": _issues(),
        "competitor": _competitor(),
        "comparison": _comparison(),
        "cta": {
            "url": "https://cal.com/flowaudit/audit",
            "visible_from": 92.0,
            "visible_to": 100.0,
            "lines": [
                "Run the search yourself.",
                "Comfortable with what you see? Ignore this.",
                "Not comfortable? Book 10 minutes.",
            ],
        },
        "audio": _audio(),
        "motion_grammar": {
            "max_zoom": 1.35,
            "one_device_at_a_time": True,
            "allowed_transitions": ["crossfade", "cut"],
        },
    }


def _extra_issue(m: dict) -> None:
    m["issues"].append(
        {
            "type": "weak_next_step",
            "severity": "low",
            "customer_impact": "extra",
            "evidence_ids": ["ev-no-website"],
        }
    )


# Deliberately broken manifests. Both validators must reject every one, and the
# cross-language contract test asserts they agree on which.
MUTATORS: dict[str, Callable[[dict], None]] = {
    "wrong_schema_id": lambda m: m.__setitem__("schema", "auditreel.video-manifest/v4"),
    "sentence_without_evidence": lambda m: m["narration"]["sentences"][0].__setitem__("evidence_ids", []),
    "approx_timestamps": lambda m: m["voice"].__setitem__("approx_timestamps", True),
    "four_issues": _extra_issue,
    "competitor_site_not_verified": lambda m: m["competitor"]["comparability"].__setitem__("website_http_200_twice", False),
    "wrong_resolution": lambda m: m["output"].__setitem__("width", 1280),
    "unknown_attention_device": lambda m: m["cues"][0].__setitem__("attention_device", "laser_pointer"),
    "bad_cta_url": lambda m: m["cta"].__setitem__("url", "https://example.com/book"),
    "missing_hygiene": lambda m: m["capture"]["hygiene"].pop("leak_scan_passed"),
    "extra_property": lambda m: m.__setitem__("surprise", "unexpected"),
    "zoom_beyond_grammar": lambda m: m["motion_grammar"].__setitem__("max_zoom", 2.5),
    "unmasked_chrome": lambda m: m["capture"]["hygiene"].__setitem__("chrome_masked", False),
}

VARIANTS = tuple(MUTATORS)


def variant(name: str) -> dict[str, Any]:
    m = copy.deepcopy(build())
    MUTATORS[name](m)
    return m


def main() -> None:
    FIXTURE_JSON.write_text(json.dumps(build(), indent=2) + "\n")
    for name in VARIANTS:
        path = HERE / f"invalid-{name.replace('_', '-')}.json"
        path.write_text(json.dumps(variant(name), indent=2) + "\n")
    print(f"wrote {FIXTURE_JSON.name} and {len(VARIANTS)} invalid variants")


if __name__ == "__main__":
    main()
