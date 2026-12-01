"""Persistent fail-closed controls for consumer Google capture.

Official Places traffic is not governed here. This module protects the much
smaller signed-out consumer-browser lane: one process at a time, bounded search
reservations, append-only attempt evidence, and explicit operator recovery after
a Google challenge.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path


SCHEMA = "auditreel.capture-circuit/v2"
ATTEMPT_SCHEMA = "auditreel.capture-attempt/v1"
DEFAULT_BUDGET = {
    "min_interval_seconds": 900,
    "max_searches_per_hour": 4,
    "max_searches_per_day": 20,
    "max_searches_per_reel": 2,
    "dedupe_hours": 24,
}

CAPTURE_FAILURE_MARKERS = {
    "google_captcha": ("captcha", "unusual traffic", "/sorry/"),
    "google_consent": ("consent",),
    "browser_context_closed": (
        "browser has been closed", "context or browser has been closed",
        "target page, context or browser has been closed",
    ),
}


class CaptureCircuitOpen(RuntimeError):
    def __init__(self, state: dict):
        self.state = state
        status = state.get("status")
        if status == "manual_clear_required":
            detail = "an operator clears it with auditreel-capture-clear --headful"
        elif status == "canary_pending" and state.get("canary_consumed_at"):
            detail = "an operator authorizes another canary"
        else:
            detail = str(state.get("next_allowed_at") or "capture becomes available")
        super().__init__(f"Google live-capture circuit is {status} until {detail}")


def _now(value: datetime | None = None) -> datetime:
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc)


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _write(path: str | Path, state: dict) -> dict:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(state, indent=2, sort_keys=True))
    return state


def _migrate_v1(value: dict) -> dict:
    status = "manual_clear_required" if value.get("status") == "open" else "closed"
    return {
        "schema": SCHEMA,
        "status": status,
        "reason_code": value.get("reason_code"),
        "opened_at": value.get("opened_at"),
        "next_allowed_at": value.get("blocked_until"),
        "attempt_count": 0,
        "successful_capture_count": 0,
        "last_failure": value.get("last_failure"),
        "migrated_from": "auditreel.capture-circuit/v1",
    }


def classify_capture_failure(exc: Exception) -> str | None:
    if isinstance(exc, CaptureCircuitOpen):
        return str(exc.state.get("reason_code") or "capture_circuit_open")
    explicit = getattr(exc, "reason_code", None)
    if explicit:
        return str(explicit)
    message = str(exc).lower()
    for reason, markers in CAPTURE_FAILURE_MARKERS.items():
        if any(marker in message for marker in markers):
            return reason
    return None


def load_circuit(path: str | Path) -> dict:
    source = Path(path)
    if not source.is_file():
        return {
            "schema": SCHEMA, "status": "closed", "attempt_count": 0,
            "successful_capture_count": 0,
        }
    value = json.loads(source.read_text())
    if value.get("schema") == "auditreel.capture-circuit/v1":
        return _migrate_v1(value)
    if value.get("schema") != SCHEMA:
        raise ValueError("unknown capture-circuit schema")
    return value


def load_attempt_events(path: str | Path | None) -> list[dict]:
    if not path or not Path(path).is_file():
        return []
    events = []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get("schema") != ATTEMPT_SCHEMA:
            raise ValueError("unknown capture-attempt schema")
        events.append(event)
    return events


def append_attempt_event(path: str | Path, event: dict) -> dict:
    value = {"schema": ATTEMPT_SCHEMA, **event}
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(value, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return value


def begin_attempt(path: str | Path, *, candidate_id: str, query: str,
                  search_count: int = 2, stage: str = "campaign",
                  now: datetime | None = None) -> str:
    attempt_id = uuid.uuid4().hex
    append_attempt_event(path, {
        "attempt_id": attempt_id,
        "event": "started",
        "candidate_id": candidate_id,
        "query": query,
        "stage": stage,
        "started_at": _now(now).isoformat(),
        "consumer_search_count": int(search_count),
    })
    return attempt_id


def finish_attempt(path: str | Path, attempt_id: str, *, candidate_id: str,
                   query: str, status: str, reason_code: str | None = None,
                   evidence_path: str | None = None,
                   screenshot_sha256: str | None = None,
                   search_count: int = 2, stage: str = "campaign",
                   now: datetime | None = None) -> dict:
    return append_attempt_event(path, {
        "attempt_id": attempt_id,
        "event": "finished",
        "candidate_id": candidate_id,
        "query": query,
        "stage": stage,
        "completed_at": _now(now).isoformat(),
        "status": status,
        "reason_code": reason_code,
        "evidence_path": evidence_path,
        "screenshot_sha256": screenshot_sha256,
        "consumer_search_count": int(search_count),
    })


def _started_events(path: str | Path | None) -> list[dict]:
    return [item for item in load_attempt_events(path) if item.get("event") == "started"]


def traffic_status(attempts_path: str | Path | None, *, budget: dict | None = None,
                   now: datetime | None = None) -> dict:
    policy = {**DEFAULT_BUDGET, **(budget or {})}
    observed = _now(now)
    started = _started_events(attempts_path)
    hour_start = observed - timedelta(hours=1)
    day_start = observed - timedelta(hours=24)

    def count_since(boundary: datetime) -> int:
        return sum(
            int(item.get("consumer_search_count") or 0)
            for item in started
            if _parse(str(item["started_at"])) >= boundary
        )

    last_started = max(
        (_parse(str(item["started_at"])) for item in started), default=None,
    )
    next_allowed = (
        last_started + timedelta(seconds=int(policy["min_interval_seconds"]))
        if last_started else observed
    )
    return {
        "policy": policy,
        "searches_last_hour": count_since(hour_start),
        "searches_last_day": count_since(day_start),
        "last_started_at": last_started.isoformat() if last_started else None,
        "next_allowed_at": next_allowed.isoformat(),
    }


def _rate_limited(state: dict, reason: str, next_allowed_at: str) -> CaptureCircuitOpen:
    return CaptureCircuitOpen({
        "schema": SCHEMA,
        **state,
        "status": "rate_limited",
        "reason_code": reason,
        "next_allowed_at": next_allowed_at,
    })


def assert_traffic_allowed(attempts_path: str | Path | None, *, candidate_id: str,
                           query: str, budget: dict | None = None,
                           now: datetime | None = None,
                           allow_canary: bool = False) -> dict:
    observed = _now(now)
    status = traffic_status(attempts_path, budget=budget, now=observed)
    policy = status["policy"]
    reserve = int(policy["max_searches_per_reel"])
    if not allow_canary:
        next_allowed = _parse(status["next_allowed_at"])
        if observed < next_allowed:
            raise _rate_limited({}, "capture_min_interval", next_allowed.isoformat())
    if status["searches_last_hour"] + reserve > int(policy["max_searches_per_hour"]):
        raise _rate_limited({}, "capture_hourly_budget", (observed + timedelta(hours=1)).isoformat())
    if status["searches_last_day"] + reserve > int(policy["max_searches_per_day"]):
        raise _rate_limited({}, "capture_daily_budget", (observed + timedelta(hours=24)).isoformat())
    if not allow_canary:
        cutoff = observed - timedelta(hours=int(policy["dedupe_hours"]))
        for item in _started_events(attempts_path):
            if (_parse(str(item["started_at"])) >= cutoff
                    and item.get("candidate_id") == candidate_id
                    and item.get("query") == query):
                next_allowed = _parse(str(item["started_at"])) + timedelta(
                    hours=int(policy["dedupe_hours"])
                )
                raise _rate_limited(
                    {}, "duplicate_candidate_query", next_allowed.isoformat()
                )
    return status


def assert_capture_allowed(path: str | Path, *, attempts_path: str | Path | None = None,
                           candidate_id: str = "", query: str = "",
                           budget: dict | None = None,
                           now: datetime | None = None) -> dict:
    state = load_circuit(path)
    status = state.get("status")
    if status == "manual_clear_required":
        raise CaptureCircuitOpen(state)
    if status == "rate_limited" and state.get("next_allowed_at"):
        if _now(now) < _parse(str(state["next_allowed_at"])):
            raise CaptureCircuitOpen(state)
        state = {**state, "status": "closed"}
    canary = status == "canary_pending"
    if canary and state.get("canary_consumed_at"):
        raise CaptureCircuitOpen(state)
    traffic = assert_traffic_allowed(
        attempts_path, candidate_id=candidate_id, query=query, budget=budget,
        now=now, allow_canary=canary,
    )
    if canary:
        state = {
            **state,
            "canary_consumed_at": _now(now).isoformat(),
        }
        _write(path, state)
    return {**state, "canary": canary, "traffic": traffic}


def open_capture_circuit(path: str | Path, exc: Exception, cooldown_seconds: int = 0, *,
                         now: datetime | None = None) -> dict:
    """Require explicit clearance after a challenge; time never reopens capture."""
    reason = classify_capture_failure(exc)
    if not reason:
        raise ValueError("cannot open capture circuit for a non-capture failure")
    observed = _now(now)
    previous = load_circuit(path)
    state = {
        "schema": SCHEMA,
        "status": "manual_clear_required",
        "reason_code": reason,
        "opened_at": observed.isoformat(),
        "next_allowed_at": None,
        "attempt_count": int(previous.get("attempt_count") or 0) + 1,
        "successful_capture_count": int(previous.get("successful_capture_count") or 0),
        "last_success": previous.get("last_success"),
        "last_failure": {
            "message": str(exc),
            "url": getattr(exc, "url", None),
            "evidence_path": getattr(exc, "evidence_path", None),
            "screenshot_sha256": getattr(exc, "screenshot_sha256", None),
        },
    }
    return _write(path, state)


def authorize_canary(path: str | Path, *, screenshot_path: str | Path,
                     signed_out: bool, now: datetime | None = None) -> dict:
    if not signed_out:
        raise ValueError("capture canary requires a verified signed-out AuditReel Agent profile")
    previous = load_circuit(path)
    if previous.get("status") != "manual_clear_required":
        raise ValueError("capture circuit does not require manual clearance")
    screenshot = Path(screenshot_path)
    if not screenshot.is_file():
        raise ValueError("manual-clearance screenshot is missing")
    observed = _now(now)
    state = {
        **previous,
        "schema": SCHEMA,
        "status": "canary_pending",
        "canary_consumed_at": None,
        "operator_clearance": {
            "cleared_at": observed.isoformat(),
            "signed_out": True,
            "screenshot_path": str(screenshot.resolve()),
            "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
        },
    }
    return _write(path, state)


def close_capture_circuit(path: str | Path, *, now: datetime | None = None) -> dict:
    previous = load_circuit(path)
    observed = _now(now)
    state = {
        "schema": SCHEMA,
        "status": "closed",
        "closed_at": observed.isoformat(),
        "attempt_count": int(previous.get("attempt_count") or 0),
        "successful_capture_count": int(previous.get("successful_capture_count") or 0) + 1,
        "last_success": {"captured_at": observed.isoformat()},
        "last_failure": previous.get("last_failure"),
        "operator_clearance": previous.get("operator_clearance"),
    }
    return _write(path, state)


@contextmanager
def capture_slot(lock_path: str | Path):
    """Hold the one allowed consumer-capture worker across a campaign attempt."""
    target = Path(lock_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = target.open("a+")
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise _rate_limited({}, "capture_concurrency", _now().isoformat()) from None
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps({"pid": os.getpid(), "acquired_at": _now().isoformat()}))
        handle.flush()
        yield
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def capture_status(circuit_path: str | Path, attempts_path: str | Path | None = None,
                   *, budget: dict | None = None) -> dict:
    return {
        "circuit": load_circuit(circuit_path),
        "traffic": traffic_status(attempts_path, budget=budget),
        "attempt_event_count": len(load_attempt_events(attempts_path)),
    }
