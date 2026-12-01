"""Official Places UI relevance lane stays separate, attributed, and fail-closed."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from auditreel import capture_browser
from auditreel.evidence import (
    EvidenceAuthority,
    EvidenceBlockedError,
    build_evidence_bundle,
    qualify_hero_prospect,
)
from auditreel.contracts import AuditCandidate, qualify_candidate
from auditreel.issues import build_customer_narrative, select_issues, validate_claims
from auditreel.manifest import build_video_manifest, validate_manifest
from auditreel.pilot import run_pilot
from auditreel.performance_trace import PerformanceEvent, PerformanceTrace, validate_trace
from auditreel.places_ui import (
    APPROVAL_SCHEMA,
    CONTRACT,
    PlacesUIBlocked,
    build_places_ui_html,
    evidence_payload,
    is_forbidden_consumer_request,
    production_policy,
    require_passing_health,
    require_video_approval,
    resolve_ui_key,
)


def _approval(path, *, expires_at=None):
    value = {
        "schema": APPROVAL_SCHEMA,
        "provider": "google_maps_platform",
        "decision": "approved",
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "approved_scopes": [
            "video_creation", "narration_tts", "transient_retention", "cold_outreach",
        ],
        "evidence_url": "https://support.google.example/case/123",
    }
    if expires_at:
        value["expires_at"] = expires_at
    path.write_text(json.dumps(value))
    return value


def _snapshot():
    def result(place_id, name, reviews, *, above, website=None, y=170):
        return {
            "place_id": place_id,
            "name": name,
            "address": "Corpus Christi, TX, USA",
            "phone": "(361) 555-0100",
            "rating": 4.6,
            "review_count": reviews,
            "website_uri": website,
            "above_fold": above,
            "bbox": {"x": 36, "y": y, "width": 670, "height": 150},
        }
    return {
        "status": "ready",
        "attribution_visible": True,
        "results": [
            result("competitor", "Corpus Signs", 200, above=True),
            result("peer-2", "Fast Signs", 42, above=True, y=330),
            result("peer-3", "Coastal Signs", 61, above=False, y=490),
            result("target", "Example Signs", 50, above=False, y=650),
        ],
        "details": {
            "place_id": "target",
            "website_control_visible": False,
            "observed_peer_controls": ["gmp-place-address", "gmp-place-rating"],
            "proof_bbox": {"x": 1160, "y": 240, "width": 620, "height": 310},
            "container_bbox": {"x": 1140, "y": 160, "width": 700, "height": 760},
        },
    }


def _bundle(tmp_path):
    approval_path = tmp_path / "approval.json"
    _approval(approval_path)
    approval = require_video_approval(approval_path)
    screenshot = tmp_path / "places-ui.png"
    screenshot.write_bytes(b"png")
    payload = evidence_payload(
        _snapshot(), query="sign company Corpus Christi TX",
        target_place_id="target",
        source_url="http://127.0.0.1:8123/?target_place_id=target",
        screenshot_path=screenshot, approval=approval,
    )
    return build_evidence_bundle(payload, "Example Signs")


def test_approval_requires_written_complete_unexpired_scope(tmp_path):
    with pytest.raises(PlacesUIBlocked, match="written Google"):
        require_video_approval(tmp_path / "missing.json")

    incomplete = tmp_path / "incomplete.json"
    value = _approval(incomplete)
    value["approved_scopes"].remove("narration_tts")
    incomplete.write_text(json.dumps(value))
    with pytest.raises(PlacesUIBlocked, match="missing scopes"):
        require_video_approval(incomplete)

    expired = tmp_path / "expired.json"
    _approval(expired, expires_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())
    with pytest.raises(PlacesUIBlocked, match="expired"):
        require_video_approval(expired)

    valid = tmp_path / "valid.json"
    _approval(valid)
    assert require_video_approval(valid)["approval_path"] == str(valid.resolve())


def test_ui_key_never_falls_back_to_server_places_key(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("GOOGLE_PLACES_API_KEY=server-only\n")
    assert resolve_ui_key(env={}, dotenv_path=dotenv) is None
    dotenv.write_text("GOOGLE_PLACES_UI_API_KEY=browser-key\n")
    assert resolve_ui_key(env={}, dotenv_path=dotenv) == "browser-key"


def test_initial_capacity_is_bounded_and_delivery_disabled():
    assert production_policy({"google_places_ui": {
        "render_workers": 2, "approved_outputs_per_day": 50,
        "external_delivery": False,
    }}) == {
        "render_workers": 2, "approved_outputs_per_day": 50,
        "external_delivery": False,
    }
    with pytest.raises(ValueError, match="two render workers"):
        production_policy({"google_places_ui": {"render_workers": 3}})


def test_controlled_page_uses_official_components_without_consumer_google_urls():
    markup = build_places_ui_html("browser-key")
    assert "gmp-place-search" in markup
    assert "gmp-place-text-search-request" in markup
    assert "gmp-place-details" in markup
    assert "gmp-place-website" in markup
    assert "gmp-place-attribution" in markup
    assert "https://maps.googleapis.com/maps/api/js" in markup
    assert "google.com/search" not in markup
    assert "google.com/maps" not in markup
    assert "/sorry/" not in markup


@pytest.mark.parametrize("url", [
    "https://www.google.com/search?q=signs",
    "https://www.google.com/maps/search/signs",
    "https://www.google.com/sorry/index",
])
def test_consumer_google_requests_are_rejected(url):
    assert is_forbidden_consumer_request(url) is True
    assert is_forbidden_consumer_request(
        "https://maps.googleapis.com/maps/api/js?key=redacted"
    ) is False


def test_places_ui_evidence_has_distinct_authority_dual_website_proof_and_expiry(tmp_path):
    bundle = _bundle(tmp_path)
    assert bundle.authority == EvidenceAuthority.PLACES_UI_RELEVANCE
    assert bundle.position_semantics == "standardized_google_places_relevance"
    assert bundle.target.place_id == "target"
    assert bundle.target.website_uri_present is False
    assert bundle.target.website_control_visible is False
    assert bundle.attribution_visible is True
    assert qualify_hero_prospect(bundle).eligible is True


def test_places_ui_evidence_blocks_missing_attribution_or_dual_proof(tmp_path):
    approval_path = tmp_path / "approval.json"
    _approval(approval_path)
    screenshot = tmp_path / "capture.png"
    screenshot.write_bytes(b"png")
    payload = evidence_payload(
        _snapshot(), query="sign company Corpus Christi TX", target_place_id="target",
        source_url="http://127.0.0.1:8123/", screenshot_path=screenshot,
        approval=require_video_approval(approval_path),
    )
    with pytest.raises(EvidenceBlockedError, match="attribution"):
        build_evidence_bundle({**payload, "attribution_visible": False}, "Example Signs")
    payload["results"][-1]["website_control_visible"] = True
    with pytest.raises(EvidenceBlockedError, match="absent websiteUri"):
        build_evidence_bundle(payload, "Example Signs")
    payload["results"][-1]["website_control_visible"] = False
    payload["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    with pytest.raises(EvidenceBlockedError, match="expired"):
        build_evidence_bundle(payload, "Example Signs")


def test_health_canary_is_hash_bound_query_bound_and_fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(
        capture_browser, "require_runtime",
        lambda *args: capture_browser.BrowserRuntime(
            provider=capture_browser.PROVIDER,
            wrapper_version=capture_browser.WRAPPER_VERSION,
            browser_channel=capture_browser.BUNDLED_CHANNEL,
            browser_version="149.0.7827.55", tier="bundled",
            platform="darwin-arm64", binary_path="/tmp/chromium",
            binary_sha256="a" * 64, profile_kind="places_ui",
            signed_out_required=False, humanize=False,
        ),
    )
    screenshot = tmp_path / "health.png"
    screenshot.write_bytes(b"health")
    import hashlib
    report = tmp_path / "health.json"
    report.write_text(json.dumps({
        "schema": "auditreel.places-ui-health/v2", "status": "passed",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "query": "sign company Corpus Christi TX", "target_place_id": "target",
        "forbidden_requests": [], "screenshot": str(screenshot),
        "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
        "capture_browser": {
            "schema": capture_browser.RUNTIME_SCHEMA,
            "provider": capture_browser.PROVIDER,
            "wrapper_version": capture_browser.WRAPPER_VERSION,
            "browser_channel": capture_browser.BUNDLED_CHANNEL,
            "browser_version": "149.0.7827.55",
            "binary_sha256": "a" * 64,
            "signed_out_required": False,
        },
    }))
    assert require_passing_health(
        report, query="sign company Corpus Christi TX", target_place_id="target"
    )["status"] == "passed"
    with pytest.raises(PlacesUIBlocked, match="mismatched"):
        require_passing_health(report, query="different query", target_place_id="target")

    value = json.loads(report.read_text())
    value["capture_browser"]["provider"] = "chrome"
    report.write_text(json.dumps(value))
    with pytest.raises(PlacesUIBlocked, match="mismatched"):
        require_passing_health(
            report, query="sign company Corpus Christi TX", target_place_id="target"
        )


def test_relevance_narration_is_precise_and_never_claims_consumer_maps_rank(tmp_path):
    bundle = _bundle(tmp_path)
    narrative = build_customer_narrative(
        bundle, select_issues(bundle), "https://auditreel.example",
        contract=CONTRACT,
    )
    text = " ".join(beat.spoken_text for beat in narrative)
    assert "result position 4 in this standardized Google Places search" in text
    assert "signed out" not in text
    assert "opened Maps" not in text
    assert "your Google Maps rank" not in text
    assert validate_claims(narrative, bundle) == []

    alignments = {}
    seconds_per_character = 54 / sum(len(beat.spoken_text) for beat in narrative)
    for beat in narrative:
        chars = list(beat.spoken_text)
        alignments[beat.key] = {
            "characters": chars,
            "character_start_times_seconds": [
                index * seconds_per_character for index in range(len(chars))
            ],
            "character_end_times_seconds": [
                (index + 1) * seconds_per_character for index in range(len(chars))
            ],
        }
    video = build_video_manifest(
        bundle, narrative, alignments, voice={}, template_version=CONTRACT,
    )
    assert video.template_version == CONTRACT
    assert video.creative_variant == "places_ui_relevance"
    assert validate_manifest(video) == []


def test_relevance_pilot_documents_missing_approval_without_runner_or_consumer_attempt(tmp_path):
    calls = []
    report = run_pilot(
        ["soto"], {"paths": {"state_dir": str(tmp_path)}},
        str(tmp_path / "pilot.json"), contract=CONTRACT,
        runner=lambda *args, **kwargs: calls.append((args, kwargs)),
        circuit_path=str(tmp_path / "consumer-circuit.json"),
        attempts_path=str(tmp_path / "consumer-attempts.jsonl"),
        approval_path=str(tmp_path / "missing-approval.json"),
    )
    assert calls == []
    assert report["completed"] == 0 and report["blocked"] == 1
    assert report["results"][0]["reason_code"] == "google_terms_approval_missing"
    assert report["contract"] == CONTRACT
    assert not (tmp_path / "consumer-attempts.jsonl").exists()


def test_contract_and_authority_cannot_be_crossed(tmp_path):
    bundle = _bundle(tmp_path)
    with pytest.raises(ValueError, match="do not match"):
        build_customer_narrative(
            bundle, select_issues(bundle), "https://auditreel.example",
            contract="no-site-low-rank-v1",
        )


def test_candidate_contract_records_and_enforces_authority():
    candidate = AuditCandidate(
        entity_id="soto", name="Example Signs", place_id="target",
        query="sign company Corpus Christi TX", city="Corpus Christi", state_code="TX",
        state_name="Texas", county_name="Nueces County", phone="3615550100",
        formatted_address="Corpus Christi, Texas", profile_url="http://127.0.0.1:8123/",
        target_rank=4, above_fold_count=2, rating=4.6, review_count=50,
        competitor_name="Corpus Signs", competitor_rank=1, competitor_review_count=200,
        competitor_sponsored=False, website_state="missing_link",
        decision_maker_source="https://registry.example/soto",
        contract=CONTRACT, evidence_authority="consumer_maps_rank",
    )
    assert "contract_evidence_authority_mismatch" in qualify_candidate(candidate).reasons


def test_trace_allows_only_the_exact_controlled_loopback_origin():
    action = type("Action", (), {
        "action_id": "zoom-1", "action_type": "zoom", "target_role": "rank",
        "expected_text": "4", "start_seconds": 1.0,
    })()
    event = PerformanceEvent(
        action_id="zoom-1", timestamp_seconds=1.0,
        url="http://127.0.0.1:8123/?q=signs", expected_text="4",
        observed_text="Result position 4", target_role="rank", selector="[data-card]",
        bbox={"x": 20, "y": 180, "width": 500, "height": 120},
        container_bbox={"x": 20, "y": 180, "width": 500, "height": 120},
        scroll_x=0, scroll_y=0, screenshot_sha256="a" * 64,
    )
    trace = PerformanceTrace(events=(event,), controlled_origin="http://127.0.0.1:8123")
    assert validate_trace(trace, [action]) == []
    wrong = PerformanceTrace(
        events=({**event.to_dict(), "url": "http://127.0.0.1:9999/"},),
        controlled_origin="http://127.0.0.1:8123",
    )
    assert any("unapproved source" in error for error in validate_trace(wrong, [action]))
