"""Record a fresh, narration-anchored Patchright performance."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import time
import re
from pathlib import Path

from auditreel import capture_browser, maps_first, preflight, recorder, stealth
from auditreel.evidence import BoundingBox
from auditreel.performance_trace import PerformanceEvent, PerformanceTrace


class RevalidationError(RuntimeError):
    """Fresh browser facts no longer support the approved audit."""


def consumer_start_surface(entrypoint: str) -> tuple[str, str]:
    if entrypoint == maps_first.CAPTURE_ENTRYPOINT:
        return (
            "https://www.google.com/maps",
            maps_first.SEARCH_SELECTOR,
        )
    if entrypoint == maps_first.LEGACY_CAPTURE_ENTRYPOINT:
        return "https://www.google.com/search", 'textarea[name="q"], input[name="q"]'
    raise RevalidationError("unknown consumer Maps capture entrypoint")


def typing_schedule(text: str, settings: dict) -> dict:
    """Return deterministic, non-uniform keystroke timing for reproducible renders."""
    char_low, char_high = settings.get("char_delay_ms", [45, 110])
    word_low, word_high = settings.get("word_pause_ms", [120, 180])
    enter_low, enter_high = settings.get("enter_pause_ms", [250, 400])

    def between(label: str, low: int, high: int) -> int:
        digest = hashlib.sha256(f"{text}\0{label}".encode()).digest()
        return int(low) + int.from_bytes(digest[:4], "big") % (int(high) - int(low) + 1)

    characters = []
    for index, character in enumerate(text):
        low, high = (word_low, word_high) if character.isspace() else (char_low, char_high)
        characters.append({
            "char": character,
            "delay_ms": between(f"char-{index}", int(low), int(high)),
        })
    return {
        "characters": characters,
        "enter_pause_ms": between("enter", int(enter_low), int(enter_high)),
    }


def validate_revalidation(baseline: dict, fresh: dict) -> None:
    if not fresh.get("target_name"):
        raise RevalidationError("missing prospect during fresh browser performance")
    if str(fresh["target_name"]).casefold() != str(baseline["target_name"]).casefold():
        raise RevalidationError("prospect DOM identity drifted")
    if baseline.get("target_rank") is not None and (
            int(fresh.get("target_rank") or 0) != int(baseline["target_rank"])):
        raise RevalidationError("prospect rank changed during fresh browser revalidation")
    if baseline.get("competitor_name") and (
            str(fresh.get("competitor_name") or "").casefold()
            != str(baseline["competitor_name"]).casefold()):
        raise RevalidationError("comparison competitor identity drifted")
    if baseline.get("competitor_rank") is not None and (
            int(fresh.get("competitor_rank") or 0) != int(baseline["competitor_rank"])):
        raise RevalidationError("comparison competitor rank changed")
    target = int(fresh.get("target_reviews") or 0)
    competitor = int(fresh.get("competitor_reviews") or 0)
    if target < 20 or competitor - target < 50 or competitor < target * 2:
        raise RevalidationError("fresh review gap no longer qualifies")


def _wait_until(started: float, seconds: float, page) -> None:
    remaining = seconds - (time.monotonic() - started)
    if remaining > 0:
        page.wait_for_timeout(round(remaining * 1000))


def _fresh_cards(page, target_name: str, max_scrolls: int = 30) -> list[dict]:
    results: list[dict] = []
    for index in range(max_scrolls + 1):
        cards = page.evaluate(preflight._EXTRACT_CARDS_JS)
        results = preflight.merge_result_cards(results, cards, preserve_boxes=index == 0)
        if any(preflight._normalized_name(item.get("name")) == preflight._normalized_name(target_name)
               for item in results):
            return results
        page.evaluate("""() => document.querySelector('[role=feed]')?.scrollBy({top:620,behavior:'smooth'})""")
        page.wait_for_timeout(500)
    return results


def revalidate_visible_results(bundle, results: list[dict]) -> None:
    """Validate facts collected inside the narration-timed recorded search."""
    target = next((item for item in results
                   if preflight._normalized_name(item.get("name")) ==
                   preflight._normalized_name(bundle.target.name)), None)
    competitor = next((item for item in results
                       if preflight._normalized_name(item.get("name")) ==
                       preflight._normalized_name(bundle.competitor.name)), None)
    validate_revalidation({
        "target_name": bundle.target.name,
        "target_rank": bundle.target.rank,
        "target_reviews": bundle.target.review_count,
        "competitor_name": bundle.competitor.name,
        "competitor_rank": bundle.competitor.rank,
        "competitor_reviews": bundle.competitor.review_count,
    }, {
        "target_name": target and target.get("name"),
        "target_rank": target and target.get("rank"),
        "target_reviews": target and target.get("review_count"),
        "competitor_name": competitor and competitor.get("name"),
        "competitor_rank": competitor and competitor.get("rank"),
        "competitor_reviews": competitor and competitor.get("review_count"),
    })


_RUNTIME_TARGET_JS = r"""({role,targetName,competitorName,expected,selector}) => {
  const visible = (el) => { if (!el) return false; const r=el.getBoundingClientRect();
    return r.width>0 && r.height>0 && r.bottom>0 && r.top<innerHeight && r.right>0 && r.left<innerWidth; };
  const norm = (value) => String(value || '').toLowerCase().replaceAll('&',' and ')
    .replace(/[^a-z0-9]+/g,' ').trim();
  const box = (el) => { const r=el.getBoundingClientRect();
    return {x:r.x,y:r.y,width:r.width,height:r.height}; };
  const result = (el, css, extra={}) => { if (!visible(el)) return null;
    return {selector:css, observed_text:(el.getAttribute('aria-label')||el.innerText||el.textContent||'').replace(/\s+/g,' ').trim(),
      bbox:box(el), scroll_x:scrollX, scroll_y:scrollY, target_type:'visible_element', ...extra}; };
  if (selector) { const element=document.querySelector(selector); const value=result(element,selector); if(value)return value; }
  if (role === 'query') {
    const el=document.querySelector('textarea[name=q],input[name=q],#searchboxinput');
    return result(el, el?.id ? '#'+el.id : 'textarea[name=q],input[name=q]');
  }
  if (role === 'above_fold_count') {
    const el=document.querySelector('[role=feed]') || [...document.querySelectorAll('a')].find(a=>/more (?:places|businesses)|maps/i.test(a.textContent||a.getAttribute('aria-label')||''));
    return result(el, '[role=feed],a[href*="/maps"]');
  }
  const wanted = role.startsWith('competitor') ? competitorName : targetName;
  const card=[...document.querySelectorAll('[role=article]')].find(el=>norm(el.innerText||el.getAttribute('aria-label')).includes(norm(wanted)));
  if (card && ['rank','name','review_count','website_state'].includes(role)) return result(card,'[role=article]');
  if (role === 'profile_actions') {
    const candidates=[...document.querySelectorAll('main button,main a')].filter(visible);
    const controls=candidates.map(el=>(el.getAttribute('aria-label')||el.innerText||el.textContent||'').replace(/\s+/g,' ').trim())
      .filter(value=>/website|directions|save|call|share|phone/i.test(value));
    const website=candidates.find(el=>/website/i.test(el.getAttribute('aria-label')||el.innerText||el.textContent||''));
    const members=candidates.filter(el=>/directions|save|call|share|phone/i.test(el.getAttribute('aria-label')||el.innerText||el.textContent||''));
    const ancestors=members.flatMap(el=>{const values=[];let node=el.parentElement;for(let i=0;node&&i<5;i+=1,node=node.parentElement)values.push(node);return values;});
    const row=ancestors.filter(el=>visible(el)&&members.filter(member=>el.contains(member)).length>=2)
      .sort((a,b)=>box(a).width*box(a).height-box(b).width*box(b).height)[0];
    if (!row) return null;
    return result(row,'[runtime-profile-actions]',{
      target_type:'missing_control', container_bbox:box(row), observed_controls:controls,
      expected_absent_control:'Website', website_present:Boolean(website)
    });
  }
  if (role === 'website_finding') {
    const match=[...document.querySelectorAll('body *')].find(el=>visible(el)&&norm(el.innerText||el.getAttribute('aria-label')).includes(norm(expected)));
    return result(match,'[runtime-text-match]');
  }
  return result(card || document.querySelector('main') || document.body, card?'[role=article]':'main');
}"""


def _capture_trace_event(page, action, bundle, started: float, trace_dir: Path,
                         actual_timestamp: float) -> PerformanceEvent:
    selector = ""
    website_finding = next((item for item in bundle.website_findings
                            if item.finding_id == action.target_evidence_id), None)
    if website_finding:
        selector = website_finding.selector
    observed = page.evaluate(_RUNTIME_TARGET_JS, {
        "role": action.target_role,
        "targetName": bundle.target.name,
        "competitorName": bundle.competitor.name,
        "expected": action.expected_text,
        "selector": selector,
    })
    if not observed:
        raise RevalidationError(f"{action.action_id}: runtime target is not visible")
    if action.target_role == "profile_actions" and observed.get("website_present"):
        raise RevalidationError(f"{action.action_id}: Website control appeared during performance")
    observed_box = BoundingBox.from_value(observed.get("bbox"))
    if (observed_box.x < 0 or observed_box.y < 0
            or observed_box.x + observed_box.width > 1920
            or observed_box.y + observed_box.height > 1080):
        raise RevalidationError(f"{action.action_id}: runtime target is not fully visible")
    if observed_box.width * observed_box.height > 1920 * 1080 * .20:
        raise RevalidationError(f"{action.action_id}: runtime target is too broad")
    trace_dir.mkdir(parents=True, exist_ok=True)
    screenshot = trace_dir / f"{action.action_id}.png"
    page.screenshot(path=str(screenshot))
    digest = hashlib.sha256(screenshot.read_bytes()).hexdigest()
    return PerformanceEvent(
        action_id=action.action_id,
        timestamp_seconds=actual_timestamp,
        url=page.url,
        expected_text=action.expected_text,
        observed_text=str(observed.get("observed_text") or ""),
        target_role=action.target_role,
        selector=str(observed.get("selector") or ""),
        bbox=observed_box,
        scroll_x=float(observed.get("scroll_x") or 0),
        scroll_y=float(observed.get("scroll_y") or 0),
        screenshot_sha256=digest,
        target_type=str(observed.get("target_type") or "visible_element"),
        container_bbox=(BoundingBox.from_value(observed["container_bbox"])
                        if observed.get("container_bbox") else observed_box),
        observed_controls=tuple(str(value) for value in observed.get("observed_controls") or ()),
        expected_absent_control=(str(observed["expected_absent_control"])
                                 if observed.get("expected_absent_control") else None),
    )


def record_browser_performance(bundle, manifest, out_path: str | Path, *,
                               headless: bool = True, runner=subprocess.run,
                               trace_path: str | Path | None = None,
                               user_data_dir: str | Path | None = None,
                               browser_options: dict | None = None,
                               session=None,
                               capture_entrypoint: str | None = None) -> Path:
    """Perform the audit in Chromium and record the real browser as an MP4.

    The browser is revalidated immediately before performance. CAPTCHA, DOM
    drift, an invalidated review gap, or unshowable website evidence fails
    closed instead of falling back to static footage.
    """
    destination = Path(out_path)
    record_dir = destination.parent / "browser-recording"
    record_dir.mkdir(parents=True, exist_ok=True)
    owned_context = session is None
    owned_manager = None
    if session is None:
        owned_manager = recorder.browser_session(
            headless=headless, user_data_dir=user_data_dir,
            record_video_dir=record_dir,
            record_video_size={"width": 1920, "height": 1080},
            **(browser_options or {}),
        )
        session = owned_manager.__enter__()
    context = session.context
    page = context.new_page()
    raw_video = None
    try:
        entrypoint = capture_entrypoint or getattr(
            bundle, "capture_entrypoint", maps_first.LEGACY_CAPTURE_ENTRYPOINT
        )
        start_url, search_selector = consumer_start_surface(entrypoint)
        if not preflight.signed_out_google_context(context):
            raise RevalidationError(
                "AuditReel Agent profile contains Google account cookies; performance must be signed out"
            )
        page.goto(start_url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(900)
        if stealth.is_consent(url=page.url, html=page.content()):
            from auditreel.recorder import _dismiss_consent
            _dismiss_consent(page)
        try:
            preflight.wait_for_google_challenge(
                page, allow_manual=not headless, context="browser performance",
                evidence_dir=destination.parent,
            )
        except Exception as exc:
            raise RevalidationError(str(exc)) from exc
        search = page.locator(search_selector).first
        if not search.count() or not search.is_visible():
            raise RevalidationError("consumer Google search input is not visible")
        search.click()
        started = time.monotonic()
        typed = False
        trace_events = []
        trace_dir = destination.parent / "performance-trace-frames"
        fresh_results: list[dict] | None = None
        revalidated = False
        for action in sorted(manifest.actions, key=lambda item: item.start_seconds):
            _wait_until(started, action.start_seconds, page)
            actual_timestamp = time.monotonic() - started
            if action.action_type == "type" and not typed:
                schedule = typing_schedule(bundle.query, action.value)
                for item in schedule["characters"]:
                    search.type(item["char"], delay=0)
                    page.wait_for_timeout(item["delay_ms"])
                page.wait_for_timeout(schedule["enter_pause_ms"])
                search.press("Enter")
                if entrypoint == maps_first.LEGACY_CAPTURE_ENTRYPOINT:
                    page.wait_for_load_state("domcontentloaded", timeout=45000)
                page.wait_for_timeout(650)
                preflight.wait_for_google_challenge(
                    page, allow_manual=not headless,
                    context=("recorded Google Maps search"
                             if entrypoint == maps_first.CAPTURE_ENTRYPOINT
                             else "recorded Google Search"),
                    evidence_dir=destination.parent,
                )
                if (entrypoint == maps_first.CAPTURE_ENTRYPOINT
                        and "google.com/maps" not in page.url):
                    raise RevalidationError("recorded direct query left Google Maps")
                typed = True
            elif action.action_type == "click" and action.value.get("destination") == "local_results":
                maps_link = page.locator('a[href*="/maps"]').filter(
                    has_text=re.compile(r"more (?:places|businesses)|maps", re.I)
                ).first
                if not maps_link.count() or not maps_link.is_visible():
                    maps_link = page.locator('a[href*="/maps"]').first
                if not maps_link.count() or not maps_link.is_visible():
                    raise RevalidationError("Google local-results link is not visible")
                maps_link.click()
                page.wait_for_load_state("domcontentloaded", timeout=45000)
                page.wait_for_timeout(800)
                preflight.wait_for_google_challenge(
                    page, allow_manual=not headless,
                    context="recorded Maps transition",
                    evidence_dir=destination.parent,
                )
            elif action.action_type == "scroll":
                if action.target_evidence_id in {"target.rank", "competitor.rank"}:
                    wanted_name = (bundle.target.name if action.target_evidence_id == "target.rank"
                                   else bundle.competitor.name)
                    if action.target_evidence_id == "target.rank":
                        fresh_results = _fresh_cards(page, bundle.target.name)
                        centered = preflight.reveal_target_card(page, bundle.target.name)
                        fresh_results = preflight.merge_result_cards(
                            fresh_results, centered, preserve_boxes=False,
                        )
                        revalidate_visible_results(bundle, fresh_results)
                        revalidated = True
                        found = True
                    else:
                        found = page.evaluate("""async (targetName) => {
                      const norm = (v) => String(v || '').toLowerCase().replaceAll('&',' and ').replace(/[^a-z0-9]+/g,' ').trim();
                      const feed = document.querySelector('[role=feed]');
                      for (let attempt = 0; attempt < 24; attempt += 1) {
                        const card = [...document.querySelectorAll('[role=feed] [role=article]')].find((item) => {
                          const link = item.querySelector('a[href*="/maps/place/"]');
                          const candidate = norm(link?.getAttribute('aria-label') || link?.textContent);
                          return candidate === norm(targetName) || candidate.startsWith(norm(targetName) + ' ');
                        });
                        if (card) {
                          card.scrollIntoView({block:'center',inline:'nearest',behavior:'smooth'});
                          await new Promise((resolve) => setTimeout(resolve, 650));
                          return true;
                        }
                        if (!feed) return false;
                        feed.scrollBy({top:Math.max(500,feed.clientHeight*.72),behavior:'smooth'});
                        await new Promise((resolve) => setTimeout(resolve, 420));
                      }
                      return false;
                    }""", wanted_name)
                    if not found:
                        raise RevalidationError(f"{wanted_name} disappeared before rank proof")
                else:
                    page.evaluate("""async ({delta, duration}) => {
                      const target = document.querySelector('[role=feed]') || document.scrollingElement;
                      if (!target) return;
                      const start = target.scrollTop; const began = performance.now();
                      await new Promise((resolve) => {
                        const frame = (now) => {
                          const p = Math.min(1, (now - began) / duration);
                          const eased = 1 - Math.pow(1 - p, 3);
                          target.scrollTop = start + delta * eased;
                          if (p < 1) requestAnimationFrame(frame); else resolve();
                        }; requestAnimationFrame(frame);
                      });
                    }""", {
                        "delta": int(action.value.get("delta_y", 500)),
                        "duration": int((action.end_seconds - action.start_seconds) * 1000),
                    })
                    page.wait_for_timeout(int(action.settle_ms))
            elif action.action_type == "move":
                if action.value.get("destination") == "search":
                    page.goto(preflight.maps_search_url(bundle.query),
                              wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(650)
                    preflight.wait_for_google_challenge(
                        page, allow_manual=not headless,
                        context="recorded CTA search",
                        evidence_dir=destination.parent,
                    )
                page.mouse.move(520, 420, steps=18)
            elif action.action_type == "click" and action.value.get("destination") == "profile":
                link = page.get_by_role(
                    "link", name=re.compile(re.escape(bundle.target.name), re.I)
                ).first
                if link.count() and link.is_visible():
                    link.click()
                    page.wait_for_load_state("domcontentloaded", timeout=45000)
                else:
                    raise RevalidationError("prospect profile click target drifted")
                page.wait_for_timeout(700)
                preflight.wait_for_google_challenge(
                    page, allow_manual=not headless,
                    context="recorded prospect profile",
                    evidence_dir=destination.parent,
                )
                profile = page.evaluate(preflight._PROFILE_JS)
                observed = preflight.classify_website_link(profile.get("website_url"), None)
                if bundle.target.website_state == "missing_link" and observed != "missing_link":
                    raise RevalidationError("website claim cannot be shown in fresh browser")
            elif action.action_type == "click" and action.value.get("destination") == "website":
                href = bundle.target.website_url
                if not href:
                    raise RevalidationError("verified website disappeared before performance")
                website_link = page.locator(f'a[href^="{href}"]').first
                if website_link.count() and website_link.is_visible():
                    website_link.click()
                    page.wait_for_load_state("domcontentloaded", timeout=45000)
                else:
                    page.goto(href, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(action.settle_ms)
            elif action.action_type in {"zoom", "spotlight", "hold"} and action.target_box:
                box = action.target_box
                page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, steps=18)
            trace_events.append(_capture_trace_event(
                page, action, bundle, started, trace_dir, actual_timestamp
            ))
        if not revalidated:
            raise RevalidationError("recorded performance never revalidated visible Maps results")
        _wait_until(started, manifest.duration_seconds, page)
        video = page.video
        page.close()
        raw_video = Path(video.path())
        if owned_context:
            owned_manager.__exit__(None, None, None)
            owned_manager = None
    finally:
        if not page.is_closed():
            page.close()
        if owned_manager is not None:
            owned_manager.__exit__(None, None, None)
    if raw_video is None or not raw_video.is_file():
        raise RuntimeError("Patchright did not produce a browser recording")
    destination.parent.mkdir(parents=True, exist_ok=True)
    process = runner([
        "ffmpeg", "-y", "-i", str(raw_video), "-an", "-r", "30",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(destination),
    ], capture_output=True, text=True, timeout=600)
    if process.returncode != 0:
        raise RuntimeError("browser video conversion failed: " + process.stderr[-1200:])
    capture_browser.write_runtime_manifest(
        destination.parent / "browser-runtime.json", session.runtime,
        recording_path=destination,
    )
    if owned_context:
        shutil.rmtree(record_dir, ignore_errors=True)
    trace = PerformanceTrace(
        tuple(trace_events), verified_target_site=bundle.target.website_url,
        capture_entrypoint=entrypoint,
    )
    trace.write(trace_path or destination.parent / "performance-trace.json")
    return destination
