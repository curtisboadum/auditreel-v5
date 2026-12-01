"""Official Places prefilter joins only unambiguous durable registry identities."""

import json
import sqlite3
from pathlib import Path

from auditreel.google_places import PlaceCandidate
from auditreel.source_google import (
    attempted_exclusions,
    discover,
    discover_exact_registry,
    discover_registry_grid,
    match_registry_candidate,
    registry_query_grid,
)


def _candidate(**overrides):
    values = {
        "place_id": "place-1", "name": "Example Dry Roofing",
        "formatted_address": "10 Main Street, Tampa, FL 33602",
        "phone": "(813) 555-0199", "rating": 4.7, "review_count": 31,
        "website_uri": None, "state_code": "FL", "state_name": "Florida",
        "county_name": "Hillsborough County",
    }
    values.update(overrides)
    return PlaceCandidate(**values)


def test_registry_match_requires_phone_name_and_location():
    registry = [{
        "entity_id": "lead-1", "name": "Example Dry Roofing", "city": "Tampa",
        "state": "FL", "phone": "8135550199", "source_url": "https://registry",
    }]
    lead, reason = match_registry_candidate(_candidate(), registry)
    assert lead["entity_id"] == "lead-1"
    assert reason is None
    assert match_registry_candidate(_candidate(phone="8135550000"), registry) == (
        None, "registry_match_missing"
    )
    duplicate = registry + [{**registry[0], "entity_id": "lead-2"}]
    assert match_registry_candidate(_candidate(), duplicate) == (
        None, "ambiguous_registry_match"
    )


def test_discover_emits_expiring_v2_without_api_rank(tmp_path, monkeypatch):
    db = tmp_path / "leads.db"
    connection = sqlite3.connect(db)
    connection.execute(
        "CREATE TABLE leads (entity_id TEXT PRIMARY KEY, phone TEXT, suppressed INTEGER, data TEXT)"
    )
    connection.execute("INSERT INTO leads VALUES (?, ?, ?, ?)", (
        "lead-1", "8135550199", 0, json.dumps({
            "name": "Example Dry Roofing", "city": "Tampa", "state": "FL",
            "source_url": "https://registry.example/lead-1",
        }),
    ))
    connection.commit()
    connection.close()

    class Client:
        request_count = 1

        def __init__(self, _key):
            pass

        def text_search(self, *_args, **_kwargs):
            return [_candidate()]

    monkeypatch.setattr("auditreel.source_google.GooglePlacesClient", Client)
    path = tmp_path / "prefilter.json"
    payload = discover(
        "roofing Tampa FL", path, api_key="secret", leads_db=db,
        missing_website_only=True, max_pages=3,
    )

    assert payload["schema"] == "auditreel.places-prefilter/v2"
    assert payload["rank_authority"] == "fresh_signed_out_browser_only"
    assert payload["candidates"][0]["entity_id"] == "lead-1"
    assert payload["candidates"][0]["query"] == "roofing Tampa FL"
    assert payload["candidates"][0]["rank_authority"] is False
    assert "target_rank" not in payload["candidates"][0]
    assert Path(path).is_file()


def test_registry_grid_is_bounded_depth_ordered_and_excludes_prior_queries():
    registry = [
        {"trade": "electrical", "city": "Houston", "state": "TX"}
        for _ in range(4)
    ] + [
        {"trade": "roofing", "city": "Tampa", "state": "FL"}
        for _ in range(2)
    ]
    grid = registry_query_grid(
        registry, excluded_queries={"electrician houston tx"}, limit=99,
    )
    assert grid == [{
        "trade": "roofing", "city": "Tampa", "state_code": "FL",
        "registry_count": 2, "query": "roofer Tampa FL",
    }]


def test_registry_grid_uses_sign_company_category_for_sign_licensees():
    registry = [{
        "trade": "electrical", "name": "Giant Sign Co",
        "city": "Dallas", "state": "TX",
    }]
    assert registry_query_grid(registry)[0]["query"] == "sign company Dallas TX"


def test_attempt_history_excludes_every_known_failed_entity_and_grid_query(tmp_path):
    history = tmp_path / "out"
    history.mkdir()
    (history / "places-prefilter-grid.json").write_text(json.dumps({
        "searched": [{
            "entity_id": "tried-exact",
            "query": "electrician Fort Worth TX",
            "source_query": "Exact Electric Fort Worth TX",
        }],
        "candidates": [],
    }))
    entities, queries = attempted_exclusions(history)
    assert "electrician fort worth tx" in queries
    assert "exact electric fort worth tx" in queries
    assert "tried-exact" in entities


def test_nationwide_grid_emits_one_new_real_candidate_without_api_rank(tmp_path, monkeypatch):
    db = tmp_path / "leads.db"
    connection = sqlite3.connect(db)
    connection.execute(
        "CREATE TABLE leads (entity_id TEXT PRIMARY KEY, phone TEXT, suppressed INTEGER, data TEXT)"
    )
    connection.execute("INSERT INTO leads VALUES (?, ?, ?, ?)", (
        "lead-new", "8175550199", 0, json.dumps({
            "name": "Fort Worth Electric", "city": "Fort Worth", "state": "TX",
            "trade": "electrical", "source_url": "https://registry.example/lead-new",
        }),
    ))
    connection.commit()
    connection.close()

    class Client:
        request_count = 1
        def __init__(self, _key): pass
        def text_search(self, query, **_kwargs):
            assert query == "electrician Fort Worth TX"
            return [_candidate(
                place_id="real-place", name="Fort Worth Electric",
                formatted_address="10 Main Street, Fort Worth, TX 76102",
                phone="8175550199", state_code="TX", state_name="Texas",
                county_name=None,
            )]

    monkeypatch.setattr("auditreel.source_google.GooglePlacesClient", Client)
    output = tmp_path / "grid.json"
    payload = discover_registry_grid(
        output, api_key="secret", leads_db=db,
        out_history=tmp_path / "empty-history", max_queries=12, max_pages=3,
    )
    candidate = payload["candidates"][0]
    assert candidate["entity_id"] == "lead-new"
    assert candidate["fictional_data"] is False
    assert candidate["rank_authority"] is False
    assert "target_rank" not in candidate
    assert payload["capture_entrypoint"] == "google_maps_direct"
    assert payload["synthetic_data"] is False


def test_exact_registry_source_separates_identity_query_from_maps_rank_query(tmp_path, monkeypatch):
    db = tmp_path / "leads.db"
    connection = sqlite3.connect(db)
    connection.execute(
        "CREATE TABLE leads (entity_id TEXT PRIMARY KEY, phone TEXT, suppressed INTEGER, data TEXT)"
    )
    connection.execute("INSERT INTO leads VALUES (?, ?, ?, ?)", (
        "lead-sign", "9725550199", 0, json.dumps({
            "name": "Giant Sign Co", "city": "Dallas", "state": "TX",
            "trade": "electrical", "source_url": "https://registry.example/lead-sign",
        }),
    ))
    connection.commit()
    connection.close()

    class Client:
        request_count = 1
        def __init__(self, _key): pass
        def text_search(self, query, **_kwargs):
            assert query == "Giant Sign Co Dallas TX"
            return [_candidate(
                place_id="sign-place", name="Giant Sign Co",
                formatted_address="10 Main Street, Dallas, TX 75201",
                phone="9725550199", state_code="TX", state_name="Texas",
                county_name=None,
            )]

    monkeypatch.setattr("auditreel.source_google.GooglePlacesClient", Client)
    payload = discover_exact_registry(
        tmp_path / "exact.json", api_key="secret", leads_db=db,
        out_history=tmp_path / "empty-history", max_queries=10,
    )
    candidate = payload["candidates"][0]
    assert candidate["source_query"] == "Giant Sign Co Dallas TX"
    assert candidate["query"] == "sign company Dallas TX"
    assert candidate["rank_authority"] is False
    assert candidate["fictional_data"] is False
