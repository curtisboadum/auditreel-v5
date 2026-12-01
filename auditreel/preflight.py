"""Signed-out Google Maps search capture for evidence-led audit reels."""

from __future__ import annotations

import json
import hashlib
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus

from auditreel import capture_browser, maps_first, recorder, stealth
from auditreel.evidence import EvidenceBlockedError, EvidenceBundle, build_evidence_bundle


class CaptureBlockedError(EvidenceBlockedError):
    """Structured live-capture blocker with durable visual evidence."""

    def __init__(self, message: str, *, reason_code: str, url: str | None = None,
                 evidence_path: str | None = None,
                 screenshot_sha256: str | None = None):
        super().__init__(message)
        self.reason_code = reason_code
        self.url = url
        self.evidence_path = evidence_path
        self.screenshot_sha256 = screenshot_sha256


def _record_capture_block(page, out_dir: str | Path | None, *, context: str,
                          reason_code: str, message: str) -> CaptureBlockedError:
    url = str(getattr(page, "url", "") or "")
    evidence_path = None
    screenshot_hash = None
    if out_dir:
        root = Path(out_dir)
        root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        screenshot = root / f"capture-blocked-{stamp}.png"
        try:
            page.screenshot(path=str(screenshot))
            screenshot_hash = hashlib.sha256(screenshot.read_bytes()).hexdigest()
        except Exception:
            screenshot = None
        evidence = root / f"capture-blocked-{stamp}.json"
        evidence.write_text(json.dumps({
            "schema": "auditreel.capture-blocked/v1",
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "context": context,
            "reason_code": reason_code,
            "message": message,
            "url": url,
            "screenshot_path": str(screenshot) if screenshot else None,
            "screenshot_sha256": screenshot_hash,
        }, indent=2, sort_keys=True))
        evidence_path = str(evidence.resolve())
    return CaptureBlockedError(
        message, reason_code=reason_code, url=url, evidence_path=evidence_path,
        screenshot_sha256=screenshot_hash,
    )


def _runtime_block_reason(exc: Exception) -> str | None:
    message = str(exc).lower()
    if "captcha" in message or "unusual traffic" in message or "/sorry/" in message:
        return "google_captcha"
    if "consent" in message:
        return "google_consent"
    if "browser has been closed" in message or "context or browser has been closed" in message:
        return "browser_context_closed"
    return None


def maps_search_url(query: str) -> str:
    return "https://www.google.com/maps/search/" + quote_plus(query)


def signed_out_google_context(context) -> bool:
    """Reject consumer capture from a personalized Google session."""
    return capture_browser.signed_out_google_context(context)


def wait_for_google_challenge(page, *, allow_manual: bool, context: str,
                              timeout_seconds: int = 180,
                              evidence_dir: str | Path | None = None) -> None:
    """Wait for a person to clear a visible Google challenge in headful mode."""
    blocked = lambda: stealth.is_captcha(page.content()) or "/sorry/" in page.url
    if not blocked():
        return
    if not allow_manual:
        raise _record_capture_block(
            page, evidence_dir, context=context, reason_code="google_captcha",
            message=f"{context} CAPTCHA blocked local-results capture",
        )
    print(
        f"Google CAPTCHA detected during {context}. Complete it in the open AuditReel browser "
        f"window; AuditReel will recheck for up to {timeout_seconds} seconds.",
        flush=True,
    )
    for _ in range(max(1, timeout_seconds)):
        page.wait_for_timeout(1000)
        if not blocked():
            page.wait_for_timeout(700)
            return
    raise _record_capture_block(
        page, evidence_dir, context=context, reason_code="google_captcha",
        message=f"{context} CAPTCHA was not cleared within {timeout_seconds}s",
    )


def _open_google_local_results(page, query: str, *, allow_manual: bool = False,
                               evidence_dir: str | Path | None = None) -> None:
    """Enter the full query on Google Search and open its visible local results."""
    page.goto("https://www.google.com/search", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(500)
    if stealth.is_consent(url=page.url, html=page.content()):
        recorder._dismiss_consent(page)
        page.wait_for_timeout(400)
        if stealth.is_consent(url=page.url, html=page.content()):
            raise _record_capture_block(
                page, evidence_dir, context="Google Search",
                reason_code="google_consent",
                message="Google Search consent could not be dismissed",
            )
    search = page.locator('textarea[name="q"],input[name="q"]').first
    if not search.count() or not search.is_visible():
        raise EvidenceBlockedError("Google Search input is not visible")
    search.click()
    search.press_sequentially(query, delay=55)
    search.press("Enter")
    page.wait_for_load_state("domcontentloaded", timeout=45000)
    page.wait_for_timeout(700)
    wait_for_google_challenge(
        page, allow_manual=allow_manual, context="Google Search",
        evidence_dir=evidence_dir,
    )
    link = page.locator('a[href*="/maps"]').filter(
        has_text=re.compile(r"more (?:places|businesses)|maps", re.I)
    ).first
    if not link.count() or not link.is_visible():
        link = page.locator('a[href*="/maps"]').first
    if not link.count() or not link.is_visible():
        raise EvidenceBlockedError("Google local-results link is not visible")
    link.click()
    page.wait_for_load_state("domcontentloaded", timeout=45000)


def _open_google_maps_direct(page, query: str, *, allow_manual: bool = False,
                             evidence_dir: str | Path | None = None) -> None:
    """Open Google Maps itself and submit the category/location query there."""
    page.goto("https://www.google.com/maps", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(700)
    if stealth.is_consent(url=page.url, html=page.content()):
        recorder._dismiss_consent(page)
        page.wait_for_timeout(500)
        if stealth.is_consent(url=page.url, html=page.content()):
            raise _record_capture_block(
                page, evidence_dir, context="Google Maps",
                reason_code="google_consent",
                message="Google Maps consent could not be dismissed",
            )
    wait_for_google_challenge(
        page, allow_manual=allow_manual, context="Google Maps direct entry",
        evidence_dir=evidence_dir,
    )
    search = page.locator(maps_first.SEARCH_SELECTOR).first
    if not search.count() or not search.is_visible():
        raise EvidenceBlockedError("Google Maps search input is not visible")
    search.click()
    search.press_sequentially(query, delay=55)
    search.press("Enter")
    page.wait_for_timeout(1400)
    wait_for_google_challenge(
        page, allow_manual=allow_manual, context="Google Maps direct search",
        evidence_dir=evidence_dir,
    )
    if "google.com/maps" not in page.url:
        raise EvidenceBlockedError("direct Maps query left the Google Maps surface")


def classify_website_link(url: str | None, status_code: int | None) -> str:
    """Call a site dead only when its linked URL returns a terminal 404 or 410."""
    if not url:
        return "missing_link"
    if status_code in {404, 410}:
        return "dead_link"
    return "linked"


def classify_homepage_findings(snapshot: dict, captured_at: str) -> list[dict]:
    """Return only severity-8+ findings tied to one visible DOM element."""
    url = str(snapshot.get("url") or "")
    findings = []
    for index, overlay in enumerate(snapshot.get("blocking_overlays") or ()):
        if not overlay.get("bbox") or not str(overlay.get("text") or "").strip():
            continue
        findings.append({
            "finding_id": f"website.blocking_overlay.{index + 1}",
            "kind": "blocking_overlay",
            "severity": 9,
            "description": "A visible overlay blocks the primary page content on mobile.",
            "source_url": url,
            "captured_at": captured_at,
            "selector": str(overlay.get("selector") or ""),
            "expected_text": str(overlay["text"]).strip(),
            "bbox": overlay["bbox"],
        })
    for index, action in enumerate(snapshot.get("broken_actions") or ()):
        if not action.get("bbox") or not str(action.get("text") or "").strip():
            continue
        findings.append({
            "finding_id": f"website.broken_primary_action.{index + 1}",
            "kind": "broken_primary_action",
            "severity": 9,
            "description": "The visible primary action failed when tested.",
            "source_url": url,
            "captured_at": captured_at,
            "selector": str(action.get("selector") or ""),
            "expected_text": str(action["text"]).strip(),
            "bbox": action["bbox"],
        })
    return findings


_HOMEPAGE_ACTIONS_JS = r"""() => {
  const pattern = /schedule|book|request|call|contact|get\s+(?:a\s+)?quote|service|financ|text\s+us/i;
  const box = (el) => { const r = el.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; };
  const actions = [...document.querySelectorAll('a,button')].map((el) => {
    const r = el.getBoundingClientRect();
    const text = (el.getAttribute('aria-label') || el.textContent || '').replace(/\s+/g,' ').trim();
    return {text, bbox: box(el), visible: r.width > 20 && r.height > 20 && r.top >= 0 && r.bottom <= innerHeight};
  }).filter((item) => item.visible && pattern.test(item.text));
  const selector = (el) => {
    if (el.id) return '#' + CSS.escape(el.id);
    const testId = el.getAttribute('data-testid');
    if (testId) return `[data-testid="${CSS.escape(testId)}"]`;
    const aria = el.getAttribute('aria-label');
    if (aria) return `${el.tagName.toLowerCase()}[aria-label="${CSS.escape(aria)}"]`;
    return el.tagName.toLowerCase();
  };
  const blocking_overlays = [...document.querySelectorAll('body *')].map((el) => {
    const r = el.getBoundingClientRect(); const style = getComputedStyle(el);
    const text = (el.getAttribute('aria-label') || el.textContent || '').replace(/\s+/g,' ').trim().slice(0,160);
    const area = r.width * r.height;
    const fixed = ['fixed','sticky'].includes(style.position);
    return {text, selector:selector(el), bbox:box(el), fixed, area};
  }).filter((item) => item.fixed && item.text && item.area >= innerWidth * innerHeight * .28 &&
    item.bbox.y < innerHeight && item.bbox.y + item.bbox.height > 0);
  return {url: location.href, viewport:{width:innerWidth,height:innerHeight}, actions,
    blocking_overlays, broken_actions:[]};
}"""


def _capture_website_evidence(session, website_url: str, path: Path,
                              captured_at: str) -> tuple[list[dict], dict | None]:
    page = session.context.new_page()
    try:
        page.goto(website_url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1800)
        visible_text = page.locator("body").inner_text()
        if "/sorry/" in page.url or stealth.is_captcha(visible_text):
            raise EvidenceBlockedError("prospect website blocked the visual audit")
        snapshot = page.evaluate(_HOMEPAGE_ACTIONS_JS)
        findings = classify_homepage_findings(snapshot, captured_at)
        if not findings:
            return [], None
        page.screenshot(path=str(path))
        return findings, {"path": str(path), "source_url": page.url}
    finally:
        page.close()


def _identity(card: dict) -> str:
    url = card.get("profile_url")
    if url:
        return str(url).split("?", 1)[0]
    name = str(card.get("name") or "").lower().replace("&", " and ")
    return " ".join(re.findall(r"[a-z0-9]+", name))


def merge_result_cards(existing: list[dict], incoming: list[dict],
                       preserve_boxes: bool) -> list[dict]:
    """Merge virtualized Maps cards while retaining first-seen search order."""
    merged = [dict(card) for card in existing]
    positions = {_identity(card): index for index, card in enumerate(merged)}
    for raw in incoming:
        card = dict(raw)
        key = _identity(card)
        if not key:
            continue
        if key in positions:
            index = positions[key]
            first_above_fold = bool(merged[index].get("above_fold"))
            old_box = merged[index].get("bbox")
            # Maps virtualizes and re-hydrates cards. A transient repaint may
            # omit rating metadata that was already captured, so never replace
            # a verified value with null/empty data.
            merged[index].update({
                field: value for field, value in card.items()
                if value not in (None, "") or field not in merged[index]
            })
            merged[index]["above_fold"] = first_above_fold
            if preserve_boxes and old_box:
                merged[index]["bbox"] = old_box
        else:
            card["rank"] = len(merged) + 1
            positions[key] = len(merged)
            merged.append(card)
    for rank, card in enumerate(merged, 1):
        card["rank"] = rank
    return merged


_EXTRACT_CARDS_JS = r"""() => {
  const feed = document.querySelector('[role="feed"]');
  const elements = feed ? [...feed.querySelectorAll('[role="article"]')] : [];
  const box = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return {x: r.x, y: r.y, width: r.width, height: r.height};
  };
  return elements.map((card) => {
    const link = card.querySelector('a[href*="/maps/place/"]');
    const name = link?.getAttribute('aria-label') ||
      card.querySelector('.fontHeadlineSmall')?.textContent || '';
    const text = card.innerText || '';
    const website = [...card.querySelectorAll('a,button')].find((el) =>
      /website/i.test(el.getAttribute('aria-label') || el.textContent || ''));
    const ratingEl = [...card.querySelectorAll('[aria-label]')].find((el) =>
      /stars?|reviews?/i.test(el.getAttribute('aria-label') || ''));
    const ratingLabel = ratingEl?.getAttribute('aria-label') || '';
    const ratingMatch = ratingLabel.match(/\b([1-5]\.\d)\b/) || text.match(/\b([1-5]\.\d)\b/);
    const reviewsMatch = ratingLabel.match(/([\d,]+)\s+reviews?/i) ||
      text.match(/([\d,]+)\s+reviews?/i);
    const r = card.getBoundingClientRect();
    return {
      name: name.trim(),
      profile_url: link?.href || '',
      rating: ratingMatch ? Number(ratingMatch[1]) : null,
      review_count: reviewsMatch ? Number(reviewsMatch[1].replaceAll(',', '')) : null,
      above_fold: r.top >= 0 && r.bottom <= window.innerHeight,
      in_view: r.top >= 0 && r.bottom <= window.innerHeight,
      sponsored: /\bsponsored\b/i.test(text),
      website_state: website ? 'linked' : 'unknown',
      website_url: website?.href || null,
      bbox: box(card),
      fact_boxes: {rating: box(ratingEl), review_count: box(ratingEl), website_state: box(website)}
    };
  }).filter((card) => card.name && card.bbox && card.bbox.width > 0);
}"""


_SCROLL_TARGET_JS = r"""(targetName) => {
  const normalize = (value) => String(value || '').toLowerCase()
    .replaceAll('&', ' and ').replace(/[^a-z0-9]+/g, ' ').trim();
  const target = normalize(targetName);
  const cards = [...document.querySelectorAll('[role="feed"] [role="article"]')];
  const card = cards.find((item) => {
    const link = item.querySelector('a[href*="/maps/place/"]');
    const name = link?.getAttribute('aria-label') ||
      item.querySelector('.fontHeadlineSmall')?.textContent || '';
    const candidate = normalize(name);
    return candidate === target || candidate.startsWith(target + ' ') ||
      target.startsWith(candidate + ' ');
  });
  if (!card) return false;
  card.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
  return true;
}"""


def reveal_target_card(page, target_name: str) -> list[dict]:
    """Center the exact target card, then return fresh viewport boxes."""
    if not page.evaluate(_SCROLL_TARGET_JS, target_name):
        raise EvidenceBlockedError("target card could not be centered for rank proof")
    page.wait_for_timeout(350)
    cards = page.evaluate(_EXTRACT_CARDS_JS)
    target = next((card for card in cards
                   if _normalized_name(card.get("name")).startswith(
                       _normalized_name(target_name)
                   )), None)
    if target is None or not target.get("in_view"):
        raise EvidenceBlockedError("target card is not visible in rank-reveal screenshot")
    return cards


_PROFILE_JS = r"""() => {
  const box = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return {x: r.x, y: r.y, width: r.width, height: r.height};
  };
  const labelled = [...document.querySelectorAll('[aria-label]')];
  const rating = labelled.find((el) => /stars?/i.test(el.getAttribute('aria-label') || ''));
  const website = [...document.querySelectorAll('a,button')].find((el) =>
    /website/i.test(el.getAttribute('aria-label') || el.textContent || ''));
  const photos = labelled.find((el) => /photos?/i.test(el.getAttribute('aria-label') || ''));
  const phone = labelled.find((el) => /phone:/i.test(el.getAttribute('aria-label') || ''));
  const address = labelled.find((el) => /address:/i.test(el.getAttribute('aria-label') || ''));
  const ratingLabel = rating?.getAttribute('aria-label') || rating?.textContent || '';
  const ratingMatch = ratingLabel.match(/\b([1-5](?:\.\d)?)\s*stars?/i);
  const reviewsMatch = ratingLabel.match(/([\d,]+)\s+reviews?/i);
  return {
    rating: ratingMatch ? Number(ratingMatch[1]) : null,
    review_count: reviewsMatch ? Number(reviewsMatch[1].replaceAll(',', '')) : null,
    website_state: website ? 'linked' : 'missing_link',
    website_url: website?.href || null,
    phone: (phone?.getAttribute('aria-label') || '').replace(/^phone:\s*/i, '') || null,
    address: (address?.getAttribute('aria-label') || '').replace(/^address:\s*/i, '') || null,
    fact_boxes: {
      rating: box(rating), review_count: box(rating),
      website_state: box(website), website_url: box(website), photo_count: box(photos)
      , phone: box(phone), address: box(address)
    }
  };
}"""


def card_has_review_evidence(card: dict | None) -> bool:
    """Return true only after Maps has hydrated its explicit review metadata."""
    return bool(card and card.get("review_count") is not None)


def select_gap_competitor(target: dict, candidates: list[dict]) -> dict | None:
    """Pick the strongest verified competitor above the prospect."""
    target_rank = int(target.get("rank") or 0)
    target_reviews = int(target.get("review_count") or 0)
    qualified = [
        item for item in candidates
        if int(item.get("rank") or 999) < target_rank
        and not bool(item.get("sponsored"))
        and int(item.get("review_count") or 0) >= target_reviews * 2
        and int(item.get("review_count") or 0) - target_reviews >= 50
    ]
    return max(qualified, key=lambda item: int(item.get("review_count") or 0), default=None)


def _normalized_phone(value) -> str:
    digits = "".join(re.findall(r"\d", str(value or "")))
    return digits[-10:] if len(digits) >= 10 else digits


def validate_prefilter_identity(facts, candidate: dict) -> None:
    """Bind one transient API candidate to one durable registry entity."""
    if str(candidate.get("entity_id") or "") != facts.entity_id:
        raise EvidenceBlockedError("prefilter entity does not match requested registry lead")
    if not _target_match_name(candidate.get("name"), facts.name):
        raise EvidenceBlockedError("prefilter name does not match registry identity")
    if _normalized_phone(candidate.get("registry_phone") or candidate.get("phone")) != _normalized_phone(facts.phone):
        raise EvidenceBlockedError("prefilter phone does not match registry identity")
    address = _normalized_name(candidate.get("formatted_address"))
    if (_normalized_name(facts.city) not in address
            or _normalized_name(facts.state) not in address):
        raise EvidenceBlockedError("prefilter location does not match registry identity")
    if candidate.get("website_uri"):
        raise EvidenceBlockedError("prefilter candidate is not in the missing-Website lane")


def _target_match_name(left, right) -> bool:
    a, b = _normalized_name(left), _normalized_name(right)
    return bool(a and b and (a == b or a.startswith(b + " ") or b.startswith(a + " ")))


def validate_live_target_identity(target: dict, candidate: dict) -> None:
    """Require the fresh Maps profile to agree with the API/registry binding."""
    if not _target_match_name(target.get("name"), candidate.get("name")):
        raise EvidenceBlockedError("live target name drifted from the prefilter candidate")
    expected_phone = candidate.get("registry_phone") or candidate.get("phone")
    if not target.get("phone") or _normalized_phone(target.get("phone")) != _normalized_phone(expected_phone):
        raise EvidenceBlockedError("live target phone could not be matched to the registry")
    address = _normalized_name(target.get("address"))
    if (_normalized_name(candidate.get("registry_city")) not in address
            or _normalized_name(candidate.get("registry_state")) not in address):
        raise EvidenceBlockedError("live target location could not be matched to the registry")
    target["place_id"] = str(candidate.get("place_id") or "")
    if not target["place_id"]:
        raise EvidenceBlockedError("prefilter candidate is missing its Place ID")


def _capture_profile(session, card: dict, path: Path) -> tuple[dict, dict]:
    page = session.context.new_page()
    try:
        page.goto(card["profile_url"], wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1300)
        if stealth.is_consent(url=page.url, html=page.content()):
            recorder._dismiss_consent(page)
            page.wait_for_timeout(600)
            if stealth.is_consent(url=page.url, html=page.content()):
                raise _record_capture_block(
                    page, path.parent, context="live profile capture",
                    reason_code="google_consent",
                    message="live profile consent could not be dismissed",
                )
        wait_for_google_challenge(
            page, allow_manual=not session.headless, context="live profile capture",
            evidence_dir=path.parent,
        )
        facts = page.evaluate(_PROFILE_JS)
        facts["website_state"] = classify_website_link(facts.get("website_url"), None)
        page.screenshot(path=str(path))
        return facts, {"path": str(path), "source_url": page.url}
    except CaptureBlockedError:
        raise
    except Exception as exc:
        reason = _runtime_block_reason(exc)
        if reason:
            raise _record_capture_block(
                page, path.parent, context="live profile capture",
                reason_code=reason, message=str(exc),
            ) from None
        raise
    finally:
        page.close()


def verify_gap_competitor(session, target: dict, competitors: list[dict],
                          out_dir: str | Path, *, max_profiles: int = 3,
                          profile_capture=None) -> tuple[dict, dict]:
    """Verify only visible cards that already satisfy both hard gap gates."""
    capture = profile_capture or _capture_profile
    prequalified = sorted(
        (card for card in competitors if select_gap_competitor(target, [card]) is not None),
        key=lambda item: int(item.get("review_count") or 0), reverse=True,
    )
    if not prequalified:
        raise EvidenceBlockedError(
            "no competitor above prospect has both a 2x and 50-review visible gap"
        )
    for card in prequalified[:max_profiles]:
        profile_path = Path(out_dir) / f"competitor-rank-{card['rank']}-profile.png"
        profile_facts, screenshot = capture(session, card, profile_path)
        card.update({key: value for key, value in profile_facts.items() if value is not None})
        if select_gap_competitor(target, [card]) is not None:
            return card, screenshot
    raise EvidenceBlockedError(
        "no competitor above prospect has both a 2x and 50-review verified gap"
    )


def capture_maps_payload(session, query: str, target_name: str, out_dir: str,
                         *, max_scrolls: int = 30,
                         expected_candidate: dict | None = None,
                         capture_entrypoint: str = maps_first.LEGACY_CAPTURE_ENTRYPOINT) -> dict:
    """Capture ordered cards and profile facts. Raises instead of fabricating."""
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    page = session.context.new_page()
    first_path = Path(out_dir) / "search-first-screen.png"
    reveal_path = Path(out_dir) / "search-rank-reveal.png"
    results: list[dict] = []
    try:
        if capture_entrypoint == maps_first.CAPTURE_ENTRYPOINT:
            _open_google_maps_direct(
                page, query, allow_manual=not session.headless, evidence_dir=out_dir,
            )
        elif capture_entrypoint == maps_first.LEGACY_CAPTURE_ENTRYPOINT:
            _open_google_local_results(
                page, query, allow_manual=not session.headless, evidence_dir=out_dir,
            )
        else:
            raise EvidenceBlockedError("unknown consumer Maps capture entrypoint")
        page.wait_for_timeout(1500)
        if stealth.is_consent(url=page.url, html=page.content()):
            recorder._dismiss_consent(page)
            page.wait_for_timeout(800)
            if stealth.is_consent(url=page.url, html=page.content()):
                raise _record_capture_block(
                    page, out_dir, context="live Maps search",
                    reason_code="google_consent",
                    message="live Maps consent could not be dismissed",
                )
        wait_for_google_challenge(
            page, allow_manual=not session.headless, context="live Maps search",
            evidence_dir=out_dir,
        )
        page.screenshot(path=str(first_path))
        for scroll_index in range(max_scrolls + 1):
            cards = page.evaluate(_EXTRACT_CARDS_JS)
            results = merge_result_cards(results, cards, preserve_boxes=(scroll_index == 0))
            target = next((card for card in results
                           if _identity(card) == _identity({"name": target_name}) or
                           _normalized_name(card.get("name")).startswith(
                               _normalized_name(target_name)
                           )), None)
            if target:
                # Google paints the business name before asynchronously adding
                # rating/review metadata. Poll the same viewport so a fast name
                # match cannot freeze a half-hydrated card into the evidence.
                for _ in range(8):
                    if card_has_review_evidence(target):
                        break
                    page.wait_for_timeout(350)
                    results = merge_result_cards(
                        results, page.evaluate(_EXTRACT_CARDS_JS), preserve_boxes=False
                    )
                    target = next((card for card in results
                                   if _normalized_name(card.get("name")).startswith(
                                       _normalized_name(target_name)
                                   )), target)
                cards = reveal_target_card(page, target_name)
                results = merge_result_cards(results, cards, preserve_boxes=False)
                page.screenshot(path=str(reveal_path))
                break
            moved = page.evaluate("""() => {
              const feed = document.querySelector('[role="feed"]');
              if (!feed) return false;
              const before = feed.scrollTop;
              feed.scrollBy({top: Math.max(500, feed.clientHeight * 0.78), behavior: 'instant'});
              return feed.scrollTop !== before;
            }""")
            page.wait_for_timeout(450)
            if not moved:
                break
        else:
            raise EvidenceBlockedError("target not found before scroll limit")
    except CaptureBlockedError:
        raise
    except Exception as exc:
        reason = _runtime_block_reason(exc)
        if reason:
            raise _record_capture_block(
                page, out_dir, context="live Maps search",
                reason_code=reason, message=str(exc),
            ) from None
        raise
    finally:
        page.close()

    target = next((card for card in results
                   if _normalized_name(card.get("name")).startswith(_normalized_name(target_name))), None)
    if target is None:
        raise EvidenceBlockedError(f"target {target_name!r} not found in captured results")
    competitors = [card for card in results if card["rank"] < target["rank"]]
    if not competitors:
        raise EvidenceBlockedError("no competitor ranks above target")
    target_profile_path = Path(out_dir) / "target-profile.png"
    target_facts, target_screenshot = _capture_profile(session, target, target_profile_path)
    target.update({key: value for key, value in target_facts.items() if value is not None})
    if target.get("review_count") is None:
        raise EvidenceBlockedError("target review count could not be verified on profile")
    if expected_candidate:
        validate_live_target_identity(target, expected_candidate)
    competitor, competitor_screenshot = verify_gap_competitor(
        session, target, competitors, out_dir,
    )
    captured_at = datetime.now(timezone.utc).isoformat()
    screenshots = [
        {"evidence_id": "search.first_screen", "path": str(first_path),
         "source_url": maps_search_url(query)},
        {"evidence_id": "search.screenshot", "path": str(reveal_path),
         "source_url": maps_search_url(query)},
    ]
    target_screenshot["evidence_id"] = "target.profile_screenshot"
    screenshots.append(target_screenshot)
    competitor_screenshot["evidence_id"] = "competitor.profile_screenshot"
    screenshots.append(competitor_screenshot)
    website_findings: list[dict] = []
    if target.get("website_state") == "linked" and target.get("website_url"):
        website_findings, website_screenshot = _capture_website_evidence(
            session, target["website_url"], Path(out_dir) / "target-website.png", captured_at
        )
        if website_screenshot:
            website_screenshot["evidence_id"] = "target.website_screenshot"
            screenshots.append(website_screenshot)
    return {
        "query": query,
        "captured_at": captured_at,
        "source_url": maps_search_url(query),
        "signed_out": True,
        "capture_entrypoint": capture_entrypoint,
        "competitor_name": competitor["name"],
        "results": results,
        "screenshots": screenshots,
        "website_findings": website_findings,
    }


def _normalized_name(value) -> str:
    text = str(value or "").lower().replace("&", " and ")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def capture_live_evidence(facts, out_dir: str, *, headless: bool = True,
                          user_data_dir: str | None = None,
                          prefilter_candidate: dict | None = None,
                          browser_options: dict | None = None,
                          session=None,
                          capture_entrypoint: str = maps_first.LEGACY_CAPTURE_ENTRYPOINT) -> EvidenceBundle:
    if prefilter_candidate:
        validate_prefilter_identity(facts, prefilter_candidate)
    query = str((prefilter_candidate or {}).get("query") or "").strip()
    if not query:
        query = " ".join(item for item in (facts.trade, facts.city, facts.state) if item)
    target_name = str((prefilter_candidate or {}).get("name") or facts.name).strip()
    if session is not None:
        if not signed_out_google_context(session.context):
            raise EvidenceBlockedError(
                "AuditReel Agent profile contains Google account cookies; consumer Maps capture must be signed out"
            )
        payload = capture_maps_payload(
            session, query, target_name, out_dir,
            expected_candidate=prefilter_candidate,
            capture_entrypoint=capture_entrypoint,
        )
    else:
        with recorder.browser_session(
            headless=headless, user_data_dir=user_data_dir,
            **(browser_options or {}),
        ) as owned_session:
            if not signed_out_google_context(owned_session.context):
                raise EvidenceBlockedError(
                    "AuditReel Agent profile contains Google account cookies; consumer Maps capture must be signed out"
                )
            payload = capture_maps_payload(
                owned_session, query, target_name, out_dir,
                expected_candidate=prefilter_candidate,
                capture_entrypoint=capture_entrypoint,
            )
    payload["source_rights"] = {
        "lead_source": "existing_licensed_or_public_registry_database",
        "visual_capture": "attributed_one_off",
        "bulk_maps_extraction": False,
    }
    payload["decision_maker"] = {
        "name": facts.owner_name if facts.owner_verified else None,
        "role": "Owner" if facts.owner_verified else "Owner or general manager",
        "confidence": 1.0 if facts.owner_verified else 0.0,
        "source_url": facts.source_url,
    }
    raw_path = os.path.join(out_dir, "capture-payload.json")
    Path(raw_path).write_text(json.dumps(payload, indent=2, sort_keys=True))
    return build_evidence_bundle(payload, facts.name)
