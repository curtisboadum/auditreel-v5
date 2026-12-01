"""CAPTCHA-free Google Places UI Kit evidence and compliance gates.

This module never drives consumer Google Search or Maps pages. It serves a
short-lived local application containing Google's own Place Search and Place
Details components. Production scripting and TTS remain blocked until an
operator supplies written Google Maps Platform approval covering this use case.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlparse

from auditreel import capture_browser, config, recorder
from auditreel.evidence import BoundingBox, EvidenceBlockedError, build_evidence_bundle
from auditreel.performance_trace import PerformanceEvent, PerformanceTrace
from auditreel.tts import _dotenv_values


CONTRACT = "google-places-relevance-v1"
AUTHORITY = "places_ui_relevance"
APPROVAL_SCHEMA = "auditreel.google-places-video-approval/v1"
HEALTH_SCHEMA = "auditreel.places-ui-health/v2"
REQUIRED_APPROVAL_SCOPES = frozenset({
    "video_creation",
    "narration_tts",
    "transient_retention",
    "cold_outreach",
})
FORBIDDEN_CONSUMER_PATHS = ("/search", "/maps", "/sorry/")


class PlacesUIBlocked(RuntimeError):
    """The official UI lane cannot proceed without inventing or weakening proof."""

    def __init__(self, message: str, *, reason_code: str,
                 evidence_path: str | None = None):
        super().__init__(message)
        self.reason_code = reason_code
        self.evidence_path = evidence_path


def _parse_time(value: object) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise PlacesUIBlocked(
            "Google approval contains an invalid timestamp",
            reason_code="google_terms_approval_invalid",
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def require_video_approval(path: str | Path) -> dict:
    """Require written approval for video, TTS, retention, and outreach use."""
    source = Path(path)
    if not source.is_file():
        raise PlacesUIBlocked(
            "written Google Maps Platform approval is required before Places UI video or TTS",
            reason_code="google_terms_approval_missing",
            evidence_path=str(source.resolve()),
        )
    try:
        value = json.loads(source.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise PlacesUIBlocked(
            "Google approval evidence is unreadable",
            reason_code="google_terms_approval_invalid",
            evidence_path=str(source.resolve()),
        ) from exc
    scopes = set(value.get("approved_scopes") or ())
    evidence_url = str(value.get("evidence_url") or "")
    missing = sorted(REQUIRED_APPROVAL_SCOPES - scopes)
    if (value.get("schema") != APPROVAL_SCHEMA
            or value.get("provider") != "google_maps_platform"
            or value.get("decision") != "approved"
            or not evidence_url.startswith("https://")
            or missing):
        detail = f"; missing scopes: {', '.join(missing)}" if missing else ""
        raise PlacesUIBlocked(
            "Google approval evidence does not cover the complete production use case" + detail,
            reason_code="google_terms_approval_invalid",
            evidence_path=str(source.resolve()),
        )
    _parse_time(value.get("approved_at"))
    if value.get("expires_at") and datetime.now(timezone.utc) >= _parse_time(value["expires_at"]):
        raise PlacesUIBlocked(
            "Google approval evidence has expired",
            reason_code="google_terms_approval_expired",
            evidence_path=str(source.resolve()),
        )
    return {**value, "approval_path": str(source.resolve())}


def resolve_ui_key(*, env=None, dotenv_path: str | Path = ".env") -> str | None:
    """Resolve only the browser-restricted UI key; never reuse the server key."""
    env = os.environ if env is None else env
    if env.get("GOOGLE_PLACES_UI_API_KEY"):
        return env["GOOGLE_PLACES_UI_API_KEY"]
    return _dotenv_values(dotenv_path).get("GOOGLE_PLACES_UI_API_KEY")


def production_policy(settings: dict) -> dict:
    """Return the bounded initial scale target; this never authorizes delivery."""
    values = settings.get("google_places_ui", {})
    policy = {
        "render_workers": int(values.get("render_workers", 2)),
        "approved_outputs_per_day": int(values.get("approved_outputs_per_day", 50)),
        "external_delivery": bool(values.get("external_delivery", False)),
    }
    if not 1 <= policy["render_workers"] <= 2:
        raise ValueError("Places UI initial rollout permits one or two render workers")
    if not 1 <= policy["approved_outputs_per_day"] <= 50:
        raise ValueError("Places UI initial rollout is capped at 50 approved outputs per day")
    if policy["external_delivery"]:
        raise ValueError("Places UI rollout cannot enable external delivery")
    return policy


def is_forbidden_consumer_request(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").casefold()
    path = parsed.path.casefold()
    if "/sorry/" in path:
        return True
    return host in {"google.com", "www.google.com"} and any(
        path == prefix or path.startswith(prefix + "/") for prefix in FORBIDDEN_CONSUMER_PATHS[:2]
    )


def build_places_ui_html(api_key: str) -> str:
    """Return an ephemeral controlled page containing only official UI Kit content."""
    safe_key = html.escape(api_key, quote=True)
    return rf"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>AuditReel — Standardized Google Places Search</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; width: 100vw; height: 100vh; overflow: hidden; color: #172033;
      background: #f5f7fb; font: 18px/1.4 Inter, Arial, sans-serif; }}
    header {{ height: 132px; padding: 24px 32px 18px; background: #fff;
      border-bottom: 1px solid #d9deea; }}
    h1 {{ margin: 0 0 12px; font-size: 23px; }}
    .controls {{ display: flex; gap: 12px; }}
    #query {{ flex: 1; min-height: 48px; padding: 0 16px; font: inherit;
      border: 2px solid #6b7280; border-radius: 10px; }}
    #search {{ min-width: 152px; border: 0; border-radius: 10px; color: #fff;
      background: #1a5fd0; font: 700 17px/1 Inter, Arial, sans-serif; }}
    main {{ display: grid; grid-template-columns: 58% 42%; height: calc(100vh - 132px); }}
    .results, .details {{ min-width: 0; padding: 22px; overflow: hidden; }}
    .results {{ background: #fff; border-right: 1px solid #d9deea; }}
    .details {{ background: #f5f7fb; }}
    gmp-place-search, gmp-place-details {{ display: block; width: 100%; height: 100%;
      overflow: auto; color-scheme: light; }}
    #status {{ position: fixed; left: -10000px; top: -10000px; }}
  </style>
  <script>
    window.__auditreel = {{status: 'loading', results: [], details: null, error: null}};
    const norm = value => String(value || '').toLowerCase().replaceAll('&', ' and ')
      .replace(/[^a-z0-9]+/g, ' ').trim();
    const visibleBox = element => {{
      if (!element) return null;
      const rect = element.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0 || rect.bottom <= 0 || rect.top >= innerHeight) return null;
      return {{x: rect.x, y: rect.y, width: rect.width, height: rect.height}};
    }};
    const deepElements = root => {{
      const values = [];
      for (const element of root.querySelectorAll('*')) {{
        values.push(element);
        if (element.shadowRoot) values.push(...deepElements(element.shadowRoot));
      }}
      return values;
    }};
    const smallestTextMatch = text => deepElements(document)
      .map(element => [element, visibleBox(element), norm(element.innerText || element.textContent || element.getAttribute('aria-label'))])
      .filter(([, box, value]) => box && value.includes(norm(text)))
      .sort((left, right) => left[1].width * left[1].height - right[1].width * right[1].height)[0];
    const attributionVisible = () => deepElements(document).some(element => {{
      const marker = `${{element.innerText || element.textContent || ''}} ${{element.getAttribute('aria-label') || ''}} ${{element.getAttribute('src') || ''}}`;
      return visibleBox(element) && (/google maps/i.test(marker) || /maps\.gstatic\.com/i.test(marker));
    }});
    async function collectResults() {{
      const search = document.querySelector('gmp-place-search');
      const searchBox = visibleBox(search);
      const results = [];
      for (let index = 0; index < search.places.length; index += 1) {{
        const place = search.places[index];
        await place.fetchFields({{fields: ['id','displayName','formattedAddress','nationalPhoneNumber','rating','userRatingCount','websiteURI']}});
        const match = smallestTextMatch(place.displayName || '');
        const box = match?.[1] || null;
        results.push({{
          place_id: place.id, name: place.displayName, address: place.formattedAddress,
          phone: place.nationalPhoneNumber || null, rating: place.rating ?? null,
          review_count: place.userRatingCount ?? null, website_uri: place.websiteURI || null,
          bbox: box, above_fold: Boolean(box && searchBox && box.top >= searchBox.top && box.bottom <= searchBox.bottom),
        }});
      }}
      return results;
    }}
    async function showDetails(placeId) {{
      const request = document.querySelector('gmp-place-details-place-request');
      request.place = placeId;
      await new Promise(resolve => setTimeout(resolve, 1400));
      const website = document.querySelector('gmp-place-website');
      const peerElements = ['gmp-place-address','gmp-place-rating','gmp-place-phone-number']
        .map(tag => document.querySelector(tag)).filter(element => visibleBox(element));
      const peerBoxes = peerElements.map(element => visibleBox(element));
      const proofBox = peerBoxes.length ? {{
        x: Math.min(...peerBoxes.map(box => box.x)), y: Math.min(...peerBoxes.map(box => box.y)),
        width: Math.max(...peerBoxes.map(box => box.x + box.width)) - Math.min(...peerBoxes.map(box => box.x)),
        height: Math.max(...peerBoxes.map(box => box.y + box.height)) - Math.min(...peerBoxes.map(box => box.y)),
      }} : null;
      return {{
        place_id: placeId,
        website_control_visible: Boolean(visibleBox(website)),
        observed_peer_controls: peerElements.map(element => element.tagName.toLowerCase()),
        proof_bbox: proofBox,
        container_bbox: visibleBox(document.querySelector('gmp-place-details')),
      }};
    }}
    async function searchPlaces() {{
      try {{
        window.__auditreel = {{status: 'searching', results: [], details: null, error: null}};
        const query = document.querySelector('#query').value.trim();
        if (!query) throw new Error('query is required');
        const request = document.querySelector('gmp-place-text-search-request');
        request.rankPreference = 'RELEVANCE';
        request.textQuery = query;
      }} catch (error) {{
        window.__auditreel = {{status: 'error', results: [], details: null, error: String(error)}};
      }}
    }}
    window.initAuditReel = async function() {{
      try {{
        await google.maps.importLibrary('places');
        const search = document.querySelector('gmp-place-search');
        search.addEventListener('gmp-load', async () => {{
          try {{
            const results = await collectResults();
            const targetId = new URLSearchParams(location.search).get('target_place_id');
            const details = targetId && results.some(item => item.place_id === targetId)
              ? await showDetails(targetId) : null;
            window.__auditreel = {{
              status: 'ready', results, details, error: null,
              attribution_visible: attributionVisible(),
              query: document.querySelector('#query').value.trim(),
            }};
          }} catch (error) {{
            window.__auditreel = {{status: 'error', results: [], details: null, error: String(error)}};
          }}
        }});
        document.querySelector('#search').addEventListener('click', searchPlaces);
        document.querySelector('#query').addEventListener('keydown', event => {{
          if (event.key === 'Enter') searchPlaces();
        }});
        window.__auditreel.status = 'idle';
        window.__auditreelFind = text => {{
          const match = smallestTextMatch(text);
          return match ? {{text: match[2], bbox: match[1]}} : null;
        }};
        window.__auditreelFindCard = (name, expected) => {{
          const match = deepElements(document)
            .map(element => [element, visibleBox(element), norm(element.innerText || element.textContent || element.getAttribute('aria-label'))])
            .filter(([, box, value]) => box && value.includes(norm(name)) && value.includes(norm(expected)))
            .sort((left, right) => left[1].width * left[1].height - right[1].width * right[1].height)[0];
          return match ? {{text: match[2], bbox: match[1]}} : null;
        }};
        window.__auditreelScrollTo = text => {{
          const match = smallestTextMatch(text);
          if (!match) return false;
          match[0].scrollIntoView({{block: 'center', behavior: 'smooth'}});
          return true;
        }};
        window.__auditreelShowDetails = showDetails;
      }} catch (error) {{
        window.__auditreel = {{status: 'error', results: [], details: null, error: String(error)}};
      }}
    }};
  </script>
  <script async src="https://maps.googleapis.com/maps/api/js?key={safe_key}&loading=async&v=weekly&libraries=places&language=en&region=US&callback=initAuditReel"></script>
</head>
<body>
  <header>
    <h1>Standardized Google Places relevance search</h1>
    <div class="controls"><input id="query" aria-label="Exact Places query"><button id="search">Search Places</button></div>
  </header>
  <main>
    <section class="results" aria-label="Official Place Search results">
      <gmp-place-search selectable>
        <gmp-place-all-content></gmp-place-all-content>
        <gmp-place-text-search-request max-result-count="20"></gmp-place-text-search-request>
      </gmp-place-search>
    </section>
    <section class="details" aria-label="Official Place Details">
      <gmp-place-details>
        <gmp-place-details-place-request></gmp-place-details-place-request>
        <gmp-place-content-config>
          <gmp-place-address></gmp-place-address><gmp-place-rating></gmp-place-rating>
          <gmp-place-phone-number></gmp-place-phone-number><gmp-place-website></gmp-place-website>
          <gmp-place-attribution light-scheme-color="gray" dark-scheme-color="white"></gmp-place-attribution>
        </gmp-place-content-config>
      </gmp-place-details>
    </section>
  </main>
  <div id="status" aria-live="polite"></div>
</body>
</html>"""


@contextmanager
def serve_places_ui(api_key: str):
    body = build_places_ui_html(api_key).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - stdlib handler contract
            if urlparse(self.path).path not in {"/", "/index.html"}:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def evidence_payload(snapshot: dict, *, query: str, target_place_id: str,
                     source_url: str, screenshot_path: str | Path,
                     approval: dict, ttl_hours: int = 24) -> dict:
    """Convert a fresh UI Kit snapshot into strict v3 evidence input."""
    results = list(snapshot.get("results") or ())
    target = next((item for item in results if item.get("place_id") == target_place_id), None)
    if target is None:
        raise PlacesUIBlocked(
            "target Place ID is absent from the fresh UI Kit result list",
            reason_code="places_ui_target_missing",
        )
    details = dict(snapshot.get("details") or {})
    if details.get("place_id") != target_place_id:
        raise PlacesUIBlocked(
            "fresh Place Details did not bind to the target Place ID",
            reason_code="places_ui_identity_drift",
        )
    if target.get("website_uri") or details.get("website_control_visible") is not False:
        raise PlacesUIBlocked(
            "missing Website lacks dual API and rendered-control proof",
            reason_code="places_ui_website_proof_missing",
        )
    if not details.get("proof_bbox"):
        raise PlacesUIBlocked(
            "Place Details peer-control geometry is unavailable for negative Website proof",
            reason_code="places_ui_geometry_missing",
        )
    if snapshot.get("attribution_visible") is not True:
        raise PlacesUIBlocked(
            "Google Maps attribution is not visibly verifiable",
            reason_code="places_ui_attribution_missing",
        )
    if any(not item.get("bbox") for item in results):
        raise PlacesUIBlocked(
            "UI Kit result card geometry is inaccessible; overlays cannot be proven",
            reason_code="places_ui_geometry_missing",
        )
    eligible_competitors = [
        item for item in results[:results.index(target)]
        if item.get("review_count") is not None
        and int(item["review_count"]) - int(target.get("review_count") or 0) >= 50
        and int(item["review_count"]) >= 2 * int(target.get("review_count") or 0)
    ]
    if not eligible_competitors:
        raise PlacesUIBlocked(
            "no qualifying organic relevance result appears above the target",
            reason_code="review_gap_unqualified",
        )
    competitor = eligible_competitors[0]
    captured = datetime.now(timezone.utc)
    controlled_origin = f"{urlparse(source_url).scheme}://{urlparse(source_url).netloc}"
    serialized = []
    for rank, item in enumerate(results, 1):
        serialized.append({
            "name": item.get("name"), "rank": rank, "rating": item.get("rating"),
            "review_count": item.get("review_count"), "above_fold": bool(item.get("above_fold")),
            "profile_url": f"{controlled_origin}/?target_place_id={item.get('place_id')}",
            "website_state": ("linked" if item.get("website_uri") else "missing_link"),
            "website_url": item.get("website_uri"), "sponsored": False,
            "place_id": item.get("place_id"), "phone": item.get("phone"),
            "address": item.get("address"), "bbox": item.get("bbox"),
            "website_uri_present": bool(item.get("website_uri")),
            "website_control_visible": (
                False if item.get("place_id") == target_place_id else None
            ),
            "fact_boxes": ({
                "website_state": details["proof_bbox"],
                "website_uri_present": details["proof_bbox"],
                "website_control_visible": details["proof_bbox"],
            } if item.get("place_id") == target_place_id else {}),
        })
    return {
        "authority": AUTHORITY,
        "position_semantics": "standardized_google_places_relevance",
        "query_parameters": {
            "text_query": query, "rank_preference": "RELEVANCE",
            "language_code": "en", "region_code": "US", "max_result_count": 20,
        },
        "query": query, "captured_at": captured.isoformat(),
        "expires_at": (captured + timedelta(hours=ttl_hours)).isoformat(),
        "source_url": source_url, "controlled_origin": controlled_origin,
        "signed_out": False, "attribution_visible": True,
        "competitor_name": competitor.get("name"), "results": serialized,
        "screenshots": [
            {"evidence_id": "search.screenshot", "path": str(screenshot_path),
             "source_url": source_url},
            {"evidence_id": "target.profile_screenshot", "path": str(screenshot_path),
             "source_url": source_url},
        ],
        "source_rights": {
            "lead_source": "licensed_registry", "visual_capture": "attributed_one_off",
            "bulk_maps_extraction": False, "provider_terms_confirmed": True,
            "approval_evidence": approval["approval_path"],
        },
    }


def require_passing_health(path: str | Path, *, query: str,
                           target_place_id: str) -> dict:
    source = Path(path)
    if not source.is_file():
        raise PlacesUIBlocked(
            "a passing live Places UI health canary is required",
            reason_code="places_ui_health_canary_required",
            evidence_path=str(source.resolve()),
        )
    try:
        value = json.loads(source.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise PlacesUIBlocked(
            "Places UI health evidence is unreadable",
            reason_code="places_ui_health_canary_invalid",
            evidence_path=str(source.resolve()),
        ) from exc
    screenshot = Path(str(value.get("screenshot") or ""))
    expected_hash = str(value.get("screenshot_sha256") or "")
    if (value.get("schema") != HEALTH_SCHEMA or value.get("status") != "passed"
            or value.get("query") != query
            or value.get("target_place_id") != target_place_id
            or value.get("forbidden_requests")
            or not capture_browser.runtime_metadata_is_current(
                value.get("capture_browser"), channel=capture_browser.BUNDLED_CHANNEL,
                signed_out_required=False, compare_installed=True,
            )
            or not screenshot.is_file()
            or hashlib.sha256(screenshot.read_bytes()).hexdigest() != expected_hash):
        raise PlacesUIBlocked(
            "Places UI health canary is missing, stale, mismatched, or failed",
            reason_code="places_ui_health_canary_invalid",
            evidence_path=str(source.resolve()),
        )
    created = _parse_time(value.get("created_at"))
    if datetime.now(timezone.utc) - created > timedelta(hours=24):
        raise PlacesUIBlocked(
            "Places UI health canary has expired",
            reason_code="places_ui_health_canary_expired",
            evidence_path=str(source.resolve()),
        )
    return value


def capture_live_evidence(lead, out_dir: str | Path, *, prefilter_candidate: dict,
                          session, origin: str, approval: dict,
                          ttl_hours: int = 24):
    """Capture one fresh official UI Kit query and bind it to registry identity."""
    from auditreel import preflight

    preflight.validate_prefilter_identity(lead, prefilter_candidate)
    query = str(prefilter_candidate.get("query") or "").strip()
    target_place_id = str(prefilter_candidate.get("place_id") or "")
    if not query or not target_place_id:
        raise EvidenceBlockedError("Places UI capture requires query and target Place ID")
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    screenshot = root / "places-ui-search.png"
    requested: list[str] = []
    page = session.context.new_page()
    page.on("request", lambda request: requested.append(request.url))
    source_url = origin + "/?" + urlencode({"target_place_id": target_place_id})
    try:
        page.goto(source_url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_function("window.__auditreel && window.__auditreel.status === 'idle'",
                               timeout=45000)
        page.locator("#query").fill(query)
        page.locator("#search").click()
        page.wait_for_function("['ready','error'].includes(window.__auditreel.status)",
                               timeout=60000)
        snapshot = page.evaluate("window.__auditreel")
        page.screenshot(path=str(screenshot))
    finally:
        page.close()
    forbidden = [url for url in requested if is_forbidden_consumer_request(url)]
    if forbidden:
        raise PlacesUIBlocked(
            "controlled Places UI capture attempted a forbidden consumer Google request",
            reason_code="places_ui_forbidden_request",
        )
    if snapshot.get("status") != "ready":
        raise PlacesUIBlocked(
            f"Places UI capture failed: {snapshot.get('error') or 'unknown UI error'}",
            reason_code="places_ui_capture_failed",
        )
    raw_target = next((item for item in snapshot.get("results") or ()
                       if item.get("place_id") == target_place_id), None)
    if raw_target is None:
        raise PlacesUIBlocked(
            "target Place ID disappeared from the fresh UI Kit results",
            reason_code="places_ui_target_missing",
        )
    preflight.validate_live_target_identity(raw_target, prefilter_candidate)
    payload = evidence_payload(
        snapshot, query=query, target_place_id=target_place_id,
        source_url=source_url, screenshot_path=screenshot,
        approval=approval, ttl_hours=ttl_hours,
    )
    payload["decision_maker"] = {
        "name": getattr(lead, "decision_maker", None),
        "role": "Owner or general manager",
        "confidence": 0,
        "source_url": getattr(lead, "source_url", None),
    }
    payload_path = root / "capture-payload.json"
    payload_path.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return build_evidence_bundle(payload, lead.name)


def _validate_fresh_snapshot(bundle, snapshot: dict) -> None:
    results = list(snapshot.get("results") or ())
    target = next((item for item in results if item.get("place_id") == bundle.target.place_id), None)
    competitor = next((item for item in results
                       if item.get("place_id") == bundle.competitor.place_id), None)
    if target is None or competitor is None:
        raise PlacesUIBlocked(
            "target or competitor disappeared during recorded UI Kit revalidation",
            reason_code="places_ui_result_drift",
        )
    if (results.index(target) + 1 != bundle.target.rank
            or results.index(competitor) + 1 != bundle.competitor.rank
            or int(target.get("review_count") or 0) != int(bundle.target.review_count or 0)
            or int(competitor.get("review_count") or 0) != int(bundle.competitor.review_count or 0)
            or bool(target.get("website_uri"))):
        raise PlacesUIBlocked(
            "position, reviews, or Website state changed during recorded UI Kit revalidation",
            reason_code="places_ui_result_drift",
        )


def _runtime_ui_target(page, action, bundle) -> dict:
    if action.target_role == "query":
        value = page.locator("#query").evaluate("element => ({text: element.value, bbox: (() => { const r=element.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; })()})")
        return {**value, "selector": "#query", "target_type": "visible_element"}
    if action.target_role == "profile_actions":
        details = page.evaluate("window.__auditreel.details") or {}
        box = details.get("proof_bbox")
        if not box or details.get("website_control_visible") is not False:
            raise PlacesUIBlocked(
                "recorded Place Details cannot prove the missing Website control",
                reason_code="places_ui_website_proof_missing",
            )
        return {
            "text": " ".join(details.get("observed_peer_controls") or ()),
            "bbox": box, "selector": "gmp-place-details [peer-controls]",
            "target_type": "missing_control",
            "observed_controls": details.get("observed_peer_controls") or (),
            "expected_absent_control": "Website",
        }
    wanted = bundle.competitor.name if action.target_role.startswith("competitor") else bundle.target.name
    if action.target_role in {"above_fold_count"}:
        locator = page.locator("gmp-place-search")
        box = locator.bounding_box()
        return {
            "text": f"{bundle.above_fold_count} initial results", "bbox": box,
            "selector": "gmp-place-search", "target_type": "visible_element",
        }
    if "review_count" in action.target_role:
        observed = page.evaluate(
            "args => window.__auditreelFindCard(args.name, args.expected)",
            {"name": wanted, "expected": action.expected_text},
        )
    else:
        observed = page.evaluate("text => window.__auditreelFind(text)", wanted)
    if not observed or not observed.get("bbox"):
        raise PlacesUIBlocked(
            f"recorded UI Kit target is not visible: {wanted}",
            reason_code="places_ui_geometry_missing",
        )
    return {
        "text": observed.get("text") or wanted, "bbox": observed["bbox"],
        "selector": "gmp-place-search [result-card]", "target_type": "visible_element",
    }


def record_browser_performance(bundle, manifest, out_path: str | Path, *,
                               origin: str, session, trace_path: str | Path | None = None,
                               runner=subprocess.run) -> Path:
    """Record a fresh narration-timed UI Kit performance with runtime geometry."""
    from auditreel import browser_performance

    destination = Path(out_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    page = session.context.new_page()
    source_url = origin + "/?" + urlencode({"target_place_id": bundle.target.place_id})
    requested: list[str] = []
    page.on("request", lambda request: requested.append(request.url))
    trace_events: list[PerformanceEvent] = []
    trace_dir = destination.parent / "performance-trace-frames"
    trace_dir.mkdir(parents=True, exist_ok=True)
    raw_video = None
    try:
        page.goto(source_url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_function("window.__auditreel && window.__auditreel.status === 'idle'",
                               timeout=45000)
        started = time.monotonic()
        revalidated = False
        for action in sorted(manifest.actions, key=lambda item: item.start_seconds):
            browser_performance._wait_until(started, action.start_seconds, page)
            actual = time.monotonic() - started
            if action.action_type == "type":
                field = page.locator("#query")
                field.click()
                schedule = browser_performance.typing_schedule(bundle.query, action.value)
                for item in schedule["characters"]:
                    field.type(item["char"], delay=0)
                    page.wait_for_timeout(item["delay_ms"])
            elif action.action_type == "click" and action.value.get("destination") == "places_ui_results":
                page.locator("#search").click()
                page.wait_for_function("['ready','error'].includes(window.__auditreel.status)",
                                       timeout=60000)
                snapshot = page.evaluate("window.__auditreel")
                if snapshot.get("status") != "ready":
                    raise PlacesUIBlocked(
                        f"recorded UI Kit query failed: {snapshot.get('error')}",
                        reason_code="places_ui_capture_failed",
                    )
                _validate_fresh_snapshot(bundle, snapshot)
                revalidated = True
            elif action.action_type == "scroll":
                wanted = (bundle.competitor.name
                          if action.target_evidence_id == "competitor.rank" else bundle.target.name)
                found = page.evaluate("text => window.__auditreelScrollTo(text)", wanted)
                if not found:
                    raise PlacesUIBlocked(
                        f"recorded result disappeared: {wanted}",
                        reason_code="places_ui_result_drift",
                    )
                page.wait_for_timeout(int(action.settle_ms))
            elif action.action_type == "click" and action.value.get("destination") == "profile":
                details = page.evaluate(
                    "async id => await window.__auditreelShowDetails(id)", bundle.target.place_id
                )
                page.evaluate("details => { window.__auditreel.details = details; }", details)
            elif action.action_type == "move" and action.value.get("destination") == "search":
                page.locator("#query").focus()
            target = _runtime_ui_target(page, action, bundle)
            box = BoundingBox.from_value(target["bbox"])
            page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, steps=18)
            screenshot = trace_dir / f"{action.action_id}.png"
            page.screenshot(path=str(screenshot))
            trace_events.append(PerformanceEvent(
                action_id=action.action_id, timestamp_seconds=actual, url=page.url,
                expected_text=action.expected_text, observed_text=str(target["text"]),
                target_role=action.target_role, selector=str(target["selector"]), bbox=box,
                scroll_x=0, scroll_y=float(page.evaluate("scrollY")),
                screenshot_sha256=hashlib.sha256(screenshot.read_bytes()).hexdigest(),
                target_type=str(target["target_type"]), container_bbox=box,
                observed_controls=tuple(target.get("observed_controls") or ()),
                expected_absent_control=target.get("expected_absent_control"),
            ))
        if not revalidated:
            raise PlacesUIBlocked(
                "recorded performance never revalidated the official result list",
                reason_code="places_ui_revalidation_missing",
            )
        forbidden = [url for url in requested if is_forbidden_consumer_request(url)]
        if forbidden:
            raise PlacesUIBlocked(
                "recorded performance requested a forbidden consumer Google surface",
                reason_code="places_ui_forbidden_request",
            )
        browser_performance._wait_until(started, manifest.duration_seconds, page)
        video = page.video
        page.close()
        raw_video = Path(video.path())
    finally:
        if not page.is_closed():
            page.close()
    if raw_video is None or not raw_video.is_file():
        raise RuntimeError("Patchright did not produce a Places UI browser recording")
    process = runner([
        "ffmpeg", "-y", "-i", str(raw_video), "-an", "-r", "30",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(destination),
    ], capture_output=True, text=True, timeout=600)
    if process.returncode != 0:
        raise RuntimeError("Places UI browser video conversion failed: " + process.stderr[-1200:])
    capture_browser.write_runtime_manifest(
        destination.parent / "browser-runtime.json", session.runtime,
        recording_path=destination,
    )
    trace = PerformanceTrace(
        tuple(trace_events), controlled_origin=origin,
        verified_target_site=bundle.target.website_url,
    )
    trace.write(trace_path or destination.parent / "performance-trace.json")
    return destination


def _append_only(path: Path) -> Path:
    if not path.exists():
        return path
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return path.with_name(f"{path.stem}-{stamp}-{uuid.uuid4().hex[:8]}{path.suffix}")


def run_health(query: str, *, target_place_id: str | None = None,
               api_key: str | None = None, headless: bool = True,
               output_path: str | Path = "state/places-ui-health.json",
               user_data_dir: str | Path | None = None,
               browser_options: dict | None = None,
               session_factory=recorder.browser_session) -> dict:
    """Verify official UI authorization, attribution, results, and safe requests."""
    destination = _append_only(Path(output_path))
    destination.parent.mkdir(parents=True, exist_ok=True)
    key = api_key or resolve_ui_key()
    if not key:
        report = {
            "schema": HEALTH_SCHEMA,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "contract": CONTRACT,
            "query": query,
            "target_place_id": target_place_id,
            "status": "blocked",
            "reason_code": "places_ui_key_missing",
            "reason": (
                "GOOGLE_PLACES_UI_API_KEY is required and must be browser/referrer restricted; "
                "the server-side Places key is never reused"
            ),
            "checks": {
                "dedicated_browser_key_present": False,
                "consumer_google_requests_absent": True,
            },
            "forbidden_requests": [],
            "external_delivery": False,
            "report_path": str(destination.resolve()),
        }
        destination.write_text(json.dumps(report, indent=2, sort_keys=True))
        return report
    requested: list[str] = []
    console_errors: list[str] = []
    screenshot = destination.with_suffix(".png")
    with serve_places_ui(key) as origin, session_factory(
        headless=headless, user_data_dir=user_data_dir,
        **(browser_options or {}),
    ) as session:
        page = session.context.new_page()
        page.on("request", lambda request: requested.append(request.url))
        page.on("console", lambda message: console_errors.append(message.text)
                if message.type == "error" else None)
        try:
            suffix = f"?target_place_id={target_place_id}" if target_place_id else ""
            page.goto(origin + "/" + suffix, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_function("window.__auditreel && window.__auditreel.status === 'idle'",
                                   timeout=45000)
            page.locator("#query").fill(query)
            page.locator("#search").click()
            page.wait_for_function(
                "['ready','error'].includes(window.__auditreel.status)", timeout=60000,
            )
            snapshot = page.evaluate("window.__auditreel")
            page.screenshot(path=str(screenshot), full_page=False)
        finally:
            page.close()
        runtime = session.runtime
    forbidden = sorted({url for url in requested if is_forbidden_consumer_request(url)})
    console_errors = [message.replace(key, "[REDACTED]") for message in console_errors]
    if snapshot.get("error"):
        snapshot["error"] = str(snapshot["error"]).replace(key, "[REDACTED]")
    health_target = next((item for item in snapshot.get("results") or ()
                          if item.get("place_id") == target_place_id), None)
    checks = {
        "ui_loaded": snapshot.get("status") == "ready",
        "results_present": bool(snapshot.get("results")),
        "attribution_visible": snapshot.get("attribution_visible") is True,
        "target_present": (not target_place_id or any(
            item.get("place_id") == target_place_id for item in snapshot.get("results") or ()
        )),
        "details_loaded": (not target_place_id or (
            snapshot.get("details") or {}).get("place_id") == target_place_id),
        "negative_website_dual_proof": (not target_place_id or (
            health_target is not None and not health_target.get("website_uri")
            and (snapshot.get("details") or {}).get("website_control_visible") is False
            and bool((snapshot.get("details") or {}).get("proof_bbox"))
        )),
        "card_geometry_available": bool(snapshot.get("results")) and all(
            item.get("bbox") for item in snapshot.get("results") or ()
        ),
        "consumer_google_requests_absent": not forbidden,
    }
    report = {
        "schema": HEALTH_SCHEMA, "created_at": datetime.now(timezone.utc).isoformat(),
        "contract": CONTRACT, "query": query, "target_place_id": target_place_id,
        "status": "passed" if all(checks.values()) else "blocked",
        "checks": checks, "forbidden_requests": forbidden,
        "console_errors": console_errors, "snapshot_error": snapshot.get("error"),
        "result_count": len(snapshot.get("results") or ()),
        "capture_browser": runtime.to_dict(),
        "screenshot": str(screenshot.resolve()),
        "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
        "external_delivery": False,
    }
    report["report_path"] = str(destination.resolve())
    destination.write_text(json.dumps(report, indent=2, sort_keys=True))
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-places-ui-health")
    parser.add_argument("query")
    parser.add_argument("--target-place-id")
    parser.add_argument("--headful", action="store_true")
    parser.add_argument("--settings")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    settings = config.load_settings(args.settings)
    ui = settings.get("google_places_ui", {})
    browser = capture_browser.config_from_settings(
        settings, capture_browser.PLACES_UI_LANE,
    )
    report = run_health(
        args.query, target_place_id=args.target_place_id, headless=not args.headful,
        output_path=args.out or ui.get("health_report", "state/places-ui-health.json"),
        user_data_dir=browser.profile_dir,
        browser_options=browser.session_kwargs(),
    )
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
