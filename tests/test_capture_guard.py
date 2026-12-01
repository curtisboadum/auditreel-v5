"""Consumer Google capture is serialized and never retries challenges by time."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from auditreel.capture_guard import (
    CaptureCircuitOpen,
    append_attempt_event,
    assert_capture_allowed,
    assert_traffic_allowed,
    authorize_canary,
    begin_attempt,
    capture_slot,
    classify_capture_failure,
    close_capture_circuit,
    finish_attempt,
    load_attempt_events,
    load_circuit,
    open_capture_circuit,
)


def test_captcha_requires_manual_clearance_even_after_old_cooldown(tmp_path):
    path = tmp_path / "circuit.json"
    now = datetime(2026, 7, 14, tzinfo=timezone.utc)
    error = RuntimeError("Google Search CAPTCHA blocked local-results capture")
    assert classify_capture_failure(error) == "google_captcha"

    state = open_capture_circuit(path, error, 1800, now=now)
    assert state["schema"] == "auditreel.capture-circuit/v2"
    assert state["status"] == "manual_clear_required"
    with pytest.raises(CaptureCircuitOpen):
        assert_capture_allowed(path, now=now + timedelta(days=5))


def test_operator_clearance_authorizes_exactly_one_canary(tmp_path):
    path = tmp_path / "circuit.json"
    screenshot = tmp_path / "clear.png"
    screenshot.write_bytes(b"clear")
    now = datetime(2026, 7, 14, tzinfo=timezone.utc)
    open_capture_circuit(path, RuntimeError("captcha"), now=now)
    state = authorize_canary(path, screenshot_path=screenshot, signed_out=True, now=now)
    assert state["status"] == "canary_pending"
    assert state["operator_clearance"]["screenshot_sha256"]

    canary = assert_capture_allowed(path, now=now)
    assert canary["canary"] is True
    with pytest.raises(CaptureCircuitOpen):
        assert_capture_allowed(path, now=now + timedelta(hours=1))
    assert close_capture_circuit(path, now=now)["status"] == "closed"


def test_v1_open_state_migrates_fail_closed(tmp_path):
    path = tmp_path / "circuit.json"
    path.write_text(json.dumps({
        "schema": "auditreel.capture-circuit/v1",
        "status": "open",
        "blocked_until": "2026-07-14T12:00:00+00:00",
        "reason_code": "google_captcha",
        "last_failure": {"message": "captcha"},
    }))
    state = load_circuit(path)
    assert state["schema"] == "auditreel.capture-circuit/v2"
    assert state["status"] == "manual_clear_required"


def test_attempt_ledger_is_append_only_and_budgeted(tmp_path):
    path = tmp_path / "attempts.jsonl"
    now = datetime(2026, 7, 14, tzinfo=timezone.utc)
    attempt = begin_attempt(
        path, candidate_id="one", query="roofing Austin TX", now=now,
    )
    finish_attempt(
        path, attempt, candidate_id="one", query="roofing Austin TX",
        status="blocked", reason_code="google_captcha", now=now,
    )
    events = load_attempt_events(path)
    assert [item["event"] for item in events] == ["started", "finished"]
    assert all(item["schema"] == "auditreel.capture-attempt/v1" for item in events)

    with pytest.raises(CaptureCircuitOpen) as caught:
        assert_traffic_allowed(
            path, candidate_id="two", query="plumber Austin TX",
            now=now + timedelta(minutes=5),
        )
    assert caught.value.state["reason_code"] == "capture_min_interval"


def test_budget_caps_four_searches_per_hour_and_deduplicates(tmp_path):
    path = tmp_path / "attempts.jsonl"
    now = datetime(2026, 7, 14, tzinfo=timezone.utc)
    for index in range(2):
        append_attempt_event(path, {
            "attempt_id": str(index), "event": "started", "candidate_id": str(index),
            "query": f"query-{index}",
            "started_at": (now - timedelta(minutes=45 - index * 20)).isoformat(),
            "consumer_search_count": 2,
        })
    with pytest.raises(CaptureCircuitOpen) as caught:
        assert_traffic_allowed(
            path, candidate_id="new", query="new-query", now=now,
            budget={"min_interval_seconds": 0},
        )
    assert caught.value.state["reason_code"] == "capture_hourly_budget"

    with pytest.raises(CaptureCircuitOpen) as caught:
        assert_traffic_allowed(
            path, candidate_id="0", query="query-0", now=now + timedelta(hours=2),
            budget={"min_interval_seconds": 0, "max_searches_per_hour": 20},
        )
    assert caught.value.state["reason_code"] == "duplicate_candidate_query"


def test_capture_slot_rejects_concurrent_worker(tmp_path):
    lock = tmp_path / "capture.lock"
    with capture_slot(lock):
        with pytest.raises(CaptureCircuitOpen) as caught:
            with capture_slot(lock):
                pass
    assert caught.value.state["reason_code"] == "capture_concurrency"
