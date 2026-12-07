"""Lane-specific Chrome and bundled-browser runtime policy."""

from __future__ import annotations

import hashlib
import inspect
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from auditreel.capture import browser as capture_browser
from auditreel.capture import recorder as capture_recorder
from auditreel.capture import session as capture_session
from auditreel.capture import window_recorder as recorder


def _runtime(binary_path="/tmp/patchright-chromium", *, channel="bundled",
             profile_kind="places_ui", signed_out_required=False):
    return capture_browser.BrowserRuntime(
        provider=capture_browser.PROVIDER,
        wrapper_version=capture_browser.WRAPPER_VERSION,
        browser_channel=channel,
        browser_version="149.0.7827.55",
        tier="bundled" if channel == "bundled" else "branded",
        platform="darwin-arm64",
        binary_path=binary_path,
        binary_sha256="a" * 64,
        profile_kind=profile_kind,
        signed_out_required=signed_out_required,
        humanize=False,
    )


def _settings(tmp_path, *, consumer=None, places_ui_settings=None):
    consumer_value = {
        "provider": "patchright",
        "channel": "chrome",
        "profile_dir": str(tmp_path / "auditreel-chrome-profile"),
        "signed_out_required": True,
        "humanize": False,
        "required": True,
    }
    places_value = {
        "provider": "patchright",
        "channel": "bundled",
        "profile_dir": str(tmp_path / "patchright-profile"),
        "signed_out_required": False,
        "humanize": False,
        "required": True,
    }
    consumer_value.update(consumer or {})
    places_value.update(places_ui_settings or {})
    return {"capture_browser": {
        "consumer_maps": consumer_value,
        "places_ui": places_value,
    }}


def test_capture_config_is_lane_specific_and_rejects_fallbacks(tmp_path):
    consumer = capture_browser.config_from_settings(
        _settings(tmp_path), capture_browser.CONSUMER_MAPS_LANE,
    )
    places = capture_browser.config_from_settings(
        _settings(tmp_path), capture_browser.PLACES_UI_LANE,
    )
    assert consumer.channel == "chrome"
    assert consumer.signed_out_required is True
    assert places.channel == "bundled"
    assert places.signed_out_required is False

    with pytest.raises(RuntimeError, match="provider=patchright"):
        capture_browser.config_from_settings(
            _settings(tmp_path, consumer={"provider": "cloakbrowser"})
        )
    with pytest.raises(RuntimeError, match="humanize"):
        capture_browser.config_from_settings(
            _settings(tmp_path, consumer={"humanize": True})
        )
    with pytest.raises(RuntimeError, match="channel=chrome"):
        capture_browser.config_from_settings(
            _settings(tmp_path, consumer={"channel": "bundled"})
        )
    with pytest.raises(RuntimeError, match="channel=bundled"):
        capture_browser.config_from_settings(
            _settings(tmp_path, places_ui_settings={"channel": "chrome"}),
            capture_browser.PLACES_UI_LANE,
        )
    with pytest.raises(RuntimeError, match="personal Chrome"):
        capture_browser.config_from_settings(_settings(
            tmp_path,
            consumer={
                "profile_dir": "~/Library/Application Support/Google/Chrome/Default",
            },
        ))


def test_runtime_provenance_hashes_bundled_patchright_binary(tmp_path, monkeypatch):
    import patchright.sync_api

    binary = tmp_path / "Chromium"
    binary.write_bytes(b"patchright-browser")

    class Playwright:
        chromium = SimpleNamespace(executable_path=str(binary))

        def stop(self):
            pass

    monkeypatch.setattr(
        patchright.sync_api, "sync_playwright",
        lambda: SimpleNamespace(start=lambda: Playwright()),
    )
    monkeypatch.setattr(
        capture_browser.subprocess, "run",
        lambda *args, **kwargs: SimpleNamespace(stdout="Chromium 149.0.7827.55\n"),
    )
    capture_browser.require_runtime.cache_clear()
    runtime = capture_browser.require_runtime()
    capture_browser.require_runtime.cache_clear()
    assert runtime.binary_sha256 == hashlib.sha256(binary.read_bytes()).hexdigest()
    assert runtime.browser_channel == "bundled"
    assert capture_browser.runtime_metadata_is_current(
        runtime.to_dict(), channel="bundled", signed_out_required=False,
    )


def test_runtime_provenance_resolves_installed_chrome(tmp_path, monkeypatch):
    binary = tmp_path / "Google Chrome"
    binary.write_bytes(b"chrome-stable")
    monkeypatch.setattr(capture_browser, "_chrome_binary", lambda: binary)
    monkeypatch.setattr(
        capture_browser.subprocess, "run",
        lambda *args, **kwargs: SimpleNamespace(stdout="Google Chrome 150.0.7871.115\n"),
    )
    capture_browser.require_runtime.cache_clear()
    runtime = capture_browser.require_runtime(
        browser_channel="chrome", signed_out_required=True,
        profile_kind="consumer_maps",
    )
    capture_browser.require_runtime.cache_clear()
    assert runtime.browser_channel == "chrome"
    assert runtime.tier == "branded"
    assert runtime.signed_out_required is True
    assert runtime.binary_sha256 == hashlib.sha256(binary.read_bytes()).hexdigest()


def test_runtime_metadata_v2_rejects_wrong_channel_and_incomplete_provenance():
    runtime = _runtime().to_dict()
    assert capture_browser.runtime_metadata_is_current(
        runtime, channel="bundled", signed_out_required=False,
    )
    assert not capture_browser.runtime_metadata_is_current(
        {**runtime, "provider": "cloakbrowser"},
        channel="bundled", signed_out_required=False,
    )
    assert not capture_browser.runtime_metadata_is_current(
        {**runtime, "binary_sha256": ""},
        channel="bundled", signed_out_required=False,
    )
    assert not capture_browser.runtime_metadata_is_current(
        runtime, channel="chrome", signed_out_required=True,
    )


def test_ephemeral_and_chrome_persistent_sessions_use_patchright_hook(tmp_path, monkeypatch):
    import patchright.sync_api

    calls = []

    class Context:
        def __init__(self, browser):
            self.browser = browser
            self.close_count = 0

        def close(self):
            self.close_count += 1

    class Browser:
        def __init__(self):
            self.close_count = 0

        def new_context(self, **kwargs):
            calls.append(("ephemeral-context", kwargs))
            return ephemeral

        def close(self):
            self.close_count += 1

    ephemeral_browser = Browser()
    persistent_browser = Browser()
    ephemeral = Context(ephemeral_browser)
    persistent = Context(persistent_browser)

    class Chromium:
        def launch(self, **kwargs):
            calls.append(("ephemeral", kwargs))
            return ephemeral_browser

        def launch_persistent_context(self, profile, **kwargs):
            calls.append(("persistent", profile, kwargs))
            return persistent

    class Playwright:
        chromium = Chromium()

        def stop(self):
            calls.append(("stop",))

    monkeypatch.setattr(capture_browser, "require_runtime", lambda *args: _runtime())
    monkeypatch.setattr(
        patchright.sync_api, "sync_playwright",
        lambda: SimpleNamespace(start=lambda: Playwright()),
    )

    with recorder.browser_session(
        headless=True, record_video_dir=tmp_path / "recordings",
    ):
        pass
    with recorder.browser_session(
        headless=False, user_data_dir=tmp_path / "profile",
        browser_channel="chrome", profile_kind="consumer_maps",
        signed_out_required=True,
    ) as session:
        assert session.context is persistent

    assert calls[0] == ("ephemeral", {"headless": True})
    assert calls[1][1]["record_video_size"] == {"width": 1920, "height": 1080}
    persistent_call = next(item for item in calls if item[0] == "persistent")
    assert persistent_call[1] == str(tmp_path / "profile")
    assert persistent_call[2]["channel"] == "chrome"
    assert persistent_call[2]["locale"] == "en-US"
    assert ephemeral.close_count == persistent.close_count == 1
    assert ephemeral_browser.close_count == 1


def test_profile_lock_rejects_concurrent_process_use(tmp_path):
    profile = tmp_path / "profile"
    with capture_browser.profile_lock(profile):
        assert capture_browser.profile_is_available(profile) is False
        with pytest.raises(RuntimeError, match="already in use"):
            with capture_browser.profile_lock(profile):
                pass
    assert capture_browser.profile_is_available(profile) is True


def test_unsupported_browser_channel_is_a_hard_failure():
    with pytest.raises(RuntimeError, match="only bundled Chromium or Chrome Stable"):
        capture_browser.require_runtime(browser_channel="firefox")


def test_runtime_manifest_v2_hashes_recording(tmp_path):
    recording = tmp_path / "browser.mp4"
    recording.write_bytes(b"video")
    manifest = capture_browser.write_runtime_manifest(
        tmp_path / "browser-runtime.json", _runtime(), recording_path=recording,
    )
    value = __import__("json").loads(manifest.read_text())
    assert value["schema"] == "auditreel.browser-runtime/v2"
    assert value["browser_channel"] == "bundled"
    assert value["recording_sha256"] == hashlib.sha256(b"video").hexdigest()


def test_capture_orchestration_does_not_launch_patchright():
    """The browser adapter is the only place that may open a browser.

    Keeping the launcher in one module is what lets the runtime provenance,
    signed-out policy and recording metadata be enforced before a page exists.
    """
    for module in (capture_recorder, capture_session):
        source = inspect.getsource(module)
        assert "from patchright" not in source
        assert ".chromium.launch" not in source


@pytest.mark.smoke
@pytest.mark.skipif(shutil.which("ffprobe") is None, reason="ffprobe unavailable")
def test_real_patchright_records_local_1080p_video(tmp_path):
    record_dir = tmp_path / "recording"
    with recorder.browser_session(
        headless=True,
        user_data_dir=tmp_path / "profile",
        record_video_dir=record_dir,
        record_video_size={"width": 1920, "height": 1080},
    ) as session:
        page = session.context.new_page()
        page.goto(
            "data:text/html,<style>@keyframes move{to{transform:translateX(900px)}}"
            "</style><div style='width:100px;height:100px;background:%23f40;"
            "animation:move .7s linear'>AuditReel</div>",
            wait_until="commit", timeout=10000,
        )
        assert page.evaluate("navigator.webdriver") is False
        page.wait_for_timeout(800)
        video = page.video
        page.close()
        raw = Path(video.path())
    assert raw.is_file() and raw.stat().st_size > 0
    probe = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(raw),
    ], capture_output=True, text=True, check=True)
    assert probe.stdout.strip() == "1920x1080"


CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


@pytest.mark.smoke
@pytest.mark.skipif(not CHROME.is_file() or shutil.which("ffprobe") is None,
                    reason="Google Chrome Stable or ffprobe unavailable")
def test_real_chrome_profile_persists_state_and_records_1080p(tmp_path):
    profile = tmp_path / "auditreel-chrome-profile"
    record_dir = tmp_path / "chrome-recording"
    page_url = tmp_path / "state.html"
    page_url.write_text("<title>AuditReel</title>")
    options = {
        "user_data_dir": profile,
        "browser_channel": "chrome",
        "profile_kind": "consumer_maps",
        "signed_out_required": True,
    }
    with recorder.browser_session(headless=True, **options) as session:
        page = session.context.new_page()
        page.goto(page_url.as_uri())
        page.evaluate("localStorage.setItem('auditreel_state', 'kept')")
        page.close()
    with recorder.browser_session(
        headless=True, record_video_dir=record_dir,
        record_video_size={"width": 1920, "height": 1080}, **options,
    ) as session:
        assert session.runtime.browser_channel == "chrome"
        page = session.context.new_page()
        page.goto(page_url.as_uri())
        assert page.evaluate("localStorage.getItem('auditreel_state')") == "kept"
        page.wait_for_timeout(400)
        video = page.video
        page.close()
        raw = Path(video.path())
    probe = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(raw),
    ], capture_output=True, text=True, check=True)
    assert probe.stdout.strip() == "1920x1080"
