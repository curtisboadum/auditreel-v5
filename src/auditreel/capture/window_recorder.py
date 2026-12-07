# @status: green, covered by tests/test_recorder.py (smoke)
# @issues: none
# @todo: none

"""Screen-record each web scene with Patchright Chromium, or fall back to a still.

Headful Chromium (1920x1080, deviceScaleFactor=2) navigates to the scene URL,
dismisses a Google consent wall if present, and, unless a CAPTCHA / unusual-
traffic wall is detected, runs a humanized eased scroll while capturing frames
via CDP ``Page.startScreencast``. Frames (JPEG + receipt timestamps) are
assembled into a 30fps CFR clip with ffmpeg's concat demuxer.

Anything that goes wrong, a block, a nav timeout, a screencast failure, degrades
to a single full-viewport screenshot (``kind == "still"``) that compose turns into
a Ken-Burns clip, so the video always ships.
"""

from __future__ import annotations

import base64
import logging
import os
import re
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass

from auditreel.capture import browser as capture_browser
from auditreel.capture import stealth

log = logging.getLogger(__name__)

VIEWPORT = {"width": 1920, "height": 1080}


@dataclass
class RecordResult:
    path: str
    kind: str            # "clip" | "still"
    blocked: str | None = None  # "captcha" | "consent" | None


# --- live listing stats (render-time fact freshness) -----------------------

# Google Maps renders the rating and review count together, e.g. the rating
# button's aria-label "4.5 stars 201 Reviews" or the header "4.5(201)".
_COLOCATED = (
    re.compile(r"(\d(?:\.\d)?)\s*stars?\s*([\d,]{1,9})\s*reviews?", re.I),
    re.compile(r"(\d\.\d)\s*\(\s*([\d,]{1,9})\s*\)"),
)
_RATING = re.compile(r"(\d\.\d)\s*stars?", re.I)
_COUNT = re.compile(r"([\d,]{1,9})\s*reviews?", re.I)


def _to_int(value):
    try:
        n = int(str(value).replace(",", ""))
        return n if 1 <= n <= 9_999_999 else None
    except (TypeError, ValueError):
        return None


def _to_rating(value):
    try:
        r = float(value)
        return r if 1.0 <= r <= 5.0 else None
    except (TypeError, ValueError):
        return None


_DOMAIN = re.compile(
    r"\b([a-z0-9][a-z0-9-]{2,}\.(?:com|net|org|co|io|us|biz|info|co\.uk))\b", re.I)
_SKIP_DOMAINS = ("google.", "gstatic", "googleapis", "schema.org", "w3.org",
                 "example.", "goo.gl", "youtube.", "facebook.", "instagram.", "maps.")


def extract_listing_website(text, name=None):
    """Pull the business's own website domain off its listing, or None.

    Requires the domain root to share a real word (>=4 chars) with the business
    name, so a stale "no website" audit is only overturned by a site that is
    plausibly the lead's own (not a neighbour's on the map).
    """
    if not text:
        return None
    name_tokens = [t for t in re.findall(r"[a-z]+", (name or "").lower()) if len(t) >= 4]
    for m in _DOMAIN.finditer(text):
        domain = m.group(1).lower()
        if any(s in domain for s in _SKIP_DOMAINS):
            continue
        root = domain.split(".")[0]
        if name_tokens and not any(t in root for t in name_tokens):
            continue
        return domain
    return None


def extract_listing_stats(text) -> dict:
    """Pull ``{rating, review_count}`` out of a listing page's text/aria-labels.

    Prefers the co-located rating+count pattern (the listing header), which is far
    more reliable than free-standing numbers elsewhere on a busy map. Missing or
    implausible values are simply omitted, so a caller keeps its stored value.
    """
    out = {}
    if not text:
        return out
    for pat in _COLOCATED:
        m = pat.search(text)
        if m:
            rating, count = _to_rating(m.group(1)), _to_int(m.group(2))
            if rating is not None:
                out["rating"] = rating
            if count is not None:
                out["review_count"] = count
            if out:
                return out
    mr = _RATING.search(text)
    if mr and _to_rating(mr.group(1)) is not None:
        out["rating"] = _to_rating(mr.group(1))
    mc = _COUNT.search(text)
    if mc and _to_int(mc.group(1)) is not None:
        out["review_count"] = _to_int(mc.group(1))
    return out


# --- pure frame assembly ---------------------------------------------------

def frames_to_concat(items, tail_dur=0.2) -> str:
    """Build ffmpeg concat-demuxer text from ``[(path, timestamp), ...]``.

    Per-frame duration is the gap to the next frame's timestamp; the final frame
    is repeated so the demuxer honors its (tail) duration.
    """
    if not items:
        raise ValueError("no frames to assemble")
    # Absolute paths: the concat demuxer resolves relative `file` entries against
    # the concat list's own directory, which would double a relative out/ path.
    items = sorted(((os.path.abspath(p), ts) for p, ts in items), key=lambda it: it[1])
    lines = []
    for i, (path, ts) in enumerate(items):
        if i + 1 < len(items):
            dur = max(0.001, items[i + 1][1] - ts)
        else:
            dur = tail_dur
        lines.append(f"file '{path}'")
        lines.append(f"duration {dur:.3f}")
    # Repeat last file so its duration applies.
    lines.append(f"file '{items[-1][0]}'")
    return "\n".join(lines) + "\n"


def assemble_clip(items, out_mp4, fps=30, width=1920, height=1080, crf=12):
    """Assemble screencast frames into a 30fps CFR mp4.

    Encoded near-lossless (crf 12) because compose re-encodes this clip: keeping
    the intermediate high-quality means compose's pass is the only meaningfully
    lossy generation, while the file stays reusable for --resume.
    """
    import subprocess

    list_path = out_mp4 + ".concat.txt"
    with open(list_path, "w") as fh:
        fh.write(frames_to_concat(items))
    args = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_path,
        "-vf", f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase,"
               f"crop={width}:{height},setsar=1",
        "-r", str(fps), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", str(crf),
        out_mp4,
    ]
    proc = subprocess.run(args, capture_output=True, text=True, timeout=300)
    os.unlink(list_path)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise RuntimeError(f"clip assembly failed:\n{tail}")
    return out_mp4


# --- browser session -------------------------------------------------------

@dataclass
class _Session:
    playwright: object
    browser: object
    context: object
    headless: bool
    runtime: capture_browser.BrowserRuntime


@contextmanager
def browser_session(headless=False, device_scale_factor=2, user_data_dir=None,
                    browser_channel=None, record_video_dir=None,
                    record_video_size=None, *,
                    provider=capture_browser.PROVIDER,
                    profile_kind="ephemeral", signed_out_required=False,
                    humanize=False):
    """Open the required isolated Patchright context for 1080p capture."""
    runtime = capture_browser.require_runtime(
        provider, browser_channel, humanize, signed_out_required, profile_kind,
    )
    from patchright.sync_api import sync_playwright

    context_options = {}
    if record_video_dir:
        os.makedirs(record_video_dir, exist_ok=True)
        context_options["record_video_dir"] = str(record_video_dir)
        context_options["record_video_size"] = record_video_size or VIEWPORT
    lock_manager = (
        capture_browser.profile_lock(user_data_dir) if user_data_dir
        else nullcontext()
    )
    with lock_manager:
        playwright = sync_playwright().start()
        browser = None
        context = None
        try:
            if user_data_dir:
                os.makedirs(user_data_dir, mode=0o700, exist_ok=True)
                if profile_kind == capture_browser.CONSUMER_MAPS_LANE:
                    os.chmod(user_data_dir, 0o700)
                launch_options = {
                    "headless": headless,
                    "viewport": VIEWPORT,
                    "device_scale_factor": device_scale_factor,
                    "locale": "en-US",
                    **context_options,
                }
                if browser_channel is not None:
                    launch_options["channel"] = browser_channel
                try:
                    context = playwright.chromium.launch_persistent_context(
                        str(user_data_dir), **launch_options,
                    )
                except Exception as exc:
                    raise RuntimeError(
                        f"isolated AuditReel {profile_kind} profile could not be launched"
                    ) from exc
                browser = context.browser
            else:
                launch_options = {"headless": headless}
                if browser_channel is not None:
                    launch_options["channel"] = browser_channel
                browser = playwright.chromium.launch(**launch_options)
                context = browser.new_context(
                    viewport=VIEWPORT, device_scale_factor=device_scale_factor,
                    locale="en-US", **context_options,
                )
            yield _Session(playwright, browser, context, headless, runtime)
        finally:
            try:
                if context is not None:
                    context.close()
                if browser is not None and not user_data_dir:
                    browser.close()
            finally:
                playwright.stop()


# --- scene recording -------------------------------------------------------

_SCROLL_JS = """async (ms) => {
  const docH = () => Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
  const maxScroll = Math.max(1, docH() - window.innerHeight);
  const start = performance.now();
  return new Promise(resolve => {
    function frame(now) {
      const p = Math.min(1, (now - start) / ms);
      // Continuous eased travel that keeps the page moving for the WHOLE scene
      // (the screencast only emits frames on visual change): glide down over the
      // first ~65%, then drift partway back up. A 1px wobble guarantees a repaint
      // even on very short pages so frames never stall.
      let target;
      if (p < 0.65) target = maxScroll * (p / 0.65);
      else target = maxScroll * (1 - 0.5 * ((p - 0.65) / 0.35));
      const wobble = (Math.floor(now / 33) % 2);
      window.scrollTo(0, Math.round(target) + wobble);
      if (p < 1) requestAnimationFrame(frame); else resolve();
    }
    requestAnimationFrame(frame);
  });
}"""


def _dismiss_consent(page):
    for selector in stealth.CONSENT_ACCEPT_SELECTORS:
        try:
            btn = page.query_selector(selector)
            if btn:
                btn.click(timeout=2000)
                page.wait_for_timeout(600)
                return True
        except Exception as exc:
            log.debug("consent selector %s did not click: %s", selector, exc)
            continue
    return False


def _fallback_still(page, out_dir, key, blocked=None):
    png = os.path.join(out_dir, f"scene_{key}.png")
    try:
        page.screenshot(path=png)
    except Exception as exc:
        # Last-resort placeholder so compose still has an input.
        log.warning("screenshot fallback failed for scene %s (%s); using placeholder", key, exc)
        from PIL import Image
        Image.new("RGB", (VIEWPORT["width"], VIEWPORT["height"]), (14, 17, 22)).save(png)
    return RecordResult(png, "still", blocked)


def record_scene(session, url, key, out_dir, target_seconds, fps=30) -> RecordResult:
    """Record one scene to a clip, or fall back to a still. Never raises."""
    os.makedirs(out_dir, exist_ok=True)
    frames_dir = os.path.join(out_dir, f"frames_{key}")
    os.makedirs(frames_dir, exist_ok=True)
    page = session.context.new_page()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(700)

        if stealth.is_consent(url=page.url, html=page.content()):
            _dismiss_consent(page)

        if stealth.is_captcha(page.content()):
            return _fallback_still(page, out_dir, key, blocked="captcha")

        cdp = session.context.new_cdp_session(page)
        cdp.send("Page.enable")
        frames = []

        def on_frame(params):
            idx = len(frames)
            path = os.path.join(frames_dir, f"f_{idx:05d}.jpg")
            try:
                with open(path, "wb") as fh:
                    fh.write(base64.b64decode(params.get("data")))
                frames.append((path, time.monotonic()))
            except Exception as exc:
                log.debug("dropped screencast frame %d: %s", idx, exc)
            try:
                cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
            except Exception as exc:
                log.debug("screencast ack failed: %s", exc)

        cdp.on("Page.screencastFrame", on_frame)
        cdp.send("Page.startScreencast", {
            "format": "jpeg", "quality": 80, "everyNthFrame": 1,
            "maxWidth": VIEWPORT["width"], "maxHeight": VIEWPORT["height"],
        })
        page.evaluate(_SCROLL_JS, int(target_seconds * 1000))
        page.wait_for_timeout(200)
        try:
            cdp.send("Page.stopScreencast")
        except Exception as exc:
            log.debug("stopScreencast failed: %s", exc)

        if len(frames) < 3:
            log.info("scene %s captured only %d frames; using still", key, len(frames))
            return _fallback_still(page, out_dir, key)

        # Normalize timestamps to start at 0.
        t0 = frames[0][1]
        items = [(p, ts - t0) for p, ts in frames]
        out_mp4 = os.path.join(out_dir, f"scene_{key}.mp4")
        assemble_clip(items, out_mp4, fps=fps,
                      width=VIEWPORT["width"], height=VIEWPORT["height"])
        return RecordResult(out_mp4, "clip", None)
    except Exception as exc:
        log.warning("scene %s recording failed (%s); falling back to still", key, exc)
        return _fallback_still(page, out_dir, key)
    finally:
        try:
            page.close()
        except Exception as exc:
            log.debug("page close failed: %s", exc)


def scrape_listing_stats(session, url, name=None) -> dict:
    """Navigate to a listing and extract its live ``{rating, review_count}``.

    Best-effort: returns ``{}`` on a consent/captcha block, a nav failure, or a
    parse miss, so the caller keeps its stored numbers rather than trusting a
    misparse.
    """
    page = session.context.new_page()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1500)
        if stealth.is_consent(url=page.url, html=page.content()):
            _dismiss_consent(page)
            page.wait_for_timeout(800)
        if stealth.is_captcha(page.content()):
            return {}
        blob = page.evaluate(
            "() => { const a = [...document.querySelectorAll('[aria-label]')]"
            ".map(e => e.getAttribute('aria-label')).join(' | ');"
            " return (document.body.innerText || '') + ' | ' + a; }")
        stats = extract_listing_stats(blob)
        site = extract_listing_website(blob, name=name)
        if site:
            stats["website"] = site
        return stats
    except Exception as exc:  # noqa: BLE001 - best-effort; keep stored on any failure
        log.info("listing scrape failed %s: %s", url, exc)
        return {}
    finally:
        try:
            page.close()
        except Exception as exc:
            log.debug("scrape page close failed: %s", exc)
