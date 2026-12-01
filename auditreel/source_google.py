"""CLI for official Places candidate discovery; never assigns visible rank."""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import uuid
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from auditreel import config
from auditreel.google_places import GooglePlacesClient
from auditreel.tts import _dotenv_values


PREFILTER_TTL_HOURS = 24
_DNC_MARKERS = ("dnc", "do not call", "do-not-call", "donotcall")


def resolve_places_key(*, env=None, dotenv_path: str | Path = ".env") -> str | None:
    env = os.environ if env is None else env
    for key in ("GOOGLE_PLACES_API_KEY", "GOOGLE_MAPS_API_KEY"):
        if env.get(key):
            return env[key]
    values = _dotenv_values(dotenv_path)
    return values.get("GOOGLE_PLACES_API_KEY") or values.get("GOOGLE_MAPS_API_KEY")


def _normalized_text(value: object) -> str:
    text = str(value or "").lower().replace("&", " and ")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _normalized_phone(value: object) -> str:
    digits = "".join(re.findall(r"\d", str(value or "")))
    return digits[-10:] if len(digits) >= 10 else digits


def _name_matches(left: str, right: str) -> bool:
    a, b = _normalized_text(left), _normalized_text(right)
    return bool(a and b and (a == b or a.startswith(b + " ") or b.startswith(a + " ")))


def _registry_leads(db_path: str | Path) -> list[dict]:
    """Read durable identity/contact only; never mutate the registry."""
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "SELECT entity_id, phone, suppressed, data FROM leads"
        ).fetchall()
    finally:
        connection.close()
    leads = []
    for row in rows:
        data = json.loads(row["data"])
        reasons = " ".join(str(item) for item in (data.get("disqualify_reasons") or ())).lower()
        if row["suppressed"] or data.get("dnc") or data.get("do_not_call"):
            continue
        if any(marker in reasons for marker in _DNC_MARKERS):
            continue
        phone = row["phone"] or data.get("phone")
        if not all((data.get("name"), data.get("city"), data.get("state"), phone,
                    data.get("source_url"))):
            continue
        leads.append({
            "entity_id": row["entity_id"],
            "name": str(data["name"]),
            "city": str(data["city"]),
            "state": str(data["state"]),
            "phone": str(phone),
            "source_url": str(data["source_url"]),
            "trade": str(data.get("trade") or "").strip().lower(),
        })
    return leads


def match_registry_candidate(candidate, registry: list[dict]) -> tuple[dict | None, str | None]:
    phone = _normalized_phone(candidate.phone)
    address = _normalized_text(candidate.formatted_address)
    matches = [
        lead for lead in registry
        if phone and _normalized_phone(lead["phone"]) == phone
        and _name_matches(lead["name"], candidate.name)
        and _normalized_text(lead["city"]) in address
        and _normalized_text(lead["state"]) in address
    ]
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, "ambiguous_registry_match"
    return None, "registry_match_missing"


def discover(query: str, output_path: str | Path, *, state_code: str | None = None,
             county_name: str | None = None, api_key: str | None = None,
             leads_db: str | Path | None = None, missing_website_only: bool = False,
             max_pages: int = 1, ttl_hours: int = PREFILTER_TTL_HOURS) -> dict:
    key = api_key or resolve_places_key()
    if not key:
        raise RuntimeError("Google Places API key is required for source-google")
    if leads_db is None:
        leads_db = config.load_settings()["paths"]["leads_db"]
    client = GooglePlacesClient(key)
    places = client.text_search(
        query, state_code=state_code, county_name=county_name,
        max_pages=max_pages, missing_website_only=missing_website_only,
    )
    registry = _registry_leads(leads_db)
    candidates = []
    rejected = {"registry_match_missing": 0, "ambiguous_registry_match": 0}
    for place in places:
        lead, reason = match_registry_candidate(place, registry)
        if reason:
            rejected[reason] += 1
            continue
        value = asdict(place)
        value.update({
            "entity_id": lead["entity_id"],
            "query": query,
            "registry_source_url": lead["source_url"],
            "registry_name": lead["name"],
            "registry_city": lead["city"],
            "registry_state": lead["state"],
            "registry_phone": lead["phone"],
            "profile_url": (
                "https://www.google.com/maps/place/?q=place_id:" + place.place_id
            ),
            "rank_authority": False,
        })
        candidates.append(value)
    created = datetime.now(timezone.utc)
    payload = {
        "schema": "auditreel.places-prefilter/v2",
        "run_id": uuid.uuid4().hex,
        "query": query,
        "created_at": created.isoformat(),
        "expires_at": (created + timedelta(hours=ttl_hours)).isoformat(),
        "rank_authority": "fresh_signed_out_browser_only",
        "transient_google_content": True,
        "request_count": client.request_count,
        "max_pages": max_pages,
        "missing_website_only": missing_website_only,
        "rejected": rejected,
        "candidates": candidates,
    }
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return payload


_TRADE_QUERIES = {
    "electrical": "electrician",
    "hvac": "HVAC contractor",
    "plumbing": "plumber",
    "roofing": "roofer",
}
DEFAULT_EXCLUDED_ENTITY_IDS: set[str] = set()


def _query_category(item: dict) -> str:
    name = _normalized_text(item.get("name"))
    if re.search(r"\bsigns?\b|\bsignage\b|\bsignworks\b|\bsignworx\b", name):
        return "sign company"
    trade = str(item.get("trade") or "").strip().lower()
    return _TRADE_QUERIES.get(trade, trade)


def attempted_exclusions(out_dir: str | Path = "out",
                         attempts_paths: tuple[str | Path, ...] = ()) -> tuple[set[str], set[str]]:
    """Read prior local attempts so a grid sweep never recycles a failed prospect."""
    entity_ids: set[str] = set()
    queries: set[str] = set()
    root = Path(out_dir)
    for pattern in ("places-prefilter-*.json", "*pilot*.json"):
        for source in root.glob(pattern):
            try:
                value = json.loads(source.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            if value.get("query"):
                queries.add(str(value["query"]).strip().casefold())
            for candidate in value.get("candidates") or ():
                if candidate.get("entity_id"):
                    entity_ids.add(str(candidate["entity_id"]))
                if candidate.get("query"):
                    queries.add(str(candidate["query"]).strip().casefold())
            for searched in value.get("searched") or ():
                if searched.get("entity_id"):
                    entity_ids.add(str(searched["entity_id"]))
                if searched.get("query"):
                    queries.add(str(searched["query"]).strip().casefold())
                for key in ("source_query", "rank_query"):
                    if searched.get(key):
                        queries.add(str(searched[key]).strip().casefold())
            for result in value.get("results") or ():
                if result.get("entity_id"):
                    entity_ids.add(str(result["entity_id"]))
    for source in attempts_paths:
        path = Path(source)
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("candidate_id"):
                entity_ids.add(str(event["candidate_id"]))
            if event.get("query"):
                queries.add(str(event["query"]).strip().casefold())
    return entity_ids | DEFAULT_EXCLUDED_ENTITY_IDS, queries


def registry_query_grid(registry: list[dict], *, excluded_queries: set[str] | None = None,
                        limit: int = 12) -> list[dict]:
    """Rank complete city/trade pools by durable registry depth, not Google order."""
    excluded = {item.casefold() for item in (excluded_queries or set())}

    counts = Counter(
        (str(item.get("trade") or "").strip().lower(), _query_category(item),
         str(item.get("city") or "").strip(),
         str(item.get("state") or "").strip().upper())
        for item in registry
        if item.get("trade") and item.get("city") and item.get("state")
    )
    rows = []
    for (trade, label, city, state), count in counts.items():
        query = f"{label} {city} {state}".strip()
        if query.casefold() in excluded:
            continue
        rows.append({
            "trade": trade, "city": city, "state_code": state,
            "registry_count": count, "query": query,
        })
    rows.sort(key=lambda item: (
        -int(item["registry_count"]), item["state_code"],
        item["city"].casefold(), item["trade"],
    ))
    return rows[:max(0, min(int(limit), 12))]


def discover_registry_grid(output_path: str | Path, *, api_key: str | None = None,
                           leads_db: str | Path | None = None,
                           out_history: str | Path = "out",
                           attempts_paths: tuple[str | Path, ...] = (),
                           max_queries: int = 12, max_pages: int = 3,
                           ttl_hours: int = PREFILTER_TTL_HOURS) -> dict:
    """Find the first new real candidate from a bounded nationwide registry grid."""
    key = api_key or resolve_places_key()
    if not key:
        raise RuntimeError("Google Places API key is required for source-google-grid")
    if leads_db is None:
        leads_db = config.load_settings()["paths"]["leads_db"]
    registry = _registry_leads(leads_db)
    excluded_entities, excluded_queries = attempted_exclusions(
        out_history, attempts_paths,
    )
    grid = registry_query_grid(
        registry, excluded_queries=excluded_queries, limit=max_queries,
    )
    client = GooglePlacesClient(key)
    total_requests = 0
    searched = []
    selected: list[dict] = []
    rejected = {
        "registry_match_missing": 0,
        "ambiguous_registry_match": 0,
        "previously_attempted_entity": 0,
    }
    for row in grid:
        places = client.text_search(
            row["query"], state_code=row["state_code"], max_pages=max_pages,
            missing_website_only=True,
        )
        total_requests += client.request_count
        searched.append(row)
        matches = []
        for place in places:
            lead, reason = match_registry_candidate(place, registry)
            if reason:
                rejected[reason] += 1
                continue
            if lead["entity_id"] in excluded_entities:
                rejected["previously_attempted_entity"] += 1
                continue
            value = asdict(place)
            value.update({
                "entity_id": lead["entity_id"],
                "query": row["query"],
                "registry_source_url": lead["source_url"],
                "registry_name": lead["name"],
                "registry_city": lead["city"],
                "registry_state": lead["state"],
                "registry_phone": lead["phone"],
                "profile_url": "https://www.google.com/maps/place/?q=place_id:" + place.place_id,
                "rank_authority": False,
                "source": "official_google_places_api_and_public_registry",
                "fictional_data": False,
            })
            matches.append(value)
        if matches:
            selected = [sorted(matches, key=lambda item: (
                str(item["name"]).casefold(), str(item["place_id"]),
            ))[0]]
            break
    created = datetime.now(timezone.utc)
    payload = {
        "schema": "auditreel.places-prefilter/v2",
        "run_id": uuid.uuid4().hex,
        "query": selected[0]["query"] if selected else "registry-grid-v1",
        "created_at": created.isoformat(),
        "expires_at": (created + timedelta(hours=ttl_hours)).isoformat(),
        "rank_authority": "fresh_signed_out_browser_only",
        "capture_entrypoint": "google_maps_direct",
        "transient_google_content": True,
        "synthetic_data": False,
        "request_count": total_requests,
        "max_pages": max_pages,
        "max_queries": min(max_queries, 12),
        "missing_website_only": True,
        "searched": searched,
        "excluded_entity_count": len(excluded_entities),
        "rejected": rejected,
        "candidates": selected,
    }
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return payload


def discover_exact_registry(output_path: str | Path, *, api_key: str | None = None,
                            leads_db: str | Path | None = None,
                            out_history: str | Path = "out",
                            attempts_paths: tuple[str | Path, ...] = (),
                            max_queries: int = 40,
                            ttl_hours: int = PREFILTER_TTL_HOURS) -> dict:
    """Verify exact registry identities in Places before any category-rank claim."""
    key = api_key or resolve_places_key()
    if not key:
        raise RuntimeError("Google Places API key is required for exact registry sourcing")
    if leads_db is None:
        leads_db = config.load_settings()["paths"]["leads_db"]
    registry = _registry_leads(leads_db)
    excluded_entities, _ = attempted_exclusions(out_history, attempts_paths)
    eligible = [item for item in registry if (
        item["entity_id"] not in excluded_entities
        and item.get("city") and item.get("state") and item.get("name")
    )]
    service_priority = {"plumbing": 0, "hvac": 1, "roofing": 2}
    eligible.sort(key=lambda item: (
        service_priority.get(
            str(item.get("trade") or "").strip().lower(),
            3 if _query_category(item) == "sign company" else 4,
        ),
        str(item["state"]), str(item["city"]).casefold(), str(item["name"]).casefold(),
    ))
    client = GooglePlacesClient(key)
    searched = []
    total_requests = 0
    selected = []
    rejected = {"registry_match_missing": 0, "ambiguous_registry_match": 0}
    for lead in eligible[:max(1, min(int(max_queries), 40))]:
        source_query = f"{lead['name']} {lead['city']} {lead['state']}"
        places = client.text_search(
            source_query, state_code=lead["state"], max_pages=1,
            missing_website_only=True,
        )
        total_requests += client.request_count
        searched.append({
            "entity_id": lead["entity_id"], "source_query": source_query,
            "rank_query": f"{_query_category(lead)} {lead['city']} {lead['state']}",
        })
        for place in places:
            matched, reason = match_registry_candidate(place, registry)
            if reason:
                rejected[reason] += 1
                continue
            if matched["entity_id"] != lead["entity_id"]:
                continue
            value = asdict(place)
            value.update({
                "entity_id": lead["entity_id"],
                "query": f"{_query_category(lead)} {lead['city']} {lead['state']}",
                "source_query": source_query,
                "registry_source_url": lead["source_url"],
                "registry_name": lead["name"],
                "registry_city": lead["city"],
                "registry_state": lead["state"],
                "registry_phone": lead["phone"],
                "profile_url": "https://www.google.com/maps/place/?q=place_id:" + place.place_id,
                "rank_authority": False,
                "source": "official_google_places_exact_identity_and_public_registry",
                "fictional_data": False,
            })
            selected = [value]
            break
        if selected:
            break
    created = datetime.now(timezone.utc)
    payload = {
        "schema": "auditreel.places-prefilter/v2",
        "run_id": uuid.uuid4().hex,
        "query": selected[0]["query"] if selected else "exact-registry-v1",
        "created_at": created.isoformat(),
        "expires_at": (created + timedelta(hours=ttl_hours)).isoformat(),
        "rank_authority": "fresh_signed_out_browser_only",
        "capture_entrypoint": "google_maps_direct",
        "transient_google_content": True,
        "synthetic_data": False,
        "request_count": total_requests,
        "max_pages": 1,
        "max_queries": min(max_queries, 40),
        "missing_website_only": True,
        "search_mode": "exact_registry_identity_then_category_maps_rank",
        "searched": searched,
        "excluded_entity_count": len(excluded_entities),
        "rejected": rejected,
        "candidates": selected,
    }
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-source-google")
    parser.add_argument("query")
    parser.add_argument("--state-code")
    parser.add_argument("--county")
    parser.add_argument("--missing-website-only", action="store_true")
    parser.add_argument("--max-pages", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--registry-db")
    parser.add_argument("--settings")
    parser.add_argument("--out", default="out/places-prefilter.json")
    args = parser.parse_args(argv)
    settings = config.load_settings(args.settings)
    print(json.dumps(discover(
        args.query, args.out, state_code=args.state_code, county_name=args.county,
        leads_db=args.registry_db or settings["paths"]["leads_db"],
        missing_website_only=args.missing_website_only, max_pages=args.max_pages,
    ), indent=2))
    return 0


def grid_main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-source-google-grid")
    parser.add_argument("--registry-db")
    parser.add_argument("--history-dir", default="out")
    parser.add_argument("--max-queries", type=int, choices=range(1, 13), default=12)
    parser.add_argument("--max-pages", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--settings")
    parser.add_argument("--out", default="out/places-prefilter-maps-first-current.json")
    args = parser.parse_args(argv)
    settings = config.load_settings(args.settings)
    state = Path(settings["paths"]["state_dir"])
    payload = discover_registry_grid(
        args.out,
        leads_db=args.registry_db or settings["paths"]["leads_db"],
        out_history=args.history_dir,
        attempts_paths=(
            state / "capture-attempts.jsonl",
            state / "capture-attempts-maps-direct.jsonl",
        ),
        max_queries=args.max_queries,
        max_pages=args.max_pages,
    )
    print(json.dumps(payload, indent=2))
    return 0


def exact_main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-source-google-exact")
    parser.add_argument("--registry-db")
    parser.add_argument("--history-dir", default="out")
    parser.add_argument("--max-queries", type=int, choices=range(1, 41), default=40)
    parser.add_argument("--settings")
    parser.add_argument("--out", default="out/places-prefilter-maps-first-exact-current.json")
    args = parser.parse_args(argv)
    settings = config.load_settings(args.settings)
    state = Path(settings["paths"]["state_dir"])
    payload = discover_exact_registry(
        args.out,
        leads_db=args.registry_db or settings["paths"]["leads_db"],
        out_history=args.history_dir,
        attempts_paths=(
            state / "capture-attempts.jsonl",
            state / "capture-attempts-maps-direct.jsonl",
        ),
        max_queries=args.max_queries,
    )
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
