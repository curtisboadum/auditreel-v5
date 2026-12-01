"""One bounded signed-out health check for the direct Google Maps lane."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from auditreel import (
    capture_browser, capture_guard, config, maps_first, preflight, recorder, stealth,
)


SCHEMA = "auditreel.maps-direct-health/v2"


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def require_passing_health(path: str | Path, *, max_age_hours: float = 24) -> dict:
    source = Path(path)
    if not source.is_file():
        raise RuntimeError("direct Maps health report is missing")
    value = json.loads(source.read_text())
    if value.get("schema") != SCHEMA or value.get("status") != "passed":
        raise RuntimeError("direct Maps health report is not passing")
    if value.get("signed_out") is not True or value.get("entrypoint") != "google_maps_direct":
        raise RuntimeError("direct Maps health did not verify the signed-out entrypoint")
    if not capture_browser.runtime_metadata_is_current(
        value.get("capture_browser"), channel=capture_browser.CHROME_CHANNEL,
        signed_out_required=True, compare_installed=True,
    ):
        raise RuntimeError("direct Maps health was not produced by the current AuditReel Chrome runtime")
    observed = datetime.now(timezone.utc) - _parse_time(str(value.get("checked_at") or ""))
    if observed.total_seconds() > max_age_hours * 3600:
        raise RuntimeError("direct Maps health report is stale")
    return value


def run_health(*, output_path: str | Path, user_data_dir: str | Path,
               evidence_dir: str | Path, browser_options: dict | None = None,
               headless: bool = True, session_factory=recorder.browser_session) -> dict:
    root = Path(evidence_dir)
    root.mkdir(parents=True, exist_ok=True)
    with session_factory(
        headless=headless, user_data_dir=str(user_data_dir),
        **(browser_options or {}),
    ) as session:
        if not preflight.signed_out_google_context(session.context):
            raise RuntimeError(
                "AuditReel Agent profile contains Google account cookies; direct Maps health requires signed out"
            )
        page = session.context.new_page()
        try:
            page.goto("https://www.google.com/maps", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(800)
            if stealth.is_consent(url=page.url, html=page.content()):
                recorder._dismiss_consent(page)
                page.wait_for_timeout(500)
                if stealth.is_consent(url=page.url, html=page.content()):
                    raise preflight._record_capture_block(
                        page, root, context="direct Maps health",
                        reason_code="google_consent",
                        message="Google Maps consent could not be dismissed",
                    )
            preflight.wait_for_google_challenge(
                page, allow_manual=False, context="direct Maps health",
                evidence_dir=root,
            )
            search = page.locator(maps_first.SEARCH_SELECTOR).first
            if not search.count() or not search.is_visible():
                raise RuntimeError("Google Maps search input is not visible")
            if "google.com/maps" not in page.url:
                raise RuntimeError("health check did not remain on Google Maps")
            stamp = datetime.now(timezone.utc)
            screenshot = root / f"maps-direct-health-{stamp.strftime('%Y%m%dT%H%M%S%fZ')}.png"
            page.screenshot(path=str(screenshot))
        finally:
            page.close()
        runtime = session.runtime
    report = {
        "schema": SCHEMA,
        "status": "passed",
        "checked_at": stamp.isoformat(),
        "entrypoint": "google_maps_direct",
        "signed_out": True,
        "url": "https://www.google.com/maps",
        "search_submitted": False,
        "screenshot_path": str(screenshot.resolve()),
        "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
        "capture_browser": runtime.to_dict(),
    }
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, sort_keys=True))
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-maps-health")
    parser.add_argument("--settings")
    parser.add_argument("--headful", action="store_true")
    args = parser.parse_args(argv)
    settings = config.load_settings(args.settings)
    browser = capture_browser.config_from_settings(
        settings, capture_browser.CONSUMER_MAPS_LANE,
    )
    state = Path(settings["paths"]["state_dir"])
    circuit_path = state / "google-maps-direct-capture-circuit.json"
    health_path = state / "maps-direct-health.json"
    try:
        capture_guard.assert_capture_allowed(circuit_path)
        with capture_guard.capture_slot(state / "google-maps-direct-health.lock"):
            report = run_health(
                output_path=health_path,
                user_data_dir=browser.profile_dir,
                evidence_dir=state / "maps-direct-health",
                browser_options=browser.session_kwargs(),
                headless=not args.headful,
            )
            capture_guard.close_capture_circuit(circuit_path)
    except Exception as exc:
        reason = capture_guard.classify_capture_failure(exc)
        if reason:
            capture_guard.open_capture_circuit(circuit_path, exc)
        print(json.dumps({
            "schema": SCHEMA,
            "status": "blocked",
            "reason": str(exc),
            "reason_code": reason,
        }, indent=2, sort_keys=True))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
