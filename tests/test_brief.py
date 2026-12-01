# @status: green — run brief validation
# @issues: none
# @todo: none
#
# The brief is read before the first Google request, so everything it refuses costs
# nothing. Everything it lets through costs a capture against the daily cap, and on the
# Example run the cap was twelve.

"""A run that cannot produce a defensible reel must not start."""

from __future__ import annotations

import json

import pytest

from auditreel.capture import brief as brief_mod
from auditreel.capture.brief import BriefInvalid, load

GOOD = {
    "run": "example-v5-20260802",
    "entity_id": "example-entity",
    "trade": "roofing contractors",
    "city": "Orlando",
    "state": "Florida",
    "phone": "+1 239-555-0100",
    "prospect": {
        "name": "Example & Sons Roofing Company",
        "place_id": "example-prospect-place-id",
        "name_variants": ["Example and Sons Roofing"],
    },
    "competitor": {
        "name": "Sample Roofing",
        "place_id": "example-competitor-place-id",
        "website": "https://sample-peak.example/",
    },
    "geo_pin": {"lat": 28.5383, "lng": -81.3792, "label": "Orlando, FL"},
}


def _write(tmp_path, **over):
    data = json.loads(json.dumps(GOOD))
    for key, value in over.items():
        if value is _DROP:
            data.pop(key, None)
        else:
            data[key] = value
    path = tmp_path / "brief.json"
    path.write_text(json.dumps(data))
    return path


_DROP = object()


def test_a_complete_brief_loads(tmp_path):
    b = load(_write(tmp_path))
    assert b.run == "example-v5-20260802"
    assert b.pages == brief_mod.DEFAULT_PAGES


def test_the_query_is_trade_city_state_and_never_the_company_name(tmp_path):
    """SOP Step 2. Searching the company name asks whether Google can find a business
    by its own name, which it always can; the audit is about the customer's search."""
    b = load(_write(tmp_path))
    assert b.query == "roofing contractors Orlando Florida"
    assert "Example" not in b.query


def test_absence_is_checked_against_every_spelling_including_the_name(tmp_path):
    b = load(_write(tmp_path))
    assert b.prospect.variants == (
        "Example & Sons Roofing Company", "Example and Sons Roofing",
    )


def test_variants_do_not_repeat_a_name_supplied_twice(tmp_path):
    b = load(_write(tmp_path, prospect={**GOOD["prospect"],
                                        "name_variants": ["Example & Sons Roofing Company"]}))
    assert b.prospect.variants == ("Example & Sons Roofing Company",)


def test_a_profile_url_is_built_from_the_place_id(tmp_path):
    b = load(_write(tmp_path))
    assert b.competitor.profile_url.endswith("place_id:example-competitor-place-id")


@pytest.mark.parametrize("missing", ["run", "entity_id", "trade", "city", "state",
                                     "prospect", "competitor", "geo_pin"])
def test_a_missing_field_stops_the_run_before_any_request(tmp_path, missing):
    with pytest.raises(BriefInvalid, match=missing):
        load(_write(tmp_path, **{missing: _DROP}))


def test_comparing_a_business_against_itself_is_refused(tmp_path):
    same = {**GOOD["competitor"], "place_id": GOOD["prospect"]["place_id"]}
    with pytest.raises(BriefInvalid, match="against itself"):
        load(_write(tmp_path, competitor=same))


def test_a_competitor_with_no_website_is_refused(tmp_path):
    """The reel's contrast is a working website control against a missing one. Without
    a site to probe there is nothing to establish the working half."""
    with pytest.raises(BriefInvalid, match="competitor.website"):
        load(_write(tmp_path, competitor={k: v for k, v in GOOD["competitor"].items()
                                          if k != "website"}))


def test_a_brief_that_is_not_there_says_so(tmp_path):
    with pytest.raises(BriefInvalid, match="no brief at"):
        load(tmp_path / "nope.json")


def test_malformed_json_names_the_file(tmp_path):
    path = tmp_path / "brief.json"
    path.write_text("{not json")
    with pytest.raises(BriefInvalid, match="not valid JSON"):
        load(path)


def test_zero_pages_is_refused(tmp_path):
    with pytest.raises(BriefInvalid, match="at least 1"):
        load(_write(tmp_path, pages=0))
