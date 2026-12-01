from contextlib import contextmanager
from pathlib import Path

import pytest

from auditreel.capture_cli import (
    clear_capture_challenge,
    record_clearance_block,
    signed_out_google_context,
)
from auditreel.capture_guard import load_circuit, open_capture_circuit


class Context:
    def __init__(self, cookies=()):
        self._cookies = list(cookies)
        self.page = Page()

    def cookies(self, _url):
        return self._cookies

    def new_page(self):
        return self.page


class Page:
    url = "https://www.google.com/search"

    def goto(self, url, **_kwargs):
        self.url = url

    def screenshot(self, path):
        Path(path).write_bytes(b"healthy")

    def close(self):
        pass


def test_google_auth_cookies_fail_signed_out_check():
    assert signed_out_google_context(Context()) is True
    assert signed_out_google_context(Context([{"name": "SID"}])) is False


def test_clearance_records_screenshot_and_authorizes_one_canary(tmp_path):
    circuit = tmp_path / "circuit.json"
    error = RuntimeError("Google CAPTCHA")
    error.url = "https://www.google.com/sorry/"
    open_capture_circuit(circuit, error)
    context = Context()

    @contextmanager
    def session_factory(**_kwargs):
        yield type("Session", (), {"context": context})()

    state = clear_capture_challenge(
        circuit_path=circuit,
        user_data_dir=tmp_path / "profile",
        evidence_dir=tmp_path / "health",
        session_factory=session_factory,
        challenge_waiter=lambda *args, **kwargs: None,
    )
    assert state["status"] == "canary_pending"
    assert state["operator_clearance"]["signed_out"] is True
    assert Path(state["operator_clearance"]["screenshot_path"]).is_file()


def test_clearance_rejects_logged_in_profile(tmp_path):
    circuit = tmp_path / "circuit.json"
    open_capture_circuit(circuit, RuntimeError("Google CAPTCHA"))
    context = Context([{"name": "SAPISID"}])

    @contextmanager
    def session_factory(**_kwargs):
        yield type("Session", (), {"context": context})()

    with pytest.raises(RuntimeError, match="Google account cookies"):
        clear_capture_challenge(
            circuit_path=circuit, user_data_dir=tmp_path / "profile",
            evidence_dir=tmp_path / "health", session_factory=session_factory,
            challenge_waiter=lambda *args, **kwargs: None,
        )


def test_clearance_block_is_persisted_as_manual_v2_state(tmp_path):
    circuit = tmp_path / "circuit.json"
    open_capture_circuit(circuit, RuntimeError("Google CAPTCHA"))
    error = RuntimeError("capture health check CAPTCHA was not cleared")
    error.reason_code = "google_captcha"
    error.evidence_path = str(tmp_path / "blocked.json")
    error.screenshot_sha256 = "abc123"
    state = record_clearance_block(circuit, error)
    assert state["schema"] == "auditreel.capture-circuit/v2"
    assert state["status"] == "manual_clear_required"
    assert load_circuit(circuit)["last_failure"]["screenshot_sha256"] == "abc123"
