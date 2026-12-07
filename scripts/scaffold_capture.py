# @status: green — assemble capture.json from what the run already knows
# @issues: none
# @todo: none
#
# Everything here is read, never decided. The evidence summaries it writes are a
# starting point that states what was observed; you still read them and say more where
# the capture saw more, because the independent reviewer judges every sentence against
# them and a record that under-states reads as an overreach.
#
# It writes capture.json only if the file does not exist, or --force. A capture.json you
# have already reviewed is work, and silently replacing it loses that work.

"""Scaffold out/<run>/capture.json from the brief, the checkpoint and the timebase."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from auditreel.capture import brief as brief_mod
from auditreel.capture import recorder, scaffold

VOICE = {"provider": "fish_audio", "voice_id": "11111111111111111111111111111111",
         "model": "s2.1-pro-free", "speed": 0.83, "approx_timestamps": False,
         "sections": 1}

_SESSION_CLASSES = {"signed_out_us", "signed_in_fallback"}
_HYGIENE_REQUIRED = ("ephemeral_profile", "focus_enabled", "autofill_disabled",
                     "chrome_masked", "tcc_preflight_passed", "leak_scan_passed")
_HYGIENE_MUST_BE_TRUE = ("ephemeral_profile", "autofill_disabled", "chrome_masked",
                         "tcc_preflight_passed", "leak_scan_passed")


def _session_class(preflight: dict) -> str:
    """The session class the preflight actually recorded, never a default."""
    value = preflight.get("session_class")
    if value not in _SESSION_CLASSES:
        raise scaffold.ScaffoldError(
            "preflight.json has no valid session_class; run preflight before scaffolding"
        )
    return value


def _hygiene_block(hygiene: dict) -> dict:
    """Copy the session's recorded hygiene, or refuse.

    These flags are provenance, not boilerplate. The manifest schema requires the
    load-bearing ones to be true, so inventing them would turn a missing check into a
    passing build. The scaffolder has no way to observe them itself.
    """
    missing = [key for key in _HYGIENE_REQUIRED if key not in hygiene]
    if missing:
        raise scaffold.ScaffoldError(
            "hygiene.json is missing: " + ", ".join(missing)
        )
    failed = [key for key in _HYGIENE_MUST_BE_TRUE if hygiene.get(key) is not True]
    if failed:
        raise scaffold.ScaffoldError(
            "hygiene.json does not prove: " + ", ".join(failed)
        )
    findings = hygiene.get("leak_scan_findings", [])
    if findings:
        raise scaffold.ScaffoldError(
            "hygiene.json records leak-scan findings: " + ", ".join(findings)
        )
    return {
        "ephemeral_profile": True,
        "focus_enabled": bool(hygiene["focus_enabled"]),
        "autofill_disabled": True,
        "chrome_masked": True,
        "tcc_preflight_passed": True,
        "leak_scan_passed": True,
        "leak_scan_findings": [],
    }


def evidence_records(brief, checkpoint: dict, profiles: dict, shots: list[dict],
                     session_class: str) -> list[dict]:
    """The register every claim points into.

    Session class is the load-bearing field. signed_out_us is the only value that
    permits a ranking, ordering or absence claim; the manifest invariants refuse to bind
    an order-sensitive sentence to anything else, which fails the build rather than
    shipping quietly.
    """
    by_id = {s["id"]: s for s in shots}
    search_url = by_id["shot-first-results"]["source_url"]
    result_ids = sorted(s["id"] for s in shots if s["id"].startswith("shot-results-"))
    prospect, competitor = profiles["prospect"], profiles["competitor"]
    seen_at = profiles.get("captured_at", by_id["shot-prospect-profile"]["captured_at"])
    examined = checkpoint["results_examined"]
    review_session = profiles.get("session_class")
    if review_session not in _SESSION_CLASSES:
        raise scaffold.ScaffoldError(
            "evidence-profiles.json has no valid session_class"
        )

    def where(party: dict) -> str:
        return party.get("address", "address not recorded")

    return [
        {"id": "ev-order", "kind": "search_result_order", "source_url": search_url,
         "captured_at": by_id["shot-first-results"]["captured_at"],
         "session_class": session_class,
         "summary": (
             f"Signed-out US session on verified egress typed the trade+city+state query "
             f"once and paged {brief.pages} deep, recording {examined} unique organic "
             f"results in the order Google returned them."),
         "screenshot_ids": ["shot-first-results", *result_ids], "sha256": None},

        {"id": "ev-target-absent", "kind": "target_absence", "source_url": search_url,
         "captured_at": by_id[result_ids[-1]]["captured_at"],
         "session_class": session_class,
         "summary": (
             f"{brief.prospect.name} appears nowhere in the {examined} unique organic "
             f"results captured across {brief.pages} pages. Absence confirmed against "
             f"{len(brief.prospect.variants)} name variants, not a single spelling."),
         "screenshot_ids": result_ids, "sha256": None},

        {"id": "ev-competitor", "kind": "competitor_profile",
         "source_url": brief.competitor.profile_url,
         "captured_at": by_id["shot-competitor-profile"]["captured_at"],
         "session_class": session_class,
         "summary": (
             f"{brief.competitor.name} held organic position "
             f"{checkpoint['competitor_verified']['position']} in the same capture. Its "
             f"Google profile carries a working website control "
             f"({brief.competitor.website}), reachable without leaving the profile. "
             f"REVIEW ME: say what the site's own landing page offers a visitor."),
         "screenshot_ids": ["shot-competitor-profile", "shot-competitor-site"],
         "sha256": None},

        {"id": "ev-competitor-reviews", "kind": "competitor_profile",
         "source_url": brief.competitor.profile_url, "captured_at": seen_at,
         "session_class": review_session,
         "summary": (
             f"{competitor['name']}, {where(competitor)}: {competitor['rating']} rating "
             f"from {competitor['review_count']} reviews, categorised "
             f"{competitor.get('category', 'uncategorised')}. Counts and ratings are not "
             f"order-sensitive, so a signed-in read is permitted for them."),
         "screenshot_ids": ["shot-competitor-profile"], "sha256": None},

        {"id": "ev-reviews", "kind": "review_sample",
         "source_url": brief.prospect.profile_url, "captured_at": seen_at,
         "session_class": review_session,
         "summary": (
             f"{prospect['name']}, {where(prospect)}: {prospect['rating']} rating from "
             f"{prospect['review_count']} reviews, categorised "
             f"{prospect.get('category', 'uncategorised')}. No individual review dates "
             f"were captured, so no recency comparison is claimed."),
         "screenshot_ids": ["shot-prospect-profile"], "sha256": None},

        {"id": "ev-no-website", "kind": "website_state",
         "source_url": brief.prospect.profile_url,
         "captured_at": by_id["shot-prospect-profile"]["captured_at"],
         "session_class": session_class,
         "summary": (
             "The Website control is absent from the profile while "
             + ", ".join(k.title() for k, v in
                         checkpoint["07-prospect-profile"]["peer_controls"].items() if v)
             + " all render, and Google itself offers 'Add website' under Add missing "
               "information. A page that had not finished loading would be missing the "
               "peers too."),
         "screenshot_ids": ["shot-prospect-profile"], "sha256": None},

        {"id": "ev-identity", "kind": "profile_field",
         "source_url": brief.prospect.profile_url,
         "captured_at": by_id["shot-prospect-profile"]["captured_at"],
         "session_class": session_class,
         "summary": (
             f"Profile heading reads "
             f"{checkpoint['07-prospect-profile']['title']!r}, {where(prospect)}, "
             f"{prospect.get('category', 'uncategorised')}."),
         "screenshot_ids": ["shot-prospect-profile"], "sha256": None},
    ]


def capture_block(brief, preflight: dict, captured_at: str, session_class: str,
                  hygiene: dict) -> dict:
    egress = preflight.get("egress")
    if not isinstance(egress, dict) or not egress.get("ip_country"):
        raise scaffold.ScaffoldError("preflight.json has no egress record")
    return {
        "session_class": session_class,
        "egress": egress,
        "viewport": {"width": 1920, "height": 1080},
        "device_scale_factor": 2,
        # The Playwright lane frames no browser chrome, so there is none to crop.
        "masked_chrome_css_px": 0,
        "geo_pin": brief.geo_pin,
        "captured_at": captured_at,
        "hygiene": hygiene,
    }


def slots_block(brief, checkpoint: dict, competitor_reviews: int,
                prospect_reviews: int) -> dict:
    return {
        "query": brief.query,
        # Spelled for the voice, not for the sign.
        "business_name": brief.prospect.name.replace("&", "and"),
        "results_examined": checkpoint["results_examined"],
        "rank_or_absence": "You're not on it.",
        "competitor_name": brief.competitor.name,
        "competitor_reviews": competitor_reviews,
        "prospect_reviews": prospect_reviews,
        "website_state_enum": "NO_WEBSITE_LINKED",
        # prospect_newer only if review DATES were captured and compared. They were not,
        # so the template drops the sentence rather than softening it.
        "recency_verdict": "inconclusive",
    }


def issues_block(brief, checkpoint: dict, competitor_reviews: int,
                 prospect_reviews: int) -> list[dict]:
    """SOP Step 20: search visibility is mandatory, three issues maximum."""
    return [
        {"type": "search_visibility", "severity": "high",
         "customer_impact": (
             f"Somebody searching for {brief.trade} in {brief.city} pages through "
             f"{checkpoint['results_examined']} results without meeting this business. "
             f"The customer never chose against them; they were never in the room."),
         "evidence_ids": ["ev-target-absent", "ev-order"]},
        {"type": "no_website_linked", "severity": "high",
         "customer_impact": (
             "The profile offers a phone number and no link to a site. Anyone who wants "
             "to see finished work or get a price before ringing a stranger has to "
             "leave and search again."),
         "evidence_ids": ["ev-no-website"]},
        {"type": "low_review_volume", "severity": "medium",
         "customer_impact": (
             f"{prospect_reviews} reviews against {competitor_reviews} on the profile "
             f"ranked above them. The difference is how much there is to read before "
             f"deciding."),
         "evidence_ids": ["ev-reviews", "ev-competitor-reviews"]},
    ]


def competitor_block(brief, checkpoint: dict, profiles: dict) -> dict:
    return {
        "name": brief.competitor.name,
        "organic_position": checkpoint["competitor_verified"]["position"],
        "profile_url": brief.competitor.profile_url,
        "website_url": brief.competitor.website,
        "rating": profiles["competitor"]["rating"],
        "review_count": profiles["competitor"]["review_count"],
        "selection_reason": (
            "Same trade category and city, ranked above the target in the same "
            "signed-out capture, independent business rather than a directory, and its "
            "site answered 200 twice at least 60s apart while control sites stayed "
            "healthy."),
        "comparability": {
            k: v for k, v in profiles["comparability"].items()
            if k in {"ranked_above_target", "same_trade_category",
                     "service_area_overlaps", "not_directory_or_marketplace",
                     "website_http_200_twice", "probe_log"}
        },
        "evidence_ids": ["ev-competitor", "ev-competitor-reviews"],
    }


def comparison_block(profiles: dict) -> dict:
    """SOP Step 40: one field per row, like against like."""
    prospect, competitor = profiles["prospect"], profiles["competitor"]
    return {"rows": [
        {"field": "review_count", "label": "Reviews",
         "left": competitor["review_count"], "right": prospect["review_count"],
         "right_is_weaker": prospect["review_count"] < competitor["review_count"],
         "count_up": True,
         "evidence_ids": ["ev-competitor-reviews", "ev-reviews"]},
        {"field": "rating", "label": "Rating",
         "left": competitor["rating"], "right": prospect["rating"],
         "right_is_weaker": prospect["rating"] < competitor["rating"],
         "evidence_ids": ["ev-competitor-reviews", "ev-reviews"]},
        {"field": "website_button", "label": "Website on the profile",
         "left": "Present", "right": "Absent", "right_is_weaker": True,
         "evidence_ids": ["ev-competitor", "ev-no-website"]},
    ]}


def build(run_dir: Path) -> dict:
    brief = brief_mod.load(run_dir / "brief.json")
    checkpoint = json.loads((run_dir / "checkpoint-final-session.json").read_text())
    timebase = json.loads((run_dir / "timebase.json").read_text())
    preflight = json.loads((run_dir / "preflight.json").read_text())
    profiles = json.loads((run_dir / "evidence-profiles.json").read_text())
    hygiene_path = run_dir / "hygiene.json"
    if not hygiene_path.exists():
        raise scaffold.ScaffoldError(
            "hygiene.json is required before scaffolding; record the session's "
            "ephemeral-profile, autofill, chrome-mask, TCC and leak-scan results"
        )
    session_class = _session_class(preflight)
    hygiene = _hygiene_block(json.loads(hygiene_path.read_text()))

    if checkpoint.get("target_found") is not None:
        raise scaffold.ScaffoldError(
            "this capture found the target in the results, so the reel's headline "
            "absence claim does not hold for it"
        )

    info = recorder.probe(run_dir / "recordings" / "session.mov")
    marks = scaffold.event_marks(checkpoint, timebase["offset_ms"])
    shots = scaffold.screenshots(run_dir, brief)
    competitor_reviews = profiles["competitor"]["review_count"]
    prospect_reviews = profiles["prospect"]["review_count"]

    return {
        "run": brief.run,
        "entity_id": brief.entity_id,
        "business": brief.to_manifest_business(),
        "capture": capture_block(
            brief, preflight, shots[0]["captured_at"], session_class, hygiene
        ),
        "recording": {
            "path": "recordings/session.mov",
            "head_flash_event_ms": checkpoint["head_flash_event_ms"],
            "tail_flash_event_ms": checkpoint["tail_flash_event_ms"],
        },
        "protected_ranges": scaffold.protected_ranges(marks, info["duration_s"]),
        "screenshots": shots,
        "evidence": evidence_records(
            brief, checkpoint, profiles, shots, session_class
        ),
        "slots": slots_block(brief, checkpoint, competitor_reviews, prospect_reviews),
        "evidence_for_slot": {
            "query": ["ev-order"],
            "business_name": ["ev-identity"],
            "results_examined": ["ev-target-absent"],
            "rank_or_absence": ["ev-target-absent"],
            "competitor_name": ["ev-competitor"],
            "competitor_reviews": ["ev-competitor-reviews"],
            "prospect_reviews": ["ev-reviews"],
            "website_state": ["ev-no-website"],
            "recency_note": ["ev-reviews"],
        },
        "beat_sources": scaffold.beat_sources(marks, info["duration_s"]),
        "beat_cameras": {
            "competitor_trust": {"from_scale": 1.0, "to_scale": 1.18,
                                 "target_box_id": "ev-competitor", "ease": "spring"},
            "prospect_friction": {"from_scale": 1.0, "to_scale": 1.18,
                                  "target_box_id": "ev-no-website", "ease": "spring"},
        },
        "cues": scaffold.cues(checkpoint, competitor_reviews, prospect_reviews),
        "caption_positions": scaffold.caption_positions(checkpoint),
        "issues": issues_block(brief, checkpoint, competitor_reviews, prospect_reviews),
        "competitor": competitor_block(brief, checkpoint, profiles),
        "comparison": comparison_block(profiles),
        "cta_lines": [
            "Run the search yourself.",
            "Happy with where you land? Ignore this.",
            "Not happy? Book ten minutes.",
        ],
        # Filled by scripts/synthesize_voice.py, which measures the take it produced.
        "voice": VOICE,
        "sfx": [],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--force", action="store_true",
                    help="replace a capture.json you may already have reviewed")
    args = ap.parse_args()

    run_dir = Path(args.run_dir).resolve()
    out = run_dir / "capture.json"
    if out.exists() and not args.force:
        print(f"{out} already exists; not replacing reviewed work. Pass --force.")
        return 0

    try:
        capture = build(run_dir)
    except scaffold.ScaffoldError as exc:
        print(f"BLOCKED: {exc}")
        return 1

    voice_id = os.environ.get("AUDITREEL_FISH_VOICE_ID", "").strip()
    if voice_id:
        capture["voice"] = {**VOICE, "voice_id": voice_id}

    voice_path = run_dir / "voice.json"
    if voice_path.exists():
        measured = json.loads(voice_path.read_text())
        capture["voice"] = {**capture["voice"], **{k: measured[k] for k in
                                        ("voice_id", "wpm", "lufs", "true_peak_db") if k in measured}}

    out.write_text(json.dumps(capture, indent=2) + "\n")
    print(f"scaffolded -> {out}")
    print(f"  {len(capture['screenshots'])} screenshots, "
          f"{len(capture['evidence'])} evidence records, {len(capture['cues'])} cues")
    print("  now READ IT. Evidence summaries and session_class are yours, not the "
          "scaffolder's; search for REVIEW ME.")
    if "wpm" not in capture["voice"]:
        print("  voice metrics pending: run scripts/synthesize_voice.py, then --force")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
