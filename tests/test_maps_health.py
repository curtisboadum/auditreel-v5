"""Direct Google Maps health gate stays signed-out, fresh, and fail-closed."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from auditreel import capture_browser
from auditreel.maps_health import require_passing_health


RUNTIME = {
    "schema": capture_browser.RUNTIME_SCHEMA,
    "provider": capture_browser.PROVIDER,
    "wrapper_version": capture_browser.WRAPPER_VERSION,
    "browser_channel": capture_browser.CHROME_CHANNEL,
    "browser_version": "150.0.7871.115",
    "binary_sha256": "a" * 64,
    "signed_out_required": True,
}


def test_maps_health_requires_fresh_signed_out_direct_entrypoint(tmp_path, monkeypatch):
    monkeypatch.setattr(
        capture_browser, "require_runtime",
        lambda *args: capture_browser.BrowserRuntime(
            provider=capture_browser.PROVIDER,
            wrapper_version=capture_browser.WRAPPER_VERSION,
            browser_channel=capture_browser.CHROME_CHANNEL,
            browser_version="150.0.7871.115", tier="branded",
            platform="darwin-arm64", binary_path="/tmp/chrome",
            binary_sha256="a" * 64, profile_kind="consumer_maps",
            signed_out_required=True, humanize=False,
        ),
    )
    path = tmp_path / "health.json"
    path.write_text(json.dumps({
        "schema": "auditreel.maps-direct-health/v2",
        "status": "passed",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "entrypoint": "google_maps_direct",
        "signed_out": True,
        "capture_browser": RUNTIME,
    }))
    assert require_passing_health(path)["status"] == "passed"

    value = json.loads(path.read_text())
    value["signed_out"] = False
    path.write_text(json.dumps(value))
    with pytest.raises(RuntimeError, match="signed-out"):
        require_passing_health(path)

    value["signed_out"] = True
    value["checked_at"] = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    path.write_text(json.dumps(value))
    with pytest.raises(RuntimeError, match="stale"):
        require_passing_health(path)


def test_maps_health_rejects_legacy_report_without_runtime_provenance(tmp_path):
    path = tmp_path / "health.json"
    path.write_text(json.dumps({
        "schema": "auditreel.maps-direct-health/v1",
        "status": "passed",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "entrypoint": "google_maps_direct",
        "signed_out": True,
    }))
    with pytest.raises(RuntimeError, match="not passing"):
        require_passing_health(path)


def test_maps_health_rejects_old_bundled_runtime(tmp_path):
    path = tmp_path / "health.json"
    path.write_text(json.dumps({
        "schema": "auditreel.maps-direct-health/v2",
        "status": "passed",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "entrypoint": "google_maps_direct",
        "signed_out": True,
        "capture_browser": {
            **RUNTIME,
            "browser_channel": capture_browser.BUNDLED_CHANNEL,
            "signed_out_required": False,
        },
    }))
    with pytest.raises(RuntimeError, match="Chrome runtime"):
        require_passing_health(path)
