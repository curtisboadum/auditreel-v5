"""Small official Google Places Text Search discovery adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import requests

from auditreel.locations import normalize_county, state_name


TEXT_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = (
    "places.id,places.displayName,places.formattedAddress,"
    "places.nationalPhoneNumber,places.rating,places.userRatingCount,places.websiteUri,"
    "nextPageToken"
)
MAX_PAGES = 3
PAGE_SIZE = 20


@dataclass(frozen=True)
class PlaceCandidate:
    place_id: str
    name: str
    formatted_address: str
    phone: str | None
    rating: float
    review_count: int
    website_uri: str | None
    state_code: str | None
    state_name: str | None
    county_name: str | None


class GooglePlacesClient:
    """Prefilter candidates without treating API order as visible Maps rank."""

    def __init__(self, api_key: str, *, post: Callable = requests.post):
        if not api_key:
            raise ValueError("Google Places API key is required")
        self._api_key = api_key
        self._post = post
        self.request_count = 0

    def text_search(self, query: str, *, state_code: str | None = None,
                    county_name: str | None = None, max_pages: int = 1,
                    missing_website_only: bool = False) -> list[PlaceCandidate]:
        """Return qualification facts from at most 60 official API results.

        The returned sequence is deliberately not exposed as a rank. Only the
        later signed-out browser capture can establish visible Maps order.
        """
        if not 1 <= int(max_pages) <= MAX_PAGES:
            raise ValueError(f"max_pages must be between 1 and {MAX_PAGES}")
        page_token = None
        raw_results: list[dict] = []
        seen: set[str] = set()
        self.request_count = 0
        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self._api_key,
            "X-Goog-FieldMask": FIELD_MASK,
        }
        for _ in range(int(max_pages)):
            body = {
                "textQuery": query,
                "languageCode": "en",
                "regionCode": "US",
                "pageSize": PAGE_SIZE,
            }
            if page_token:
                body["pageToken"] = page_token
            try:
                response = self._post(
                    TEXT_SEARCH_URL, headers=headers, json=body, timeout=45,
                )
                self.request_count += 1
                response.raise_for_status()
                payload = response.json()
            except Exception as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                suffix = f" (HTTP {status})" if status else ""
                raise RuntimeError(f"Google Places Text Search failed{suffix}") from None
            for raw in payload.get("places") or ():
                place_id = str(raw.get("id") or "")
                if place_id and place_id not in seen:
                    seen.add(place_id)
                    raw_results.append(raw)
            page_token = payload.get("nextPageToken")
            if not page_token:
                break

        results = []
        for raw in raw_results:
            rating = float(raw.get("rating") or 0)
            reviews = int(raw.get("userRatingCount") or 0)
            website_uri = raw.get("websiteUri")
            if rating < 4.2 or reviews < 20:
                continue
            if missing_website_only and website_uri:
                continue
            results.append(PlaceCandidate(
                place_id=str(raw.get("id") or ""),
                name=str((raw.get("displayName") or {}).get("text") or "").strip(),
                formatted_address=str(raw.get("formattedAddress") or ""),
                phone=raw.get("nationalPhoneNumber"),
                rating=rating,
                review_count=reviews,
                website_uri=website_uri,
                state_code=state_code.upper() if state_code else None,
                state_name=state_name(state_code),
                county_name=normalize_county(county_name),
            ))
        return [item for item in results if item.place_id and item.name]
