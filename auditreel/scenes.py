# @status: green, covered by tests/test_scenes.py
# @issues: none
# @todo: none

"""The fixed 6-scene plan, built from AuditFacts.

Three card scenes (intro / gap / cta) are rendered from Jinja templates; three
record scenes (their listing / competitor listing / website) are screen-captured
by the recorder. Each record scene carries a semantic zoom focus and target for
the Screen-Studio push. The website scene records the live site when one exists;
when the lead has NO site it records the lead's own Maps listing zoomed to the
action row (which lacks a Website button) rather than a Google SERP that would
CAPTCHA, with a ``no_site`` flag the narration keys off.
"""

from __future__ import annotations

from dataclasses import dataclass

SCENE_ORDER = ("intro", "their_listing", "competitor_listing", "gap", "website", "cta")

# Semantic zoom focus (fraction of the frame) + target scale per record scene.
_LISTING_FOCUS = (0.20, 0.30)   # the rating/review header in the left panel
_ACTION_ROW_FOCUS = (0.18, 0.42)  # the Directions/Save/... action row
_SITE_FOCUS = (0.50, 0.30)      # a website hero


@dataclass(frozen=True)
class Scene:
    key: str
    kind: str  # "card" | "record"
    target_seconds: float
    url: str | None = None
    card: str | None = None  # template basename for card scenes
    no_site: bool = False
    focus: tuple = (0.5, 0.5)
    zoom_target: float = 1.8


def build_scenes(facts, durations) -> list[Scene]:
    """Return the ordered 6-scene plan. ``durations`` maps scene key -> seconds."""
    if facts.has_website:
        website_url, website_focus, no_site = facts.website, _SITE_FOCUS, False
    else:
        # No SERP (it CAPTCHAs). Record the lead's listing; the action row has no
        # Website button, which is the honest, recordable "no site" evidence.
        website_url, website_focus, no_site = facts.maps_url, _ACTION_ROW_FOCUS, True
    return [
        Scene("intro", "card", durations["intro"], card="intro"),
        Scene("their_listing", "record", durations["their_listing"], url=facts.maps_url,
              focus=_LISTING_FOCUS, zoom_target=1.9),
        Scene("competitor_listing", "record", durations["competitor_listing"],
              url=facts.competitor.maps_url, focus=_LISTING_FOCUS, zoom_target=1.9),
        Scene("gap", "card", durations["gap"], card="gap"),
        Scene("website", "record", durations["website"], url=website_url,
              no_site=no_site, focus=website_focus, zoom_target=1.9 if no_site else 1.7),
        Scene("cta", "card", durations["cta"], card="cta"),
    ]
