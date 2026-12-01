"""Bounded local pilot orchestration never authorizes external delivery."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from auditreel import capture_browser

from auditreel.pilot import run_pilot, run_shadow_batch
from auditreel.capture_guard import open_capture_circuit
from auditreel.maps_first import CONTRACT as MAPS_FIRST_CONTRACT


def test_pilot_runs_exactly_one_and_writes_human_gate(tmp_path):
    calls = []

    def runner(entity_id, **kwargs):
        calls.append((entity_id, kwargs))
        if entity_id == "blocked":
            raise RuntimeError("fresh evidence unsuitable")
        return {"entity_id": entity_id, "campaign_ready": False}

    path = tmp_path / "pilot-report.json"
    report = run_pilot(["one"], {}, str(path), runner=runner)

    assert [item[0] for item in calls] == ["one"]
    assert calls[0][1]["headless"] is True
    assert report["human_approved"] is False
    assert report["external_delivery"] is False
    assert report["completed"] == 1
    assert report["blocked"] == 0
    assert json.loads(path.read_text()) == report


def test_existing_pilot_report_is_never_overwritten(tmp_path):
    path = tmp_path / "pilot-report.json"
    path.write_text('{"old": true}')
    report = run_pilot(
        ["one"], {}, str(path),
        runner=lambda entity_id, **kwargs: {"entity_id": entity_id},
    )
    assert json.loads(path.read_text()) == {"old": True}
    assert report["report_path"] != str(path)
    assert json.loads(Path(report["report_path"]).read_text()) == report


def test_open_capture_circuit_is_reported_without_running_google(tmp_path):
    circuit = tmp_path / "circuit.json"
    open_capture_circuit(
        circuit, RuntimeError("Google Search CAPTCHA blocked"), 1800,
    )
    calls = []
    report = run_pilot(
        ["one"], {}, str(tmp_path / "report.json"),
        runner=lambda *args, **kwargs: calls.append(args),
        circuit_path=str(circuit),
    )
    assert calls == []
    assert report["results"][0]["reason_code"] == "google_captcha"
    assert report["capture_circuit"]["status"] == "manual_clear_required"


def test_maps_first_uses_separate_health_and_circuit_from_search_lane(tmp_path, monkeypatch):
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
    legacy_circuit = tmp_path / "google-capture-circuit.json"
    open_capture_circuit(
        legacy_circuit, RuntimeError("Google Search CAPTCHA blocked"),
    )
    health = tmp_path / "maps-health.json"
    health.write_text(json.dumps({
        "schema": "auditreel.maps-direct-health/v2",
        "status": "passed",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "entrypoint": "google_maps_direct",
        "signed_out": True,
        "capture_browser": {
            "schema": capture_browser.RUNTIME_SCHEMA,
            "provider": capture_browser.PROVIDER,
            "wrapper_version": capture_browser.WRAPPER_VERSION,
            "browser_channel": capture_browser.CHROME_CHANNEL,
            "browser_version": "150.0.7871.115",
            "binary_sha256": "a" * 64,
            "signed_out_required": True,
        },
    }))
    calls = []
    report = run_pilot(
        ["new-real-lead"], {}, str(tmp_path / "report.json"),
        runner=lambda entity_id, **kwargs: calls.append((entity_id, kwargs)) or {
            "entity_id": entity_id, "campaign_ready": False,
        },
        contract=MAPS_FIRST_CONTRACT,
        maps_health_path=str(health),
        circuit_path=str(tmp_path / "google-maps-direct-capture-circuit.json"),
        attempts_path=str(tmp_path / "maps-attempts.jsonl"),
        budget={"min_interval_seconds": 0, "max_searches_per_hour": 20,
                "max_searches_per_day": 20, "max_searches_per_reel": 2,
                "dedupe_hours": 24},
    )
    assert calls[0][1]["contract"] == MAPS_FIRST_CONTRACT
    assert report["completed"] == 1
    assert report["capture_entrypoint"] == "google_maps_direct"
    assert json.loads(legacy_circuit.read_text())["status"] == "manual_clear_required"


def test_pilot_records_append_only_capture_attempt(tmp_path):
    circuit = tmp_path / "circuit.json"
    attempts = tmp_path / "attempts.jsonl"
    report = run_pilot(
        ["one"], {}, str(tmp_path / "report.json"),
        runner=lambda entity_id, **kwargs: {"entity_id": entity_id},
        circuit_path=str(circuit), attempts_path=str(attempts),
        lock_path=str(tmp_path / "capture.lock"),
        budget={"min_interval_seconds": 0, "max_searches_per_hour": 20,
                "max_searches_per_day": 20, "max_searches_per_reel": 2,
                "dedupe_hours": 24},
    )
    events = [json.loads(line) for line in attempts.read_text().splitlines()]
    assert report["completed"] == 1
    assert [item["event"] for item in events] == ["started", "finished"]
    assert events[0]["consumer_search_count"] == 2


def test_rate_limited_pilot_is_queued_without_running_google(tmp_path):
    attempts = tmp_path / "attempts.jsonl"
    from auditreel.capture_guard import begin_attempt
    begin_attempt(attempts, candidate_id="earlier", query="earlier")
    calls = []
    report = run_pilot(
        ["one"], {}, str(tmp_path / "report.json"),
        runner=lambda *args, **kwargs: calls.append(args),
        circuit_path=str(tmp_path / "circuit.json"),
        attempts_path=str(attempts),
        budget={"min_interval_seconds": 900, "max_searches_per_hour": 20,
                "max_searches_per_day": 20, "max_searches_per_reel": 2,
                "dedupe_hours": 24},
    )
    assert calls == []
    assert report["queued"] == 1
    assert report["blocked"] == 0
    assert report["results"][0]["status"] == "queued"


def test_shadow_challenge_stops_remaining_queue(tmp_path):
    pilot = tmp_path / "pilot-qa.json"
    pilot.write_text(json.dumps({"verdict": "pass", "human_approved": True}))
    calls = []

    def runner(entity_id, **kwargs):
        calls.append(entity_id)
        if entity_id == "shadow-1":
            raise RuntimeError("Google Search CAPTCHA blocked")
        return {"campaign_ready": False}

    ids = [f"shadow-{index}" for index in range(5)]
    report = run_shadow_batch(
        ids, {}, str(tmp_path / "shadow.json"), approved_pilot_qa=str(pilot),
        runner=runner, circuit_path=str(tmp_path / "circuit.json"),
        attempts_path=str(tmp_path / "attempts.jsonl"),
        lock_path=str(tmp_path / "capture.lock"),
        budget={"min_interval_seconds": 0, "max_searches_per_hour": 20,
                "max_searches_per_day": 20, "max_searches_per_reel": 2,
                "dedupe_hours": 0},
    )
    assert calls == ["shadow-0", "shadow-1"]
    assert [item["status"] for item in report["results"]] == [
        "rendered", "blocked", "queued", "queued", "queued",
    ]


def test_pilot_rejects_anything_other_than_one_id(tmp_path):
    with pytest.raises(ValueError):
        run_pilot([], {}, str(tmp_path / "report.json"))
    with pytest.raises(ValueError):
        run_pilot(["one", "two"], {}, str(tmp_path / "report.json"))


def test_shadow_batch_requires_approved_pilot_and_exactly_five_videos(tmp_path):
    pilot = tmp_path / "pilot-qa.json"
    pilot.write_text(json.dumps({"verdict": "pass", "human_approved": True}))
    calls = []

    def runner(entity_id, **kwargs):
        calls.append(entity_id)
        return {"entity_id": entity_id, "campaign_ready": False}

    ids = [f"shadow-{index}" for index in range(5)]
    report = run_shadow_batch(
        ids, {}, str(tmp_path / "shadow-report.json"),
        approved_pilot_qa=str(pilot), runner=runner,
    )
    assert calls == ids
    assert report["external_delivery"] is False
    assert report["scale_authorized"] is False

    pilot.write_text(json.dumps({"verdict": "human_review_required", "human_approved": False}))
    with pytest.raises(ValueError, match="explicit human review"):
        run_shadow_batch(ids, {}, str(tmp_path / "blocked.json"),
                         approved_pilot_qa=str(pilot), runner=runner)
