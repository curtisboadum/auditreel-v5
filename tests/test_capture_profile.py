"""AuditReel Agent profile bootstrap and status expose no session secrets."""

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from auditreel import capture_browser
from auditreel.capture_profile import bootstrap_profile, profile_status


def _settings(tmp_path):
    return {
        "paths": {"state_dir": str(tmp_path / "state")},
        "capture_browser": {
            "consumer_maps": {
                "provider": "patchright", "channel": "chrome",
                "profile_dir": str(tmp_path / "state" / "auditreel-chrome-profile"),
                "signed_out_required": True, "humanize": False, "required": True,
            },
            "places_ui": {
                "provider": "patchright", "channel": "bundled",
                "profile_dir": str(tmp_path / "state" / "patchright-profile"),
                "signed_out_required": False, "humanize": False, "required": True,
            },
        },
    }


def _runtime():
    return capture_browser.BrowserRuntime(
        provider="patchright", wrapper_version=capture_browser.WRAPPER_VERSION,
        browser_channel="chrome", browser_version="150.0.7871.115",
        tier="branded", platform="darwin-arm64", binary_path="/tmp/chrome",
        binary_sha256="a" * 64, profile_kind="consumer_maps",
        signed_out_required=True, humanize=False,
    )


class Page:
    url = "https://www.google.com/search"

    def goto(self, url, **_kwargs):
        self.url = url

    def wait_for_timeout(self, _milliseconds):
        pass

    def content(self):
        return "<html><body>Google Search</body></html>"

    def screenshot(self, path):
        Path(path).write_bytes(b"profile-proof")

    def close(self):
        pass


class Context:
    def __init__(self, cookies=()):
        self.cookies_value = list(cookies)
        self.page = Page()

    def cookies(self, _url):
        return self.cookies_value

    def new_page(self):
        return self.page


def _session_factory(context, calls):
    @contextmanager
    def factory(**kwargs):
        calls.append(kwargs)
        yield SimpleNamespace(context=context, runtime=_runtime())
    return factory


def test_bootstrap_writes_signed_out_receipt_without_cookie_values(tmp_path):
    calls = []
    settings = _settings(tmp_path)
    receipt = bootstrap_profile(
        settings, headful=True,
        session_factory=_session_factory(Context([{"name": "NID", "value": "secret"}]), calls),
    )
    assert receipt["schema"] == "auditreel.chrome-profile/v1"
    assert receipt["profile_name"] == "AuditReel Agent"
    assert receipt["signed_out"] is True
    assert receipt["google_navigation_performed"] is True
    assert receipt["runtime"]["browser_channel"] == "chrome"
    assert "secret" not in str(receipt)
    assert calls[0]["browser_channel"] == "chrome"
    assert (tmp_path / "state" / "auditreel-chrome-profile-receipt.json").is_file()


def test_bootstrap_rejects_google_account_cookie_and_requires_headful(tmp_path):
    settings = _settings(tmp_path)
    with pytest.raises(ValueError, match="headful"):
        bootstrap_profile(settings, headful=False)
    with pytest.raises(RuntimeError, match="Google account cookies"):
        bootstrap_profile(
            settings, headful=True,
            session_factory=_session_factory(Context([{"name": "SID"}]), []),
        )


def test_bootstrap_can_initialize_offline_without_bypassing_open_circuit(tmp_path):
    calls = []
    context = Context()
    receipt = bootstrap_profile(
        _settings(tmp_path), headful=True, allow_google_navigation=False,
        session_factory=_session_factory(context, calls),
    )
    assert receipt["google_navigation_performed"] is False
    assert context.page.url == "about:blank"


def test_status_reports_receipt_health_and_signed_out_state_without_values(tmp_path):
    calls = []
    settings = _settings(tmp_path)
    bootstrap_profile(
        settings, headful=True,
        session_factory=_session_factory(Context(), calls),
    )
    health = tmp_path / "state" / "maps-direct-health.json"
    health.write_text(
        '{"status":"passed","checked_at":"2026-07-14T00:00:00+00:00",'
        '"entrypoint":"google_maps_direct"}'
    )
    result = profile_status(
        settings, session_factory=_session_factory(
            Context([{"name": "NID", "value": "never-report-me"}]), calls,
        ),
    )
    assert result["initialized"] is True
    assert result["profile_available"] is True
    assert result["signed_out"] is True
    assert result["last_health"]["status"] == "passed"
    assert result["last_health"]["runtime_current"] is False
    assert "never-report-me" not in str(result)
