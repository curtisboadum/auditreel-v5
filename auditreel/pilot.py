"""Bounded local pilot runner. It has no send or publish capability."""

from __future__ import annotations

import argparse
import json
import uuid
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

from auditreel import capture_guard, config, maps_first, maps_health, pipeline, places_ui


CONSUMER_MAPS_CONTRACTS = {"no-site-low-rank-v1", maps_first.CONTRACT}
CONTRACTS = {*CONSUMER_MAPS_CONTRACTS, places_ui.CONTRACT}


def load_prefilter(path: str | Path) -> dict:
    source = Path(path)
    value = json.loads(source.read_text())
    if value.get("schema") != "auditreel.places-prefilter/v2":
        raise ValueError("pilot requires an auditreel.places-prefilter/v2 artifact")
    expires = datetime.fromisoformat(
        str(value.get("expires_at") or "").replace("Z", "+00:00")
    ).astimezone(timezone.utc)
    if datetime.now(timezone.utc) >= expires:
        raise ValueError("Places prefilter has expired; source candidates again")
    if not value.get("candidates"):
        raise ValueError("Places prefilter contains no registry-matched candidates")
    return value


def _append_only_path(output_path: str | Path) -> Path:
    requested = Path(output_path)
    if not requested.exists():
        return requested
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return requested.with_name(
        f"{requested.stem}-{stamp}-{uuid.uuid4().hex[:8]}{requested.suffix}"
    )


def capture_budget(settings: dict) -> dict:
    values = settings.get("google_places", {})
    return {
        "min_interval_seconds": int(values.get("capture_min_interval_seconds", 900)),
        "max_searches_per_hour": int(values.get("capture_max_searches_per_hour", 4)),
        "max_searches_per_day": int(values.get("capture_max_searches_per_day", 20)),
        "max_searches_per_reel": int(values.get("capture_max_searches_per_reel", 2)),
        "dedupe_hours": int(values.get("capture_dedupe_hours", 24)),
    }


def run_pilot(entity_ids: list[str], settings: dict, output_path: str, *,
              runner=pipeline.run, run_model_qa: bool = True,
              headless: bool = True, prefilter_path: str | None = None,
              circuit_path: str | None = None,
              attempts_path: str | None = None,
              lock_path: str | None = None,
              budget: dict | None = None,
              contract: str = "no-site-low-rank-v1",
              approval_path: str | None = None,
              maps_health_path: str | None = None) -> dict:
    if contract not in CONTRACTS:
        raise ValueError(f"unknown pilot contract: {contract}")
    if contract == maps_first.CONTRACT:
        maps_health.require_passing_health(
            maps_health_path or Path(settings.get("paths", {}).get("state_dir", "state"))
            / "maps-direct-health.json"
        )
    approval = None
    approval_error = None
    if contract == places_ui.CONTRACT:
        try:
            approval = places_ui.require_video_approval(
                approval_path or Path(settings.get("paths", {}).get("state_dir", "state"))
                / "google-places-video-approval.json"
            )
        except places_ui.PlacesUIBlocked as exc:
            approval_error = exc
    ids = [value.strip() for value in entity_ids if value.strip()]
    prefilter = load_prefilter(prefilter_path) if prefilter_path else None
    candidate = None
    if prefilter:
        if not ids:
            ids = [str(prefilter["candidates"][0]["entity_id"])]
        matches = [item for item in prefilter["candidates"]
                   if str(item.get("entity_id")) == ids[0]]
        if len(matches) != 1:
            raise ValueError("requested entity is not uniquely present in the prefilter")
        candidate = matches[0]
    if len(ids) != 1:
        raise ValueError("the release workflow requires exactly one pilot entity ID")
    results = []
    circuit = None
    for entity_id in ids:
        attempt_id = None
        query = str((candidate or {}).get("query") or "")
        try:
            if approval_error is not None:
                raise approval_error
            uses_consumer_maps = contract in CONSUMER_MAPS_CONTRACTS
            slot = capture_guard.capture_slot(lock_path) if lock_path else nullcontext()
            with slot:
                if circuit_path and uses_consumer_maps:
                    circuit = capture_guard.assert_capture_allowed(
                        circuit_path, attempts_path=attempts_path,
                        candidate_id=entity_id, query=query, budget=budget,
                    )
                if attempts_path and uses_consumer_maps:
                    attempt_id = capture_guard.begin_attempt(
                        attempts_path, candidate_id=entity_id, query=query,
                        search_count=int((budget or {}).get("max_searches_per_reel", 2)),
                    )
                kwargs = {
                    "settings": settings, "renderer": "hyperframes",
                    "run_model_qa": run_model_qa, "headless": headless,
                    "contract": contract,
                }
                if approval:
                    kwargs["places_ui_approval"] = approval
                if candidate:
                    kwargs["prefilter_candidate"] = candidate
                summary = runner(entity_id, **kwargs)
                if attempts_path and attempt_id:
                    capture_guard.finish_attempt(
                        attempts_path, attempt_id, candidate_id=entity_id, query=query,
                        status="rendered",
                        search_count=int((budget or {}).get("max_searches_per_reel", 2)),
                    )
                if circuit_path and uses_consumer_maps:
                    circuit = capture_guard.close_capture_circuit(circuit_path)
            results.append({"entity_id": entity_id, "status": "rendered", "summary": summary})
        except Exception as exc:
            reason_code = (getattr(exc, "reason_code", None)
                           or capture_guard.classify_capture_failure(exc))
            if attempts_path and attempt_id:
                capture_guard.finish_attempt(
                    attempts_path, attempt_id, candidate_id=entity_id, query=query,
                    status="blocked", reason_code=reason_code,
                    evidence_path=getattr(exc, "evidence_path", None),
                    screenshot_sha256=getattr(exc, "screenshot_sha256", None),
                    search_count=int((budget or {}).get("max_searches_per_reel", 2)),
                )
            if isinstance(exc, capture_guard.CaptureCircuitOpen):
                circuit = exc.state
            elif reason_code and circuit_path and contract in CONSUMER_MAPS_CONTRACTS:
                circuit = capture_guard.open_capture_circuit(
                    circuit_path, exc,
                )
            elif circuit_path and circuit and circuit.get("canary"):
                # The one-use canary reached Google successfully and failed a
                # later qualification/QA gate, so the browser lane is healthy.
                circuit = capture_guard.close_capture_circuit(circuit_path)
            result_status = (
                "queued" if isinstance(exc, capture_guard.CaptureCircuitOpen)
                and exc.state.get("status") == "rate_limited" else "blocked"
            )
            results.append({
                "entity_id": entity_id,
                "status": result_status,
                "reason": str(exc),
                "reason_code": reason_code,
            })
    report = {
        "schema": "auditreel.pilot-report/v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "requested": len(ids),
        "completed": sum(item["status"] == "rendered" for item in results),
        "blocked": sum(item["status"] == "blocked" for item in results),
        "queued": sum(item["status"] == "queued" for item in results),
        "human_approved": False,
        "external_delivery": False,
        "contract": contract,
        "evidence_authority": (places_ui.AUTHORITY if contract == places_ui.CONTRACT
                               else "consumer_maps_rank"),
        "capture_entrypoint": (
            "google_places_ui" if contract == places_ui.CONTRACT
            else maps_first.CAPTURE_ENTRYPOINT if contract == maps_first.CONTRACT
            else maps_first.LEGACY_CAPTURE_ENTRYPOINT
        ),
        "capacity_target": (places_ui.production_policy(settings)
                            if contract == places_ui.CONTRACT else None),
        "prefilter_run_id": prefilter.get("run_id") if prefilter else None,
        "capture_circuit": circuit,
        "results": results,
    }
    path = _append_only_path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    report["report_path"] = str(path.resolve())
    path.write_text(json.dumps(report, indent=2, sort_keys=True))
    return report


def run_shadow_batch(entity_ids: list[str], settings: dict, output_path: str, *,
                     approved_pilot_qa: str, runner=pipeline.run,
                     run_model_qa: bool = True, headless: bool = True,
                     circuit_path: str | None = None,
                     attempts_path: str | None = None,
                     lock_path: str | None = None,
                     budget: dict | None = None,
                     contract: str = "no-site-low-rank-v1",
                     approval_path: str | None = None,
                     maps_health_path: str | None = None) -> dict:
    """Render exactly five delivery-disabled shadows after an approved pilot."""
    if contract not in CONTRACTS:
        raise ValueError(f"unknown shadow contract: {contract}")
    if contract == maps_first.CONTRACT:
        maps_health.require_passing_health(
            maps_health_path or Path(settings.get("paths", {}).get("state_dir", "state"))
            / "maps-direct-health.json"
        )
    approval = None
    if contract == places_ui.CONTRACT:
        approval = places_ui.require_video_approval(
            approval_path or Path(settings.get("paths", {}).get("state_dir", "state"))
            / "google-places-video-approval.json"
        )
    ids = [value.strip() for value in entity_ids if value.strip()]
    if len(ids) != 5:
        raise ValueError("the shadow stage requires exactly five entity IDs")
    pilot_path = Path(approved_pilot_qa)
    if not pilot_path.is_file():
        raise ValueError("approved pilot QA report is missing")
    pilot_qa = json.loads(pilot_path.read_text())
    if (pilot_qa.get("verdict") != "pass"
            or pilot_qa.get("human_approved") is not True):
        raise ValueError("pilot must pass automated QA and explicit human review first")
    results = []
    stop_queue = False
    queued_reason = "consumer capture is paused"
    for index, entity_id in enumerate(ids):
        if stop_queue:
            results.append({
                "entity_id": entity_id, "status": "queued",
                "reason": queued_reason,
            })
            continue
        attempt_id = None
        query = ""
        try:
            slot = capture_guard.capture_slot(lock_path) if lock_path else nullcontext()
            with slot:
                uses_consumer_maps = contract in CONSUMER_MAPS_CONTRACTS
                if circuit_path and uses_consumer_maps:
                    capture_guard.assert_capture_allowed(
                        circuit_path, attempts_path=attempts_path,
                        candidate_id=entity_id, query=query, budget=budget,
                    )
                if attempts_path and uses_consumer_maps:
                    attempt_id = capture_guard.begin_attempt(
                        attempts_path, candidate_id=entity_id, query=query,
                        search_count=int((budget or {}).get("max_searches_per_reel", 2)),
                    )
                kwargs = {
                    "settings": settings, "renderer": "hyperframes",
                    "run_model_qa": run_model_qa, "headless": headless,
                    "contract": contract,
                }
                if approval:
                    kwargs["places_ui_approval"] = approval
                summary = runner(entity_id, **kwargs)
                if attempts_path and attempt_id:
                    capture_guard.finish_attempt(
                        attempts_path, attempt_id, candidate_id=entity_id, query=query,
                        status="rendered",
                        search_count=int((budget or {}).get("max_searches_per_reel", 2)),
                    )
                if circuit_path and uses_consumer_maps:
                    capture_guard.close_capture_circuit(circuit_path)
            results.append({"entity_id": entity_id, "status": "rendered", "summary": summary})
        except Exception as exc:
            reason_code = (getattr(exc, "reason_code", None)
                           or capture_guard.classify_capture_failure(exc))
            if attempts_path and attempt_id:
                capture_guard.finish_attempt(
                    attempts_path, attempt_id, candidate_id=entity_id, query=query,
                    status="blocked", reason_code=reason_code,
                    evidence_path=getattr(exc, "evidence_path", None),
                    screenshot_sha256=getattr(exc, "screenshot_sha256", None),
                    search_count=int((budget or {}).get("max_searches_per_reel", 2)),
                )
            is_rate_limited = (
                isinstance(exc, capture_guard.CaptureCircuitOpen)
                and exc.state.get("status") == "rate_limited"
            )
            if isinstance(exc, capture_guard.CaptureCircuitOpen):
                stop_queue = True
                queued_reason = f"consumer capture paused: {reason_code}"
            elif reason_code and circuit_path and contract in CONSUMER_MAPS_CONTRACTS:
                capture_guard.open_capture_circuit(circuit_path, exc)
                stop_queue = True
                queued_reason = f"consumer capture stopped after {reason_code}"
            results.append({
                "entity_id": entity_id,
                "status": "queued" if is_rate_limited else "blocked",
                "reason": str(exc),
                "reason_code": reason_code,
            })
    scale_authorized = bool(results) and all(
        item.get("status") == "rendered"
        and (item.get("summary") or {}).get("campaign_ready") is True
        for item in results
    )
    report = {
        "schema": "auditreel.shadow-report/v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "approved_pilot_qa": str(pilot_path),
        "requested": 5,
        "completed": sum(item["status"] == "rendered" for item in results),
        "blocked": sum(item["status"] == "blocked" for item in results),
        "queued": sum(item["status"] == "queued" for item in results),
        "external_delivery": False,
        "contract": contract,
        "evidence_authority": (places_ui.AUTHORITY if contract == places_ui.CONTRACT
                               else "consumer_maps_rank"),
        "capture_entrypoint": (
            "google_places_ui" if contract == places_ui.CONTRACT
            else maps_first.CAPTURE_ENTRYPOINT if contract == maps_first.CONTRACT
            else maps_first.LEGACY_CAPTURE_ENTRYPOINT
        ),
        "capacity_target": (places_ui.production_policy(settings)
                            if contract == places_ui.CONTRACT else None),
        "scale_authorized": scale_authorized,
        "results": results,
    }
    path = _append_only_path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    report["report_path"] = str(path.resolve())
    path.write_text(json.dumps(report, indent=2, sort_keys=True))
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-pilot")
    parser.add_argument("entity_ids", nargs="*")
    parser.add_argument("--settings")
    parser.add_argument("--out", default="out/pilot-report.json")
    parser.add_argument("--after-pilot-qa")
    parser.add_argument("--prefilter")
    parser.add_argument("--contract", choices=sorted(CONTRACTS),
                        default="no-site-low-rank-v1")
    parser.add_argument("--skip-model-qa", action="store_true")
    parser.add_argument("--headful", action="store_true",
                        help="show Chromium so a consent or CAPTCHA can be handled")
    args = parser.parse_args(argv)
    settings = config.load_settings(args.settings)
    relevance = args.contract == places_ui.CONTRACT
    maps_direct = args.contract == maps_first.CONTRACT
    approval_path = str(
        Path(settings["paths"]["state_dir"]) / "google-places-video-approval.json"
    )
    if args.after_pilot_qa:
        report = run_shadow_batch(
            args.entity_ids, settings, args.out,
            approved_pilot_qa=args.after_pilot_qa,
            run_model_qa=not args.skip_model_qa,
            headless=not args.headful,
            circuit_path=(None if relevance else str(
                Path(settings["paths"]["state_dir"]) / (
                    "google-maps-direct-capture-circuit.json" if maps_direct
                    else "google-capture-circuit.json"
                )
            )),
            attempts_path=(None if relevance else str(
                Path(settings["paths"]["state_dir"]) / (
                    "capture-attempts-maps-direct.jsonl" if maps_direct
                    else "capture-attempts.jsonl"
                )
            )),
            lock_path=str(Path(settings["paths"]["state_dir"]) / (
                "places-ui-shadow.lock" if relevance else
                "google-maps-direct.lock" if maps_direct else "google-capture.lock"
            )),
            budget=capture_budget(settings),
            contract=args.contract,
            approval_path=approval_path,
            maps_health_path=(str(Path(settings["paths"]["state_dir"]) /
                                  "maps-direct-health.json") if maps_direct else None),
        )
    else:
        report = run_pilot(
            args.entity_ids, settings, args.out,
            run_model_qa=not args.skip_model_qa,
            headless=not args.headful,
            prefilter_path=args.prefilter,
            circuit_path=None if relevance else str(
                Path(settings["paths"]["state_dir"]) / (
                    "google-maps-direct-capture-circuit.json" if maps_direct
                    else "google-capture-circuit.json"
                )
            ),
            attempts_path=(None if relevance else str(
                Path(settings["paths"]["state_dir"]) / (
                    "capture-attempts-maps-direct.jsonl" if maps_direct
                    else "capture-attempts.jsonl"
                )
            )),
            lock_path=str(Path(settings["paths"]["state_dir"]) / (
                "places-ui-pilot.lock" if relevance else
                "google-maps-direct.lock" if maps_direct else "google-capture.lock"
            )),
            budget=capture_budget(settings),
            contract=args.contract,
            approval_path=approval_path,
            maps_health_path=(str(Path(settings["paths"]["state_dir"]) /
                                  "maps-direct-health.json") if maps_direct else None),
        )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
