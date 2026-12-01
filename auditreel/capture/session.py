# @status: green — the browser moves a capture run makes, without a run baked in
# @issues: none
# @todo: none
#
# These were inline in a script named after one prospect, which made the second run a
# copy-paste of the first. Copy-paste is how a reel ends up narrating one business over
# another's footage, so they live here now, taking their run directory as an argument.
#
# Two things are captured that the Example run had to measure by hand afterwards:
#
#   event marks   Wall-clock stamps for what happened when. Beat sources need to know
#                 that typing started at raw 2.9s and the prospect's profile opened at
#                 74.0s. Reading those off a contact sheet frame by frame worked once
#                 and does not scale, and a beat pointed at the wrong second shows the
#                 competitor's profile while the voice describes the prospect's.
#
#   add-website   The prospect's missing website control has no DOM box, because the
#   box         element is not there. But Google's own "Add website" row IS there, in
#                 the same panel, and it is the thing worth circling. Measuring it from
#                 a video frame in an image viewer is not a method anyone should repeat.

"""Reusable browser moves for a capture session."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from auditreel.capture import performance

# Exit codes, so the caller can tell "stop and tell the operator" from "it worked".
OK, SIGNED_IN, CAPTCHA, NO_COMPETITOR, NOT_COMPARABLE, ABSENCE_LOST = 0, 2, 3, 4, 5, 6

EXTRACT_JS = r"""
() => {
  const out = [];
  const seen = new Set();
  document.querySelectorAll('#search a h3, #rso a h3').forEach(h3 => {
    const a = h3.closest('a');
    if (!a || !a.href || a.href.startsWith('javascript')) return;
    if (seen.has(a.href)) return;
    seen.add(a.href);
    const block = h3.closest('[data-hveid], [data-ved]') || a.parentElement;
    const txt = (block ? block.innerText : '').slice(0, 400);
    out.push({
      name: h3.innerText.trim(),
      url: a.href,
      snippet: txt,
      is_sponsored: /(^|\s)(Sponsored|Ad)\b/.test(txt.slice(0, 40)),
    });
  });
  return out;
}
"""

# The profile action row is the negative-evidence surface: we assert the Website control
# is absent while its peers (Directions, Save, Call) are present. "The button is missing"
# and "the page did not finish loading" look identical without that, which is exactly how
# a false friction claim gets made.
#
# add_website_box is the positive half of the negative: Google offering to add the
# website it cannot find is the strongest single frame the reel has.
ACTION_ROW_JS = r"""
() => {
  const rect = el => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return null;
    return {x: r.x, y: r.y, width: r.width, height: r.height};
  };
  const labels = [...document.querySelectorAll('button, a')]
    .map(el => (el.getAttribute('aria-label') || el.innerText || '').trim())
    .filter(Boolean);
  const has = re => labels.some(l => re.test(l));
  const websiteEl = [...document.querySelectorAll(
    'a[data-item-id="authority"], a[aria-label*="Website"]')][0];
  const addWebsiteEl = [...document.querySelectorAll('button, a')]
    .find(el => /^add website/i.test(
      (el.getAttribute('aria-label') || el.innerText || '').trim()));
  return {
    website_control_present: !!websiteEl,
    website_box: rect(websiteEl),
    add_website_box: rect(addWebsiteEl),
    peer_controls: {
      directions: has(/Directions/i), save: has(/^Save/i),
      call: has(/Call|Phone/i), share: has(/Share/i),
    },
    rating_text: (document.querySelector('[role="img"][aria-label*="star"]')
                  ?.getAttribute('aria-label')) || null,
    reviews_text: [...document.querySelectorAll('button, span')]
      .map(e => e.innerText || '').find(t => /\breviews?\b/i.test(t)) || null,
    title: document.querySelector('h1')?.innerText || null,
  };
}
"""


def log(msg: str) -> None:
    print(f"[capture] {msg}", flush=True)


def checkpoint(run_dir: Path, name: str, payload: Any) -> Path:
    path = Path(run_dir) / f"checkpoint-{name}.json"
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    log(f"checkpoint -> {path.name}")
    return path


def mark(page, evidence: dict, name: str) -> float:
    """Stamp what just happened, on the page's own clock.

    The page clock is the one the sync flashes are on, so a mark converts to a raw
    recording second through the same timebase and needs no separate calibration.
    """
    at = page.evaluate("() => Date.now()")
    evidence.setdefault("event_marks", {})[name] = at
    return at


def challenged(page) -> bool:
    url = page.url
    if "/sorry/" in url or "captcha" in url.lower():
        return True
    body = page.evaluate("() => document.body.innerText.slice(0, 400)").lower()
    return "unusual traffic" in body or "not a robot" in body


def signed_out(page) -> bool:
    return bool(page.evaluate(
        "() => !document.querySelector('[aria-label*=\"Google Account\"]')"))


def perform_typing(page, steps) -> None:
    """Replay the timing plan keystroke by keystroke. Never fakes a typo."""
    box = page.locator('textarea[name="q"], input[name="q"]').first
    box.click()
    for step, wait_ms in performance.iter_delays(steps):
        if wait_ms:
            page.wait_for_timeout(wait_ms)
        if step.action == "type":
            box.type(step.detail, delay=0)
        elif step.action == "submit":
            page.keyboard.press("Enter")


def perform_scroll(page, seed: str) -> None:
    steps = performance.scroll_plan(
        total_scroll_px=2600, viewport_px=1080, seed=seed)
    for step, wait_ms in performance.iter_delays(steps):
        if wait_ms:
            page.wait_for_timeout(min(wait_ms, 1200))
        if step.action in ("scroll", "back_scroll"):
            page.mouse.wheel(0, step.value)
