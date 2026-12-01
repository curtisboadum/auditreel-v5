"""Narration-anchored browser performance policy."""

import pytest

from auditreel.browser_performance import (
    RevalidationError,
    consumer_start_surface,
    revalidate_visible_results,
    typing_schedule,
    validate_revalidation,
)


def test_maps_first_performance_starts_on_maps_searchbox():
    url, selector = consumer_start_surface("google_maps_direct")
    assert url == "https://www.google.com/maps"
    assert "#searchboxinput" in selector
    assert "google.com/search" not in url
    with pytest.raises(RevalidationError, match="unknown"):
        consumer_start_surface("synthetic_demo")


def test_revalidation_blocks_dom_drift_or_invalidated_review_gap():
    baseline = {"target_name": "Example Dry", "target_reviews": 40, "competitor_reviews": 120}
    validate_revalidation(baseline, baseline)
    with pytest.raises(RevalidationError, match="missing prospect"):
        validate_revalidation(baseline, {**baseline, "target_name": None})
    with pytest.raises(RevalidationError, match="review gap"):
        validate_revalidation(baseline, {**baseline, "competitor_reviews": 70})


def test_revalidation_allows_fresh_counts_when_gap_still_qualifies():
    validate_revalidation(
        {"target_name": "Example Dry", "target_reviews": 40, "competitor_reviews": 120},
        {"target_name": "Example Dry", "target_reviews": 43, "competitor_reviews": 125},
    )


def test_revalidation_blocks_rank_or_competitor_identity_drift():
    baseline = {
        "target_name": "Example Dry", "target_rank": 8, "target_reviews": 40,
        "competitor_name": "Proof Roofing", "competitor_rank": 2,
        "competitor_reviews": 120,
    }
    with pytest.raises(RevalidationError, match="rank changed"):
        validate_revalidation(baseline, {**baseline, "target_rank": 9})
    with pytest.raises(RevalidationError, match="competitor identity"):
        validate_revalidation(baseline, {**baseline, "competitor_name": "Other Roofing"})


def test_typing_schedule_is_deterministic_human_and_respects_word_pauses():
    settings = {
        "char_delay_ms": [45, 110],
        "word_pause_ms": [120, 180],
        "enter_pause_ms": [250, 400],
    }
    first = typing_schedule("HVAC Orlando FL", settings)
    second = typing_schedule("HVAC Orlando FL", settings)

    assert first == second
    assert len(first["characters"]) == len("HVAC Orlando FL")
    assert all(45 <= item["delay_ms"] <= 110 for item in first["characters"] if item["char"] != " ")
    assert all(120 <= item["delay_ms"] <= 180 for item in first["characters"] if item["char"] == " ")
    assert 250 <= first["enter_pause_ms"] <= 400
    assert len({item["delay_ms"] for item in first["characters"]}) > 4


def test_recorded_visible_results_are_the_revalidation_authority():
    from types import SimpleNamespace

    bundle = SimpleNamespace(
        target=SimpleNamespace(name="Example Signs", rank=8, review_count=20),
        competitor=SimpleNamespace(name="Proof Signs", rank=2, review_count=100),
    )
    results = [
        {"name": "Proof Signs", "rank": 2, "review_count": 100},
        {"name": "Example Signs", "rank": 8, "review_count": 20},
    ]
    revalidate_visible_results(bundle, results)
    with pytest.raises(RevalidationError, match="rank changed"):
        revalidate_visible_results(
            bundle, [{**results[0]}, {**results[1], "rank": 9}],
        )


def test_separate_preperformance_google_revalidation_was_removed():
    import auditreel.browser_performance as module

    assert not hasattr(module, "_revalidate_page")
