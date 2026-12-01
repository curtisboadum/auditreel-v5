"""Operator tools for the fail-closed consumer Google capture lane."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from auditreel import capture_browser, capture_guard, config, pilot, preflight, recorder


def signed_out_google_context(context) -> bool:
    return capture_browser.signed_out_google_context(context)


def clear_capture_challenge(*, circuit_path: str | Path,
                            user_data_dir: str | Path,
                            evidence_dir: str | Path,
                            browser_options: dict | None = None,
                            timeout_seconds: int = 180,
                            session_factory=recorder.browser_session,
                            challenge_waiter=preflight.wait_for_google_challenge) -> dict:
    """Let a person clear the current challenge, then mint one canary token."""
    state = capture_guard.load_circuit(circuit_path)
    if state.get("status") != "manual_clear_required":
        raise RuntimeError("capture circuit does not currently require manual clearance")
    url = str((state.get("last_failure") or {}).get("url") or "")
    if not url.startswith("https://www.google.com/"):
        url = "https://www.google.com/search"
    root = Path(evidence_dir)
    root.mkdir(parents=True, exist_ok=True)
    with session_factory(
        headless=False, user_data_dir=str(user_data_dir),
        **(browser_options or {}),
    ) as session:
        page = session.context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            challenge_waiter(
                page, allow_manual=True, context="capture health check",
                timeout_seconds=timeout_seconds, evidence_dir=root,
            )
            if not signed_out_google_context(session.context):
                raise RuntimeError(
                    "AuditReel Agent profile contains Google account cookies; remove them before capture"
                )
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            screenshot = root / f"capture-clearance-{stamp}.png"
            page.screenshot(path=str(screenshot))
        finally:
            page.close()
    return capture_guard.authorize_canary(
        circuit_path, screenshot_path=screenshot, signed_out=True,
    )


def record_clearance_block(circuit_path: str | Path, exc: Exception) -> dict:
    reason = capture_guard.classify_capture_failure(exc)
    if not reason:
        raise exc
    return capture_guard.open_capture_circuit(circuit_path, exc)


def _runtime_paths(settings: dict) -> tuple[Path, Path, Path]:
    state_dir = Path(settings["paths"]["state_dir"])
    browser = capture_browser.config_from_settings(
        settings, capture_browser.CONSUMER_MAPS_LANE,
    )
    return (
        state_dir / "google-capture-circuit.json",
        state_dir / "capture-attempts.jsonl",
        browser.profile_dir,
    )


def status_main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-capture-status")
    parser.add_argument("--settings")
    args = parser.parse_args(argv)
    settings = config.load_settings(args.settings)
    circuit, attempts, _ = _runtime_paths(settings)
    print(json.dumps(capture_guard.capture_status(
        circuit, attempts, budget=pilot.capture_budget(settings),
    ), indent=2, sort_keys=True))
    return 0


def clear_main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-capture-clear")
    parser.add_argument("--settings")
    parser.add_argument("--headful", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=180)
    args = parser.parse_args(argv)
    if not args.headful:
        parser.error("manual challenge clearance requires --headful")
    settings = config.load_settings(args.settings)
    browser = capture_browser.config_from_settings(
        settings, capture_browser.CONSUMER_MAPS_LANE,
    )
    circuit, _, profile = _runtime_paths(settings)
    try:
        state = clear_capture_challenge(
            circuit_path=circuit,
            user_data_dir=profile,
            evidence_dir=Path(settings["paths"]["state_dir"]) / "capture-health",
            browser_options=browser.session_kwargs(),
            timeout_seconds=max(1, args.timeout_seconds),
        )
    except Exception as exc:
        if not capture_guard.classify_capture_failure(exc):
            raise
        state = record_clearance_block(circuit, exc)
        print(json.dumps({
            "status": "blocked",
            "reason": str(exc),
            "reason_code": capture_guard.classify_capture_failure(exc),
            "circuit": state,
        }, indent=2, sort_keys=True))
        return 2
    print(json.dumps(state, indent=2, sort_keys=True))
    return 0
