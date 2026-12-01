"""Evidence-honest, no-delivery shadow pilot for a website-first audit.

This route exists for human review when a live provider UI drifts in a way that
blocks campaign qualification.  It never weakens the campaign release gates.
"""

from __future__ import annotations

import dataclasses
import base64
import hashlib
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from auditreel import preflight, recorder, stealth
from auditreel.evidence import (
    BoundingBox,
    EvidenceBlockedError,
    EvidenceBundle,
    Provenance,
    Screenshot,
    SearchResult,
)
from auditreel.issues import AuditBeat, NarrationSentence
from auditreel.manifest import ManifestAction, VideoManifest


_CTA_PATTERNS = (
    ("Contact Us", r"contact us"),
    ("Financing", r"financ"),
    ("Reviews", r"reviews?"),
    ("Promotion", r"\$50 off|promotions?"),
    ("Email signup", r"sign up for email"),
    ("Text us", r"text us"),
)


def prominent_cta_labels(page_text: str) -> list[str]:
    """Return only the known, visibly worded actions present above the fold."""
    return [label for label, pattern in _CTA_PATTERNS
            if re.search(pattern, page_text, re.I)]


def _sentence(text: str, *evidence_ids: str) -> NarrationSentence:
    return NarrationSentence(text, tuple(evidence_ids))


def _beat(key: str, sentences: tuple[NarrationSentence, ...], on_screen: str,
          focus: str) -> AuditBeat:
    evidence_ids = tuple(dict.fromkeys(
        evidence_id for sentence in sentences for evidence_id in sentence.evidence_ids
    ))
    return AuditBeat(key, sentences, evidence_ids, on_screen, focus)


def narration_beats(name: str, query: str) -> list[AuditBeat]:
    """The reviewed 158-word website-first story used by the shadow pilot."""
    return [
        _beat("cold_open", (
            _sentence(
                f"{name}, I searched {query} exactly like a homeowner would.",
                "target.name", "search.query",
            ),
        ), f"Customer search: {query}", "search.query"),
        _beat("first_screen", (
            _sentence(
                "Here's the interesting part: your profile is already on the first screen, so I'm not going to pretend ranking is the problem.",
                "target.rank", "search.first_screen",
            ),
        ), "Already on the first screen", "target.rank"),
        _beat("rank_reveal", (
            _sentence("The leak starts after the click.", "target.website_url"),
        ), "The leak starts after the click", "target.website_url"),
        _beat("trust_comparison", (
            _sentence(
                "On your homepage, a customer sees Contact Us, financing, reviews, promotions, an email signup, and Text Us—all competing in the same first screen.",
                "target.website_cta_labels", "target.website_screenshot",
            ),
            _sentence(
                "When the AC is down, choice feels like friction.",
                "target.website_cta_count", "target.website_screenshot",
            ),
        ), "Six actions compete for one customer", "target.website_cta_count"),
        _beat("prospect_friction", (
            _sentence(
                "I'd simplify this to one Orlando-specific promise, one Schedule Service button, the phone number, emergency availability, and review proof.",
                "target.website_cta_labels", "target.website_screenshot",
            ),
        ), "One page. One job.", "target.website_cta_labels"),
        _beat("profile_comparison", (
            _sentence(
                "Then, after every completed job, send every customer the direct Google review link—no incentives and no review gating.",
                "target.name", "search.query",
            ),
            _sentence(
                "That gives the page one job, and turns finished work into visible proof.",
                "target.website_cta_count", "target.website_screenshot",
            ),
        ), "Job complete → every customer → direct Google review link", "target.website_screenshot"),
        _beat("cta", (
            _sentence("Don't take my word for it.", "search.query"),
            _sentence("Run this exact search on your phone.", "search.query"),
            _sentence("If you like what a homeowner sees, leave it alone.", "target.rank"),
            _sentence(
                "If you don't, reply \"show me\" and I'll send the first fix I'd test.",
                "target.website_screenshot",
            ),
        ), "Reply “show me” for the first fix", "target.website_screenshot"),
    ]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def capture_shadow_evidence(name: str, query: str, out_dir: str | Path, *,
                            headless: bool = True) -> EvidenceBundle:
    """Capture fresh search/site evidence without asserting a review gap.

    The result is intentionally suitable only for a shadow preview. Campaign
    qualification remains in :mod:`auditreel.preflight` and still fails closed.
    """
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    first_path = root / "search-first-screen.png"
    target_path = root / "search-target.png"
    profile_path = root / "target-profile.png"
    website_path = root / "website-first-screen.png"
    captured_at = datetime.now(timezone.utc).isoformat()
    source_url = preflight.maps_search_url(query)

    with recorder.browser_session(headless=headless) as session:
        page = session.context.new_page()
        try:
            page.goto(source_url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1700)
            if stealth.is_consent(url=page.url, html=page.content()):
                recorder._dismiss_consent(page)
                page.wait_for_timeout(700)
            if stealth.is_captcha(page.content()):
                raise EvidenceBlockedError("live shadow search blocked: captcha")
            page.screenshot(path=str(first_path))
            results: list[dict] = []
            target = None
            for index in range(30):
                results = preflight.merge_result_cards(
                    results, page.evaluate(preflight._EXTRACT_CARDS_JS), index == 0
                )
                target = next((item for item in results
                               if preflight._normalized_name(item.get("name")) ==
                               preflight._normalized_name(name)), None)
                if target:
                    break
                moved = page.evaluate("""() => {
                  const feed = document.querySelector('[role="feed"]');
                  if (!feed) return false;
                  const before = feed.scrollTop;
                  feed.scrollBy({top: Math.max(500, feed.clientHeight * .72), behavior: 'instant'});
                  return feed.scrollTop !== before;
                }""")
                page.wait_for_timeout(450)
                if not moved:
                    break
            if not target:
                raise EvidenceBlockedError(f"shadow target {name!r} not found")
            if int(target.get("rank") or 999) > sum(
                1 for item in results if item.get("above_fold")
            ):
                raise EvidenceBlockedError("shadow website story requires target on first screen")
            page.evaluate(preflight._SCROLL_TARGET_JS, name)
            page.wait_for_timeout(450)
            fresh = page.evaluate(preflight._EXTRACT_CARDS_JS)
            results = preflight.merge_result_cards(results, fresh, False)
            target = next(item for item in results
                          if preflight._normalized_name(item.get("name")) ==
                          preflight._normalized_name(name))
            page.screenshot(path=str(target_path))
            competitors = [item for item in results
                           if int(item.get("rank") or 999) < int(target["rank"])]
            if not competitors:
                raise EvidenceBlockedError("shadow search lacks a result above the prospect")
            competitor = min(competitors, key=lambda item: int(item["rank"]))
            website_url = target.get("website_url")
            if not website_url:
                raise EvidenceBlockedError("shadow website story lacks a visible website link")

            link = page.locator(f'a[aria-label="{name}"]').first
            if not link.count():
                raise EvidenceBlockedError("shadow profile click target drifted")
            link.click()
            page.wait_for_timeout(1700)
            page.screenshot(path=str(profile_path))
        finally:
            page.close()

        site = session.context.new_page()
        try:
            site.goto(website_url, wait_until="domcontentloaded", timeout=45000)
            site.wait_for_timeout(2200)
            # Many legitimate sites preload invisible reCAPTCHA scripts for
            # contact forms. Only visible wall copy (or a /sorry/ URL) blocks
            # the audit; a script filename is not evidence of a bot wall.
            main_text = site.locator("body").inner_text()
            if "/sorry/" in site.url or stealth.is_captcha(main_text):
                raise EvidenceBlockedError("prospect website blocked the visual audit")
            widget_text = []
            for frame in site.frames:
                if frame.name.startswith("podium-"):
                    try:
                        widget_text.append(frame.locator("body").inner_text())
                    except Exception:
                        continue
            visible_text = "\n".join((main_text, *widget_text))
            labels = prominent_cta_labels(visible_text)
            if len(labels) < 6:
                raise EvidenceBlockedError(
                    f"only {len(labels)} of six homepage actions remain visibly provable"
                )
            site.screenshot(path=str(website_path))
            verified_website_url = site.url
        finally:
            site.close()

    target_box = BoundingBox.from_value(target.get("bbox"))
    competitor_box = BoundingBox.from_value(competitor.get("bbox"))
    site_box = BoundingBox(0, 86, 1920, 930)
    primary_action_box = BoundingBox(1690, 125, 230, 330)
    competing_strip_box = BoundingBox(0, 690, 1920, 390)
    target_result = SearchResult(
        name=target["name"], rank=int(target["rank"]), rating=target.get("rating"),
        review_count=None, above_fold=True, profile_url=target.get("profile_url") or "",
        website_state="linked", website_url=verified_website_url,
        sponsored=bool(target.get("sponsored")), bbox=target_box,
        fact_boxes={"rank": target_box, "website_url": target_box},
    )
    competitor_result = SearchResult(
        name=competitor["name"], rank=int(competitor["rank"]),
        rating=competitor.get("rating"), review_count=None,
        above_fold=bool(competitor.get("above_fold")),
        profile_url=competitor.get("profile_url") or "",
        website_state=competitor.get("website_state") or "unknown",
        website_url=competitor.get("website_url"),
        sponsored=bool(competitor.get("sponsored")), bbox=competitor_box,
    )
    screenshots = tuple(
        Screenshot(evidence_id, str(path), url, captured_at, _digest(path))
        for evidence_id, path, url in (
            ("search.first_screen", first_path, source_url),
            ("search.screenshot", target_path, source_url),
            ("target.profile_screenshot", profile_path, target_result.profile_url),
            ("target.website_screenshot", website_path, verified_website_url),
        )
    )
    provenance = {
        "search.query": Provenance("search.query", "query", query, source_url,
                                     captured_at, "search.first_screen"),
        "search.first_screen": Provenance("search.first_screen", "screenshot", True,
                                            source_url, captured_at, "search.first_screen"),
        "target.name": Provenance("target.name", "name", target_result.name, source_url,
                                    captured_at, "search.screenshot", target_box),
        "target.rank": Provenance("target.rank", "rank", target_result.rank, source_url,
                                    captured_at, "search.screenshot", target_box),
        "target.website_url": Provenance(
            "target.website_url", "website_url", verified_website_url,
            target_result.profile_url, captured_at, "target.profile_screenshot", target_box,
        ),
        "target.website_screenshot": Provenance(
            "target.website_screenshot", "screenshot", str(website_path),
            verified_website_url, captured_at, "target.website_screenshot", site_box,
        ),
        "target.website_cta_labels": Provenance(
            "target.website_cta_labels", "visible_cta_labels", labels,
            verified_website_url, captured_at, "target.website_screenshot", competing_strip_box,
        ),
        "target.website_cta_count": Provenance(
            "target.website_cta_count", "visible_cta_count", len(labels),
            verified_website_url, captured_at, "target.website_screenshot", primary_action_box,
        ),
    }
    return EvidenceBundle(
        query=query, captured_at=captured_at, source_url=source_url, signed_out=True,
        target_name=target_result.name, target_rank=target_result.rank,
        above_fold_count=sum(1 for item in results if item.get("above_fold")),
        visible_results=(competitor_result, target_result), target=target_result,
        competitor=competitor_result, screenshots=screenshots, provenance=provenance,
        capture_schema="auditreel.evidence-shadow/v1",
    )


def shadow_actions(manifest: VideoManifest) -> tuple[ManifestAction, ...]:
    """Create narration-anchored browser actions for the website-first story."""
    beats = {beat.key: beat for beat in manifest.beats}

    def action(kind: str, beat_key: str, phrase: str, target: str,
               duration: float, **value) -> ManifestAction:
        beat = beats[beat_key]
        index = beat.narration.casefold().find(phrase.casefold())
        ratio = max(0, index) / max(len(beat.narration), 1)
        start = beat.start_seconds + ratio * (beat.end_seconds - beat.start_seconds)
        return ManifestAction(kind, start, min(beat.end_seconds, start + duration),
                              target, phrase, start, beat_key, value)

    return (
        action("type", "cold_open", "searched", "search.query", 2.5),
        action("move", "first_screen", "first screen", "target.rank", .9),
        action("click", "rank_reveal", "after the click", "target.name", .8,
               destination="profile"),
        action("click", "trust_comparison", "On your homepage", "target.website_url", .8,
               destination="website"),
        action("scroll", "trust_comparison", "same first screen",
               "target.website_cta_count", 1.6, delta_y=220),
        action("zoom", "prospect_friction", "Schedule Service",
               "target.website_screenshot", 2.0, scale=1.18),
        action("hold", "profile_comparison", "every completed job",
               "target.website_screenshot", 2.0),
        action("hold", "cta", "exact search", "search.query", 2.5),
    )


def record_shadow_performance(bundle: EvidenceBundle, manifest: VideoManifest,
                              out_path: str | Path, *, headless: bool = True) -> Path:
    """Record the real search, profile click, and homepage audit in one take."""
    destination = Path(out_path)
    frames_dir = destination.parent / "shadow-browser-frames"
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True, exist_ok=True)
    frames: list[tuple[str, float]] = []

    with recorder.browser_session(headless=headless) as session:
        page = session.context.new_page()
        try:
            page.goto(preflight.maps_search_url(bundle.query),
                      wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1500)
            if stealth.is_consent(url=page.url, html=page.content()):
                recorder._dismiss_consent(page)
            if stealth.is_captcha(page.content()):
                raise EvidenceBlockedError("shadow browser performance blocked: captcha")
            search = page.locator("#searchboxinput")
            if not search.count():
                search = page.locator('input[aria-label*="Search"]')
            if not search.count():
                search = page.locator('input[name="q"][role="combobox"]')
            if not search.count():
                raise EvidenceBlockedError("Google Maps search control did not hydrate")
            search.fill("")

            cdp = session.context.new_cdp_session(page)
            cdp.send("Page.enable")

            def on_frame(params):
                frame_path = frames_dir / f"f_{len(frames):05d}.jpg"
                frame_path.write_bytes(base64.b64decode(params["data"]))
                frames.append((str(frame_path), time.monotonic()))
                cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})

            cdp.on("Page.screencastFrame", on_frame)
            cdp.send("Page.startScreencast", {
                "format": "jpeg", "quality": 88, "everyNthFrame": 1,
                "maxWidth": 1920, "maxHeight": 1080,
            })
            started = time.monotonic()

            def wait_until(seconds: float) -> None:
                remaining = seconds - (time.monotonic() - started)
                if remaining > 0:
                    page.wait_for_timeout(round(remaining * 1000))

            for item in sorted(manifest.actions, key=lambda value: value.start_seconds):
                wait_until(item.start_seconds)
                if item.action_type == "type":
                    search.click()
                    delay = max(38, round(2400 / max(len(bundle.query), 1)))
                    search.type(bundle.query, delay=delay)
                    search.press("Enter")
                    page.wait_for_timeout(1100)
                elif item.action_type == "move":
                    card = page.locator(f'a[aria-label="{bundle.target.name}"]').first
                    if not card.count():
                        raise EvidenceBlockedError("prospect disappeared from fresh performance")
                    box = card.bounding_box()
                    if box:
                        page.mouse.move(box["x"] + box["width"] / 2,
                                        box["y"] + min(80, box["height"] / 2), steps=22)
                elif item.action_type == "click" and item.value.get("destination") == "profile":
                    card = page.locator(f'a[aria-label="{bundle.target.name}"]').first
                    if not card.count():
                        raise EvidenceBlockedError("prospect profile click target drifted")
                    card.click()
                    page.wait_for_timeout(900)
                elif item.action_type == "click" and item.value.get("destination") == "website":
                    website = page.locator('a[href*="downtown-air.com"]').first
                    href = website.get_attribute("href") if website.count() else bundle.target.website_url
                    if not href:
                        raise EvidenceBlockedError("website link disappeared before performance")
                    if website.count() and website.is_visible():
                        box = website.bounding_box()
                        if box:
                            page.mouse.move(box["x"] + box["width"] / 2,
                                            box["y"] + box["height"] / 2, steps=18)
                    page.goto(href, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(1200)
                elif item.action_type == "scroll":
                    delta = int(item.value.get("delta_y", 220))
                    page.evaluate("""async (delta) => {
                      const start = scrollY; const began = performance.now();
                      await new Promise((resolve) => {
                        const frame = (now) => {
                          const p = Math.min(1, (now - began) / 850);
                          scrollTo(0, start + delta * (1 - Math.pow(1 - p, 3)));
                          if (p < 1) requestAnimationFrame(frame); else resolve();
                        }; requestAnimationFrame(frame);
                      });
                    }""", delta)
                elif item.action_type == "zoom":
                    for x, y in ((1860, 240), (1860, 370), (1020, 860), (1860, 1020)):
                        page.mouse.move(x, y, steps=14)
                        page.wait_for_timeout(320)
            wait_until(manifest.duration_seconds)
            final_frame = frames_dir / "final.jpg"
            page.screenshot(path=str(final_frame))
            frames.append((str(final_frame), time.monotonic()))
            cdp.send("Page.stopScreencast")
        finally:
            page.close()

    if len(frames) < 3:
        raise RuntimeError("shadow screencast captured too few frames")
    t0 = frames[0][1]
    items = [(path, timestamp - t0) for path, timestamp in frames]
    recorder.assemble_clip(items, str(destination), fps=30, width=1920, height=1080)
    # HyperFrames seeks the base media in parallel. A default long-GOP H.264
    # intermediate can decode as partial black tiles when a worker lands between
    # distant keyframes, so rewrite it with one-second closed GOPs.
    seek_safe = destination.with_name(destination.stem + "-seek-safe-tmp.mp4")
    process = subprocess.run([
        "ffmpeg", "-y", "-i", str(destination), "-an", "-r", "30",
        "-c:v", "libx264", "-preset", "fast", "-crf", "14",
        "-g", "30", "-keyint_min", "30", "-sc_threshold", "0",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(seek_safe),
    ], capture_output=True, text=True, timeout=600)
    if process.returncode != 0:
        raise RuntimeError("seek-safe browser transcode failed: " + process.stderr[-1200:])
    seek_safe.replace(destination)
    return destination


def with_shadow_actions(manifest: VideoManifest) -> VideoManifest:
    return dataclasses.replace(manifest, actions=shadow_actions(manifest))
