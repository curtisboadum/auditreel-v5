# @status: green, exercises auditreel/capture/serp.py
# @issues: none
# @todo: none

"""serp.py — reading an ordered results page and choosing a fair competitor.

Competitor choice is where a reel stops being defensible: pick a directory, or a
business in another trade, or one that ranks below the target, and the
side-by-side compares two things that were never comparable. Thomas Roofing
failed here last run on a dead website, so the probe result is carried as data
rather than assumed.
"""

import pytest

from auditreel.capture import serp


def result(pos, name, url, **kw):
    return serp.OrganicResult(
        position=pos, name=name, url=url,
        snippet=kw.get("snippet", ""), is_sponsored=kw.get("is_sponsored", False),
    )


# ------------------------------------------------------------------ directories


@pytest.mark.parametrize("url", [
    "https://www.yelp.com/biz/some-roofer-orlando",
    "https://www.angi.com/companylist/us/fl/orlando/roofing.htm",
    "https://www.thumbtack.com/fl/orlando/roofing/",
    "https://www.bbb.org/us/fl/orlando/category/roofing-contractors",
    "https://www.homeadvisor.com/c.Roofing.Orlando.FL.html",
    "https://www.facebook.com/someroofer",
])
def test_directories_and_marketplaces_are_recognised(url):
    assert serp.is_directory(url) is True


@pytest.mark.parametrize("url", [
    # A manufacturer's "find a contractor" page is a list of businesses, not one.
    # This is what the first live run picked, and it 403'd on both probes.
    "https://www.gaf.com/en-us/roofing-contractors/residential/usa/fl/orlando",
    "https://www.owenscorning.com/en-us/roofing/contractors",
    "https://local.yahoo.com/roofing/article/best-roofing-companies-orlando",
])
def test_manufacturer_locators_and_editorial_lists_are_directories(url):
    assert serp.is_directory(url) is True


@pytest.mark.parametrize("url", [
    "https://sample-key.example/",
    "https://sample-peak.example/",
    "https://www.example-and-sons.example/contact",
])
def test_an_operators_own_site_is_not_a_directory(url):
    assert serp.is_directory(url) is False


# ------------------------------------------------------------------- duplicates


def test_pagination_overlap_is_collapsed_and_positions_renumbered():
    # Google served the same result on two pages; counting it twice would overstate
    # how many results were actually examined, which the narration cites out loud.
    rows = [result(1, "A", "https://a.com/"),
            result(2, "B", "https://b.com/"),
            result(3, "A again", "https://a.com/"),
            result(4, "C", "https://c.com/")]
    unique = serp.dedupe(rows)
    assert [r.url for r in unique] == ["https://a.com/", "https://b.com/", "https://c.com/"]
    assert [r.position for r in unique] == [1, 2, 3]


def test_dedupe_keeps_the_earliest_appearance():
    rows = [result(1, "First wording", "https://a.com/"),
            result(2, "Later wording", "https://a.com/")]
    assert serp.dedupe(rows)[0].name == "First wording"


# ---------------------------------------------------------------------- absence


def test_target_is_absent_when_no_result_matches_any_variant():
    results = [result(1, "Sample Key Roofing", "https://sample-key.example/"),
               result(2, "Orlando Roofing Co", "https://orlandoroofing.example/")]
    assert serp.find_target(results, ["Example & Sons Roofing Company"]) is None


def test_target_is_found_despite_punctuation_and_suffix_drift():
    # "Example and Sons Roofing" on the page vs "Example & Sons Roofing Company"
    # in the record is the same business, and calling it absent would be a false claim.
    results = [result(4, "Example and Sons Roofing", "https://example-and-sons.example/")]
    found = serp.find_target(results, ["Example & Sons Roofing Company"])
    assert found is not None and found.position == 4


def test_a_directory_page_mentioning_the_target_is_not_the_target():
    results = [result(3, "Example & Sons Roofing - Yelp", "https://www.yelp.com/biz/example-sons")]
    assert serp.find_target(results, ["Example & Sons Roofing Company"]) is None


# ------------------------------------------------------------------- competitor


def test_competitor_must_rank_above_the_target():
    results = [result(1, "Sample Key Roofing", "https://sample-key.example/"),
               result(9, "Later Roofing", "https://laterroofing.example/")]
    pick = serp.pick_competitor(results, target_position=5, probe_ok=lambda u: True)
    assert pick.name == "Sample Key Roofing"


def test_sponsored_results_are_never_the_competitor():
    results = [result(1, "Ad Roofing", "https://adroofing.example/", is_sponsored=True),
               result(2, "Sample Key Roofing", "https://sample-key.example/")]
    pick = serp.pick_competitor(results, target_position=8, probe_ok=lambda u: True)
    assert pick.name == "Sample Key Roofing"


def test_directories_are_never_the_competitor():
    results = [result(1, "Yelp: Best Roofers", "https://www.yelp.com/search?q=roofing"),
               result(2, "Sample Key Roofing", "https://sample-key.example/")]
    pick = serp.pick_competitor(results, target_position=8, probe_ok=lambda u: True)
    assert pick.name == "Sample Key Roofing"


def test_a_competitor_whose_site_fails_the_probe_is_skipped():
    # This is the Thomas Roofing case: ranked well, right trade, dead site.
    results = [result(1, "Thomas Roofing", "https://thomasroofing.example/"),
               result(2, "Sample Key Roofing", "https://sample-key.example/")]
    pick = serp.pick_competitor(
        results, target_position=8,
        probe_ok=lambda u: "sample-key" in u,
    )
    assert pick.name == "Sample Key Roofing"


def test_no_competitor_rather_than_a_bad_one():
    results = [result(1, "Yelp", "https://www.yelp.com/x"),
               result(2, "Ad Co", "https://ad.com/", is_sponsored=True)]
    assert serp.pick_competitor(results, target_position=8, probe_ok=lambda u: True) is None


def test_absent_target_treats_every_organic_result_as_ranking_above():
    # With no target on the page there is no position to beat, but the comparison is
    # still "someone a customer sees instead of you".
    results = [result(6, "Sample Key Roofing", "https://sample-key.example/")]
    pick = serp.pick_competitor(results, target_position=None, probe_ok=lambda u: True)
    assert pick.name == "Sample Key Roofing"


# ----------------------------------------------------------------- probe policy


def test_two_probes_must_be_spaced_far_enough_apart():
    with pytest.raises(serp.ComparabilityFailure):
        serp.assert_probe_log([("200", 0.0), ("200", 30.0)], min_gap_s=60.0)


def test_two_spaced_successes_pass():
    serp.assert_probe_log([("200", 0.0), ("200", 61.0)], min_gap_s=60.0)


def test_a_non_200_fails_however_well_spaced():
    with pytest.raises(serp.ComparabilityFailure):
        serp.assert_probe_log([("200", 0.0), ("503", 120.0)], min_gap_s=60.0)


def test_controls_must_agree_the_network_is_healthy():
    # If every control also fails, the target's failure says nothing about the target.
    with pytest.raises(serp.ComparabilityFailure):
        serp.assert_controls_healthy({"a.com": False, "b.com": False, "c.com": False})


def test_healthy_controls_pass():
    serp.assert_controls_healthy({"a.com": True, "b.com": True, "c.com": False})


# ------------------------------------------------------- probe target hygiene


@pytest.mark.parametrize("url", [
    "file:///etc/passwd",
    "ftp://192.168.1.1/",
    "gopher://127.0.0.1:11211/",
    "data:text/plain,hello",
    "",
    "not-a-url",
])
def test_the_probe_refuses_a_url_it_has_no_business_fetching(url, monkeypatch):
    """The probe target comes off a Google results page, so it is attacker-influenceable
    in principle. urllib will happily open file:// and ftp:// for you, which turns a
    liveness check on a competitor's website into a fetch of whatever the URL names.
    Only http and https are a website."""
    def _explode(*_a, **_k):
        raise AssertionError(f"the probe opened {url!r}")

    monkeypatch.setattr(serp.urllib.request, "urlopen", _explode)
    assert serp.http_probe(url) == "error:UnsupportedScheme"


def test_an_ordinary_https_url_is_still_probed(monkeypatch):
    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(serp.urllib.request, "urlopen", lambda *a, **k: _Resp())
    assert serp.http_probe("https://sample-peak.example/") == "200"
