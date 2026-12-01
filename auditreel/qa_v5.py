# @status: green — release gates and the campaign-ready verdict (SOP Phase 12)
# @issues: none
# @todo: none
#
# One place that decides whether a reel may be sent. Every check is a number or a
# boolean drawn from something measured, never from an impression of the render.
#
# The rule that shapes the whole module: a check that cannot run counts as FAIL, never
# as PASS. A missing whisper model, an unreadable master, an absent evidence file — all
# of those are reasons to stop, and treating them as "skipped" is how a broken gate
# stays broken for months.

"""Run the release gates and produce qa-report.json."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from auditreel.manifest_schema import validate
from auditreel.narration.linter import blockers, lint_sentences

DURATION_MIN_S, DURATION_MAX_S = 95.0, 110.0
CUE_SYNC_TOLERANCE_S = 0.25
CTA_MIN_VISIBLE_S = 6.0


@dataclass
class Check:
    check: str
    status: str          # PASS | FAIL
    detail: str = ""
    blocking: bool = True


@dataclass
class QAReport:
    run: str
    checks: list[Check] = field(default_factory=list)

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if c.status == "FAIL"]

    @property
    def blocking_failures(self) -> list[Check]:
        return [c for c in self.failed if c.blocking]

    @property
    def campaign_ready(self) -> bool:
        return not self.blocking_failures

    def to_dict(self, human_approved: bool = False) -> dict[str, Any]:
        ready = self.campaign_ready and human_approved
        return {
            "run": self.run,
            "checks_total": len(self.checks),
            "checks_passed": sum(1 for c in self.checks if c.status == "PASS"),
            "checks_failed": len(self.failed),
            "CAMPAIGN_READY": ready,
            "STATUS": (
                "CAMPAIGN_READY" if ready
                else "AWAITING_HUMAN_APPROVAL" if self.campaign_ready
                else "BLOCKED"
            ),
            "blocking_reason": "; ".join(
                f"{c.check}: {c.detail}" for c in self.blocking_failures
            ) or None,
            "human_approved": human_approved,
            "checks": [
                {"check": c.check, "status": c.status, "detail": c.detail,
                 "blocking": c.blocking}
                for c in self.checks
            ],
        }


def _check(name: str, ok: bool, detail: str = "", blocking: bool = True) -> Check:
    return Check(name, "PASS" if ok else "FAIL", detail, blocking)


# ------------------------------------------------------------------- claims


def claim_checks(manifest: dict) -> list[Check]:
    sentences = manifest["narration"]["sentences"]
    sourced = [s for s in sentences if s.get("evidence_ids")]
    pct = 100.0 * len(sourced) / max(1, len(sentences))

    language = blockers(lint_sentences(sentences))

    result = validate(manifest)

    return [
        _check("claim_provenance_100pct", pct == 100.0, f"{pct:.0f}% of {len(sentences)}"),
        _check("no_banned_language", not language,
               "; ".join(f"{f.rule}@{f.sentence_id}" for f in language)),
        _check("manifest_schema_and_invariants", result.ok,
               "; ".join(result.errors[:4])),
        _check("issue_count_within_cap", len(manifest["issues"]) <= 3,
               f"{len(manifest['issues'])} issues"),
        _check(
            "search_visibility_issue_present",
            any(i["type"] == "search_visibility" for i in manifest["issues"]),
            "SOP Step 20 makes it mandatory",
        ),
    ]


def competitor_checks(manifest: dict) -> list[Check]:
    c = manifest["competitor"]["comparability"]
    required = (
        "ranked_above_target", "same_trade_category", "service_area_overlaps",
        "not_directory_or_marketplace", "website_http_200_twice",
    )
    missing = [k for k in required if not c.get(k)]
    return [
        _check("competitor_comparable", not missing, f"failing: {', '.join(missing)}"),
    ]


# ------------------------------------------------------------------ capture


def capture_checks(manifest: dict) -> list[Check]:
    cap = manifest["capture"]
    egress = cap["egress"]
    hygiene = cap["hygiene"]
    tb = cap["timebase"]

    order_sensitive = [
        s for s in manifest["narration"]["sentences"] if s.get("order_sensitive")
    ]

    return [
        _check(
            "signed_out_us_session",
            cap["session_class"] == "signed_out_us" or not order_sensitive,
            f"{cap['session_class']}, {len(order_sensitive)} order-sensitive claim(s)",
        ),
        _check(
            "us_egress_verified",
            egress["ip_country"] == "US" or not order_sensitive,
            f"{egress['ip_country']} / {egress['region']}",
        ),
        _check("leak_scan_passed", bool(hygiene.get("leak_scan_passed")),
               "; ".join(hygiene.get("leak_scan_findings", []))),
        _check("browser_chrome_masked", bool(hygiene.get("chrome_masked"))),
        _check("tcc_preflight_passed", bool(hygiene.get("tcc_preflight_passed"))),
        _check("timebase_resolved", abs(tb.get("drift_frames", 99)) <= 1
               and tb.get("confidence", 0) >= 0.9,
               f"drift {tb.get('drift_frames')} frames, confidence {tb.get('confidence')}"),
        _check(
            "browser_recording_present",
            bool(manifest["media"].get("raw_recording")),
            "stills-only motion reads as a slideshow, not an audit",
        ),
        _check(
            "cropped_screenshots_present",
            any(s["kind"] == "cropped" for s in manifest["media"]["screenshots"]),
            blocking=False,
        ),
    ]


# ------------------------------------------------------------------- render


def render_checks(manifest: dict, probe: dict | None, black_frames: list[float] | None) -> list[Check]:
    out = [
        _check("remotion_renderer_used", manifest["renderer"]["name"] == "remotion",
               manifest["renderer"]["name"]),
    ]
    if probe is None:
        out.append(_check("render_probed", False, "no render to probe"))
        return out

    out += [
        _check("resolution_1920x1080",
               probe.get("width") == 1920 and probe.get("height") == 1080,
               f"{probe.get('width')}x{probe.get('height')}"),
        _check("frame_rate_30", abs(probe.get("fps", 0) - 30) < 0.05, str(probe.get("fps"))),
        _check("codecs_h264_aac",
               probe.get("video_codec") == "h264" and probe.get("audio_codec") == "aac",
               f"{probe.get('video_codec')}+{probe.get('audio_codec')}"),
        _check("duration_within_sop_window",
               DURATION_MIN_S <= probe.get("duration_s", 0) <= DURATION_MAX_S,
               f"{probe.get('duration_s', 0):.2f}s, window {DURATION_MIN_S}-{DURATION_MAX_S}s"),
    ]
    if black_frames is None:
        out.append(_check("no_black_frames", False, "not measured"))
    else:
        out.append(_check("no_black_frames", not black_frames,
                          f"black at {black_frames}" if black_frames else ""))
    return out


def audio_checks(manifest: dict, loudness=None, clipping: bool | None = None, asr=None) -> list[Check]:
    out = []
    if loudness is None:
        out.append(_check("loudness_within_tolerance", False, "not measured"))
    else:
        out.append(_check("loudness_within_tolerance", loudness.passed,
                          "; ".join(loudness.reasons())))
    out.append(
        _check("no_clipping", clipping is False,
               "not measured" if clipping is None else ("clipping present" if clipping else ""))
    )
    out.append(
        _check("voice_timestamps_are_real", manifest["voice"]["approx_timestamps"] is False,
               "estimated timings cannot meet the sync gate")
    )
    if asr is None:
        out.append(_check("asr_matches_script", False, "not measured; a gate that cannot run is a FAIL"))
    else:
        out.append(_check("asr_matches_script", asr.passed, "; ".join(asr.reasons())))
    return out


# --------------------------------------------------------------------- sync


def sync_checks(manifest: dict) -> list[Check]:
    """Cues sit inside their beats, devices never overlap, CTA stays readable."""
    beat_of = {}
    for beat in manifest["beats"]:
        for sid in beat["sentence_ids"]:
            beat_of[sid] = beat

    late = []
    for cue in manifest["cues"]:
        beat = beat_of.get(cue["sentence_id"])
        if beat and cue["cue_start"] < beat["start"] - CUE_SYNC_TOLERANCE_S:
            late.append(cue["sentence_id"])

    ordered = sorted(manifest["cues"], key=lambda c: c["cue_start"])
    overlaps = [
        f"{a['attention_device']}/{b['attention_device']}"
        for a, b in zip(ordered, ordered[1:])
        if b["cue_start"] < a["cue_end"]
    ]

    cta_visible = manifest["cta"]["visible_to"] - manifest["cta"]["visible_from"]

    return [
        _check("cue_sync_within_tolerance", not late, f"offenders: {late}"),
        _check("one_attention_device_at_a_time", not overlaps, f"overlaps: {overlaps}"),
        _check("cta_visible_long_enough", cta_visible >= CTA_MIN_VISIBLE_S,
               f"{cta_visible:.1f}s, minimum {CTA_MIN_VISIBLE_S}s"),
        _check("cta_url_correct",
               manifest["cta"]["url"] == "https://cal.com/flowaudit/audit",
               manifest["cta"]["url"]),
    ]


# ------------------------------------------------------------------- runner


def run_all(
    manifest: dict,
    *,
    probe: dict | None = None,
    black_frames: list[float] | None = None,
    loudness=None,
    clipping: bool | None = None,
    asr=None,
    extra: list[Check] | None = None,
) -> QAReport:
    report = QAReport(run=manifest["run"])
    for group in (
        claim_checks(manifest),
        competitor_checks(manifest),
        capture_checks(manifest),
        render_checks(manifest, probe, black_frames),
        audio_checks(manifest, loudness, clipping, asr),
        sync_checks(manifest),
    ):
        report.checks.extend(group)
    report.checks.extend(extra or [])
    return report


def write(report: QAReport, path: Path, human_approved: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(human_approved), indent=2) + "\n")
    return path
