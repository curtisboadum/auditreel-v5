# @status: green, exercises auditreel/stealth.py
# @issues: none
# @todo: none

"""stealth.py, CAPTCHA/consent detection ported from maps_parse.py."""

import importlib
import sys
from pathlib import Path

import pytest

from auditreel.capture import stealth

_MAPS_PARSE = Path("state/maps_parse.py")


def test_captcha_markers_detected():
    for html in [
        "<html>Our systems have detected unusual traffic</html>",
        "<div class='g-recaptcha'></div>",
        "please solve the reCAPTCHA to continue",
        "<html>about automated queries from your network</html>",
    ]:
        assert stealth.is_captcha(html) is True


def test_normal_page_is_not_captcha():
    assert stealth.is_captcha("<html><body>Example Dry Roofing, 201 reviews</body></html>") is False
    assert stealth.is_captcha("") is False


def test_consent_detected_by_url_or_html():
    assert stealth.is_consent(url="https://consent.google.com/m?continue=...") is True
    assert stealth.is_consent(html="<button>Accept all</button>") is True
    assert stealth.is_consent(html="Before you continue to Google") is True


def test_consent_not_triggered_on_normal_page():
    assert stealth.is_consent(url="https://www.google.com/maps/place/x", html="<h1>Reviews</h1>") is False


def test_classify_prefers_captcha_over_consent():
    html = "unusual traffic detected. Accept all cookies at consent.google.com"
    assert stealth.classify_block(url="https://consent.google.com/x", html=html) == "captcha"


def test_classify_returns_consent_then_none():
    assert stealth.classify_block(url="https://consent.google.com/x", html="Accept all") == "consent"
    assert stealth.classify_block(url="https://maps.google.com/x", html="<h1>ok</h1>") is None


def test_consent_accept_selectors_present():
    # The recorder needs at least one clickable "accept" selector to dismiss.
    assert any("Accept" in s or "agree" in s.lower() for s in stealth.CONSENT_ACCEPT_SELECTORS)


@pytest.mark.skipif(not _MAPS_PARSE.exists(), reason="contractor-leads maps_parse absent")
def test_parity_with_maps_parse_block_markers():
    # Every block marker upstream must be covered here (as captcha or consent),
    # so a Google-wording patch in maps_parse can't silently drift from us.
    root = str(_MAPS_PARSE.parents[1])  # contractor-leads/, so `lib.*` resolves
    sys.path.insert(0, root)
    try:
        mod = importlib.import_module("lib.maps_parse")
    except Exception as exc:  # its sibling deps may be unavailable
        pytest.skip(f"maps_parse not importable: {exc}")
    finally:
        if root in sys.path:
            sys.path.remove(root)
    covered = {m.lower() for m in stealth.CAPTCHA_MARKERS + stealth.CONSENT_MARKERS}
    for marker in mod._BLOCK_MARKERS:
        assert marker.lower() in covered, f"maps_parse marker not covered: {marker}"
