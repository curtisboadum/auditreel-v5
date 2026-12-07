# @status: green, covered by tests/test_stealth.py
# @issues: none
# @todo: none

"""Bot-wall detection for the recorder.

Ported from contractor-leads/lib/maps_parse.py, split into the two cases the
recorder must handle differently:

* a **consent** wall (consent.google.com / cookie banner) is dismissable, the
  recorder clicks "Accept all" and carries on;
* a **captcha / unusual-traffic** wall is a hard stop, the recorder abandons
  the live capture and falls back to a static screenshot + Ken-Burns still.

An empty page is neither (the caller decides whether a blank page is worth a
retry); we only report walls we can actually see.
"""

from __future__ import annotations

# Source of truth for the wording is contractor-leads/lib/maps_parse.py
# (_BLOCK_MARKERS). We keep a local copy rather than importing across repos at
# runtime (auditreel must stand alone); tests/test_stealth.py::test_parity
# fails if the two drift when both repos are present.
CAPTCHA_MARKERS = (
    "unusual traffic",
    "g-recaptcha",
    "recaptcha",
    "automated queries",
    "/sorry/",
    "sorry...",
    "captcha",
)

CONSENT_MARKERS = (
    "consent.google.com",
    "before you continue",
    "accept all",
    "reject all",
    "i agree",
)

# Selectors the recorder tries, in order, to dismiss a consent wall.
CONSENT_ACCEPT_SELECTORS = (
    "button[aria-label*='Accept all']",
    "button:has-text('Accept all')",
    "button:has-text('I agree')",
    "form[action*='consent'] button[jsname]",
    "div[role='dialog'] button:has-text('Accept')",
)


def is_captcha(html) -> bool:
    if not html:
        return False
    lowered = html.lower()
    return any(marker in lowered for marker in CAPTCHA_MARKERS)


def is_consent(url="", html="") -> bool:
    if url and "consent.google.com" in url.lower():
        return True
    if not html:
        return False
    lowered = html.lower()
    return any(marker in lowered for marker in CONSENT_MARKERS)


def classify_block(url="", html=""):
    """Return ``"captcha"``, ``"consent"``, or ``None``. Captcha wins, a page
    that shows both is a hard block, not a dismissable banner."""
    if is_captcha(html):
        return "captcha"
    if is_consent(url=url, html=html):
        return "consent"
    return None
