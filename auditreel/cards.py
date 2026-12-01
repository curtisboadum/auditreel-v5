# @status: green, covered by tests/test_cards.py
# @issues: none
# @todo: none

"""Render the three brand cards (intro / gap / cta) to premium 1080p PNGs.

Cards are Jinja HTML (config/brand/*.html.j2) screenshotted headless via
patchright at a 1920x1080 viewport with deviceScaleFactor=2 (so a crisp,
supersampled 3840x2160 still that compose scales back to 1080p). The design is a
dark editorial system, real type scale, generous spacing, the FlowAudit
wordmark, a single teal accent, deliberately none of the purple-gradient-on-
white, emoji-laden AI-slop look.
"""

from __future__ import annotations

from jinja2 import Environment, FileSystemLoader, select_autoescape

from auditreel import config
from auditreel.script_gen import _display_name

_env = Environment(
    loader=FileSystemLoader(str(config.BRAND_DIR)),
    autoescape=select_autoescape(["html", "j2"]),
)


def card_html(template_name, context, brand) -> str:
    """Pure Jinja render of one card to an HTML string."""
    template = _env.get_template(f"{template_name}.html.j2")
    return template.render(brand=brand, **context)


def build_card_contexts(facts, settings) -> dict:
    """Derive the intro / gap / cta template contexts from AuditFacts."""
    business = _display_name(facts.name)
    trade_title = (facts.trade or "").title()
    location = f"{trade_title} · {facts.city}"
    if facts.state:
        location += f", {facts.state}"
    ratio = round(facts.gap_ratio)
    cta_url = settings["brand"]["cta_url"]

    return {
        "intro": {
            "kicker": "2-Minute Audit",
            "headline": "A quick look at how you show up when a customer searches for you.",
            "location": location,
            "business": business,
        },
        "gap": {
            "kicker": "The review gap",
            "them_name": business,
            "them_reviews": f"{facts.review_count:,}",
            "comp_name": _display_name(facts.competitor.name),
            "comp_reviews": f"{facts.competitor.review_count:,}",
            "gap_phrase": f"{ratio}× more reviews",
        },
        "cta": {
            "kicker": "The fix",
            "headline": "It’s very fixable.",
            "sub": "A simple system that asks every happy customer for a review, "
                   "and a website that actually loads. Most of the gap, closed.",
            "cta_url": cta_url,
        },
    }


def render_cards(facts, settings, out_dir) -> dict:
    """Render all three cards to PNGs. Returns ``{key: png_path}``.

    Imports patchright lazily so the pure builders above stay import-light.
    """
    import os

    from patchright.sync_api import sync_playwright

    os.makedirs(out_dir, exist_ok=True)
    contexts = build_card_contexts(facts, settings)
    brand = settings["brand"]
    video = settings["video"]
    paths = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(
                viewport={"width": video["width"], "height": video["height"]},
                device_scale_factor=video.get("device_scale_factor", 2),
            )
            for key in ("intro", "gap", "cta"):
                html = card_html(key, contexts[key], brand)
                page.set_content(html, wait_until="networkidle")
                out_path = os.path.join(out_dir, f"card_{key}.png")
                page.screenshot(path=out_path)
                paths[key] = out_path
        finally:
            browser.close()
    return paths
