"""Lifecycle commands for the isolated signed-out AuditReel Agent Chrome profile."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from auditreel import capture_browser, capture_guard, config, preflight, recorder, stealth


PROFILE_NAME = "AuditReel Agent"
BOOTSTRAP_URL = "https://www.google.com/search"


def _receipt_path(settings: dict) -> Path:
    return Path(settings["paths"]["state_dir"]) / "auditreel-chrome-profile-receipt.json"


def _health_path(settings: dict) -> Path:
    return Path(settings["paths"]["state_dir"]) / "maps-direct-health.json"


def _load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def bootstrap_profile(settings: dict, *, headful: bool,
                      allow_google_navigation: bool = True,
                      session_factory=recorder.browser_session,
                      now: datetime | None = None) -> dict:
    """Create or validate the profile without clearing a Google challenge."""
    if not headful:
        raise ValueError("AuditReel Agent profile bootstrap requires --headful")
    browser = capture_browser.config_from_settings(
        settings, capture_browser.CONSUMER_MAPS_LANE,
    )
    profile = browser.profile_dir
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(profile, 0o700)
    state = Path(settings["paths"]["state_dir"])
    evidence_dir = state / "capture-profile"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    screenshot = evidence_dir / f"profile-bootstrap-{stamp.strftime('%Y%m%dT%H%M%S%fZ')}.png"
    with session_factory(
        headless=False, user_data_dir=profile, **browser.session_kwargs(),
    ) as session:
        page = session.context.new_page()
        try:
            page.goto(
                BOOTSTRAP_URL if allow_google_navigation else "about:blank",
                wait_until="domcontentloaded", timeout=45000,
            )
            page.wait_for_timeout(500)
            if allow_google_navigation and stealth.is_consent(url=page.url, html=page.content()):
                recorder._dismiss_consent(page)
                page.wait_for_timeout(500)
                if stealth.is_consent(url=page.url, html=page.content()):
                    raise preflight._record_capture_block(
                        page, evidence_dir, context="AuditReel Agent bootstrap",
                        reason_code="google_consent",
                        message="Google consent could not be dismissed during profile bootstrap",
                    )
            if allow_google_navigation:
                preflight.wait_for_google_challenge(
                    page, allow_manual=False, context="AuditReel Agent bootstrap",
                    evidence_dir=evidence_dir,
                )
            if not capture_browser.signed_out_google_context(session.context):
                raise RuntimeError(
                    "AuditReel Agent profile contains Google account cookies; sign out before capture"
                )
            page.screenshot(path=str(screenshot))
            runtime = session.runtime.to_dict()
        finally:
            page.close()
    previous = _load_json(_receipt_path(settings)) or {}
    receipt = {
        "schema": capture_browser.PROFILE_SCHEMA,
        "profile_name": PROFILE_NAME,
        "lane": capture_browser.CONSUMER_MAPS_LANE,
        "profile_dir": str(profile.resolve()),
        "created_at": previous.get("created_at") or stamp.isoformat(),
        "last_verified_at": stamp.isoformat(),
        "signed_out": True,
        "google_navigation_performed": allow_google_navigation,
        "locale": "en-US",
        "viewport": {"width": 1920, "height": 1080},
        "device_scale_factor": 2,
        "runtime": runtime,
        "verification_screenshot": str(screenshot.resolve()),
        "verification_screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
    }
    destination = _receipt_path(settings)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(receipt, indent=2, sort_keys=True))
    return receipt


def profile_status(settings: dict, *, session_factory=recorder.browser_session,
                   now: datetime | None = None) -> dict:
    browser = capture_browser.config_from_settings(
        settings, capture_browser.CONSUMER_MAPS_LANE,
    )
    profile = browser.profile_dir
    receipt = _load_json(_receipt_path(settings))
    health = _load_json(_health_path(settings))
    available = capture_browser.profile_is_available(profile)
    runtime = None
    signed_out = None
    error = None
    if available and profile.is_dir():
        try:
            with session_factory(
                headless=True, user_data_dir=profile, **browser.session_kwargs(),
            ) as session:
                signed_out = capture_browser.signed_out_google_context(session.context)
                runtime = session.runtime.to_dict()
        except Exception as exc:
            error = str(exc)
    observed = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    receipt_age = None
    if receipt and receipt.get("last_verified_at"):
        verified = datetime.fromisoformat(
            str(receipt["last_verified_at"]).replace("Z", "+00:00")
        ).astimezone(timezone.utc)
        receipt_age = max(0.0, (observed - verified).total_seconds())
    return {
        "schema": capture_browser.PROFILE_SCHEMA,
        "profile_name": PROFILE_NAME,
        "profile_dir": str(profile.resolve()),
        "initialized": bool(receipt and profile.is_dir()),
        "profile_available": available,
        "signed_out": signed_out,
        "receipt_age_seconds": receipt_age,
        "runtime": runtime,
        "last_health": ({
            "status": health.get("status"),
            "checked_at": health.get("checked_at"),
            "entrypoint": health.get("entrypoint"),
            "runtime_current": capture_browser.runtime_metadata_is_current(
                health.get("capture_browser"), channel=capture_browser.CHROME_CHANNEL,
                signed_out_required=True, compare_installed=True,
            ),
        } if health else None),
        "error": error,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-capture-profile")
    parser.add_argument("--settings")
    commands = parser.add_subparsers(dest="command", required=True)
    bootstrap = commands.add_parser("bootstrap")
    bootstrap.add_argument("--headful", action="store_true")
    commands.add_parser("status")
    args = parser.parse_args(argv)
    settings = config.load_settings(args.settings)
    if args.command == "status":
        result = profile_status(settings)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["initialized"] and result["signed_out"] is True else 2
    if not args.headful:
        parser.error("profile bootstrap requires --headful")
    try:
        circuit = capture_guard.load_circuit(
            Path(settings["paths"]["state_dir"]) / "google-capture-circuit.json"
        )
        result = bootstrap_profile(
            settings, headful=True,
            allow_google_navigation=circuit.get("status") == "closed",
        )
    except Exception as exc:
        reason = capture_guard.classify_capture_failure(exc)
        if reason:
            state = Path(settings["paths"]["state_dir"])
            capture_guard.open_capture_circuit(state / "google-capture-circuit.json", exc)
        print(json.dumps({
            "schema": capture_browser.PROFILE_SCHEMA,
            "status": "blocked",
            "reason": str(exc),
            "reason_code": reason or "profile_bootstrap_failed",
        }, indent=2, sort_keys=True))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
