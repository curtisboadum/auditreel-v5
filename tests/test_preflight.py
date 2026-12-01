"""Pure contracts around the live Maps evidence collector."""

from auditreel.preflight import (
    CaptureBlockedError,
    _EXTRACT_CARDS_JS,
    _open_google_maps_direct,
    card_has_review_evidence,
    classify_homepage_findings,
    classify_website_link,
    maps_search_url,
    merge_result_cards,
    reveal_target_card,
    select_gap_competitor,
    signed_out_google_context,
    validate_live_target_identity,
    validate_prefilter_identity,
    verify_gap_competitor,
    wait_for_google_challenge,
    capture_live_evidence,
)
from auditreel.evidence import EvidenceBlockedError
import pytest


def test_live_evidence_reuses_supplied_browser_session(tmp_path, monkeypatch):
    from types import SimpleNamespace

    supplied = SimpleNamespace(context=SimpleNamespace(cookies=lambda *_args: []))
    captured = {}
    monkeypatch.setattr(
        "auditreel.preflight.capture_maps_payload",
        lambda session, query, name, out_dir, expected_candidate=None,
        capture_entrypoint=None: captured.update({
            "session": session, "query": query, "name": name,
            "candidate": expected_candidate, "entrypoint": capture_entrypoint,
        }) or {"query": query},
    )
    sentinel = object()
    monkeypatch.setattr(
        "auditreel.preflight.build_evidence_bundle",
        lambda payload, name: sentinel,
    )
    monkeypatch.setattr(
        "auditreel.preflight.recorder.browser_session",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("opened a second browser")),
    )
    facts = SimpleNamespace(
        entity_id="soto",
        name="Example Signs Redline LLC", trade="sign company", city="Corpus Christi", state="TX",
        phone="3615550199",
        owner_name=None, owner_verified=False, source_url="https://registry.example/soto",
    )
    candidate = {
            "entity_id": "soto", "name": "Example Signs", "registry_phone": "3615550199",
        "formatted_address": "100 Main Street, Corpus Christi, TX 78401",
        "query": "sign company Corpus Christi TX", "website_uri": None,
    }
    result = capture_live_evidence(
        facts, str(tmp_path), prefilter_candidate=candidate, session=supplied,
    )
    assert result is sentinel
    assert captured == {
        "session": supplied, "query": "sign company Corpus Christi TX",
        "name": "Example Signs", "candidate": candidate,
        "entrypoint": "google_search_to_maps",
    }


def test_signed_out_context_rejects_google_account_cookies():
    context = type("Context", (), {"cookies": lambda self, *_: [{"name": "SID"}]})()
    assert signed_out_google_context(context) is False
    clear = type("Context", (), {"cookies": lambda self, *_: [{"name": "NID"}]})()
    assert signed_out_google_context(clear) is True


def test_direct_maps_entry_types_query_without_visiting_google_search():
    calls = []

    class Locator:
        def count(self): return 1
        def is_visible(self): return True
        def click(self): calls.append("click")
        def press_sequentially(self, value, delay): calls.append(("type", value, delay))
        def press(self, value): calls.append(("press", value))

    class LocatorResult:
        first = Locator()

    class Page:
        url = "https://www.google.com/maps"
        def goto(self, url, **_kwargs): calls.append(("goto", url))
        def wait_for_timeout(self, value): calls.append(("wait", value))
        def content(self): return "Google Maps"
        def locator(self, selector):
            calls.append(("locator", selector))
            return LocatorResult()

    _open_google_maps_direct(Page(), "electrician Fort Worth TX")
    assert calls[0] == ("goto", "https://www.google.com/maps")
    assert not any("google.com/search" in str(item) for item in calls)
    assert ("type", "electrician Fort Worth TX", 55) in calls


def test_review_parser_never_treats_parenthesized_phone_area_code_as_reviews():
    assert "reviewsMatch = ratingLabel.match" in _EXTRACT_CARDS_JS
    assert "text.match(/\\(([\\d,]+)\\)/)" not in _EXTRACT_CARDS_JS


def test_card_is_not_ready_until_google_hydrates_exact_review_metadata():
    assert card_has_review_evidence({"name": "Example Air", "review_count": None}) is False
    assert card_has_review_evidence({"name": "Example Air", "review_count": 292}) is True


def test_homepage_finding_requires_one_objective_visible_element_bbox():
    missing = classify_homepage_findings({
        "url": "https://example.com",
        "viewport": {"width": 1920, "height": 1080},
        "actions": [],
    }, "2026-07-13T00:00:00Z")
    assert missing == []

    crowded = classify_homepage_findings({
        "url": "https://example.com",
        "viewport": {"width": 1920, "height": 1080},
        "actions": [
            {"text": text, "bbox": {"x": index * 200, "y": 80, "width": 180, "height": 60}}
            for index, text in enumerate(("Contact", "Book now", "Financing", "Text us"))
        ],
    }, "2026-07-13T00:00:00Z")
    assert crowded == []

    blocked = classify_homepage_findings({
        "url": "https://example.com",
        "viewport": {"width": 390, "height": 844},
        "blocking_overlays": [{
            "text": "Accept cookies to continue",
            "bbox": {"x": 0, "y": 180, "width": 390, "height": 664},
        }],
    }, "2026-07-13T00:00:00Z")
    assert blocked[0]["kind"] == "blocking_overlay"
    assert blocked[0]["expected_text"] == "Accept cookies to continue"
    assert blocked[0]["bbox"] == {"x": 0, "y": 180, "width": 390, "height": 664}

    clear = classify_homepage_findings({
        "url": "https://example.com",
        "viewport": {"width": 1920, "height": 1080},
        "actions": [{
            "text": "Schedule service",
            "bbox": {"x": 1200, "y": 100, "width": 240, "height": 70},
        }],
    }, "2026-07-13T00:00:00Z")
    assert clear == []


def test_maps_search_url_is_category_city_state_query():
    url = maps_search_url("roofing Tampa FL")
    assert url == "https://www.google.com/maps/search/roofing+Tampa+FL"


def test_headful_challenge_waits_for_manual_clearance_but_headless_blocks():
    class Page:
        url = "https://www.google.com/sorry/index"

        def __init__(self):
            self.polls = 0

        def content(self):
            return "Our systems have detected unusual traffic" if self.polls < 2 else "Search"

        def wait_for_timeout(self, _milliseconds):
            self.polls += 1
            if self.polls >= 2:
                self.url = "https://www.google.com/search?q=roofing"

    page = Page()
    wait_for_google_challenge(
        page, allow_manual=True, context="test", timeout_seconds=3
    )
    assert page.polls >= 2

    with pytest.raises(EvidenceBlockedError, match="CAPTCHA"):
        wait_for_google_challenge(
            Page(), allow_manual=False, context="test", timeout_seconds=3
        )


def test_challenge_writes_structured_block_evidence(tmp_path):
    class Page:
        url = "https://www.google.com/sorry/index"

        def content(self):
            return "Our systems have detected unusual traffic"

        def screenshot(self, path):
            from pathlib import Path
            Path(path).write_bytes(b"png")

    with pytest.raises(CaptureBlockedError) as caught:
        wait_for_google_challenge(
            Page(), allow_manual=False, context="test", evidence_dir=tmp_path,
        )
    assert caught.value.reason_code == "google_captcha"
    assert caught.value.screenshot_sha256
    evidence = list(tmp_path.glob("capture-blocked-*.json"))
    assert len(evidence) == 1
    assert __import__("json").loads(evidence[0].read_text())["reason_code"] == "google_captcha"


def test_merge_cards_preserves_first_seen_order_and_updates_target_box():
    first = [
        {"name": "First Roof", "profile_url": "https://maps/first",
         "above_fold": True, "bbox": {"x": 10, "y": 100, "width": 500, "height": 180}},
        {"name": "Second Roof", "profile_url": "https://maps/second",
         "above_fold": True, "bbox": {"x": 10, "y": 300, "width": 500, "height": 180}},
    ]
    scrolled = [
        {"name": "Second Roof", "profile_url": "https://maps/second",
         "above_fold": False, "bbox": {"x": 10, "y": 20, "width": 500, "height": 180}},
        {"name": "Example Dry", "profile_url": "https://maps/stay",
         "above_fold": False, "bbox": {"x": 10, "y": 450, "width": 500, "height": 180}},
    ]

    merged = merge_result_cards([], first, preserve_boxes=True)
    merged = merge_result_cards(merged, scrolled, preserve_boxes=False)

    assert [card["name"] for card in merged] == ["First Roof", "Second Roof", "Example Dry"]
    assert [card["rank"] for card in merged] == [1, 2, 3]
    assert merged[0]["above_fold"] is True
    assert merged[1]["bbox"]["y"] == 20


def test_merge_cards_never_downgrades_hydrated_facts_to_null():
    hydrated = [{"name": "Example Air", "profile_url": "https://maps/downtown",
                 "review_count": 292, "rating": 4.9}]
    transient = [{"name": "Example Air", "profile_url": "https://maps/downtown",
                  "review_count": None, "rating": None}]

    merged = merge_result_cards(hydrated, transient, preserve_boxes=False)

    assert merged[0]["review_count"] == 292
    assert merged[0]["rating"] == 4.9


def test_merge_cards_deduplicates_by_normalized_name_when_url_is_missing():
    merged = merge_result_cards([], [{"name": "A & B Roofing", "profile_url": ""}], True)
    merged = merge_result_cards(merged, [{"name": "A and B Roofing", "profile_url": ""}], False)
    assert len(merged) == 1


def test_website_link_is_dead_only_on_verified_terminal_http_status():
    assert classify_website_link(None, None) == "missing_link"
    assert classify_website_link("https://site.example", 404) == "dead_link"
    assert classify_website_link("https://site.example", 410) == "dead_link"
    assert classify_website_link("https://site.example", 500) == "linked"
    assert classify_website_link("https://site.example", None) == "linked"


def test_rank_reveal_centers_target_and_requires_it_in_view():
    class Page:
        def __init__(self):
            self.calls = []

        def evaluate(self, script, value=None):
            self.calls.append(value)
            if value is not None:
                return True
            return [{"name": "Example Dry", "in_view": True}]

        def wait_for_timeout(self, milliseconds):
            self.calls.append(milliseconds)

    page = Page()
    assert reveal_target_card(page, "Example Dry")[0]["in_view"] is True
    assert page.calls[0] == "Example Dry"


def test_gap_competitor_must_be_above_target_twice_as_large_and_fifty_ahead():
    target = {"name": "Prospect", "rank": 5, "review_count": 80}
    candidates = [
        {"name": "Too small", "rank": 1, "review_count": 140},
        {"name": "Below", "rank": 6, "review_count": 800},
        {"name": "Verified gap", "rank": 2, "review_count": 260},
    ]
    assert select_gap_competitor(target, candidates)["name"] == "Verified gap"
    assert select_gap_competitor(target, candidates[:2]) is None


def test_prefilter_and_live_profile_must_match_registry_identity():
    facts = type("Facts", (), {
        "entity_id": "lead-1", "name": "Example Dry Roofing", "city": "Tampa",
        "state": "FL", "phone": "(813) 555-0199",
    })()
    candidate = {
        "entity_id": "lead-1", "place_id": "place-1", "name": "Example Dry Roofing",
        "formatted_address": "10 Main St, Tampa, FL 33602", "phone": "8135550199",
        "registry_phone": "8135550199", "registry_city": "Tampa",
        "registry_state": "FL", "website_uri": None,
    }
    validate_prefilter_identity(facts, candidate)
    target = {
        "name": "Example Dry Roofing", "phone": "+1 813-555-0199",
        "address": "10 Main St, Tampa, FL 33602",
    }
    validate_live_target_identity(target, candidate)
    assert target["place_id"] == "place-1"

    with pytest.raises(EvidenceBlockedError, match="phone"):
        validate_prefilter_identity(facts, {**candidate, "registry_phone": "8135550000"})
    with pytest.raises(EvidenceBlockedError, match="location"):
        validate_live_target_identity({**target, "address": "Austin, TX"}, candidate)


def test_competitor_verification_opens_only_prequalified_profiles(tmp_path):
    target = {"rank": 6, "review_count": 40}
    competitors = [
        {"name": "Unqualified", "rank": 1, "review_count": 70, "sponsored": False},
        {"name": "Largest", "rank": 2, "review_count": 200, "sponsored": False},
        {"name": "Second", "rank": 3, "review_count": 120, "sponsored": False},
    ]
    opened = []

    def capture(_session, card, path):
        opened.append(card["name"])
        # The strongest card drifted below the live gap; the next one still passes.
        reviews = 60 if card["name"] == "Largest" else card["review_count"]
        return {"review_count": reviews}, {"path": str(path), "source_url": "https://maps"}

    competitor, _ = verify_gap_competitor(
        object(), target, competitors, tmp_path, profile_capture=capture,
    )
    assert competitor["name"] == "Second"
    assert opened == ["Largest", "Second"]
