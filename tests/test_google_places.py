"""Official Places discovery is a prefilter; live Maps remains rank authority."""

from auditreel.google_places import GooglePlacesClient


def test_text_search_requests_only_qualification_fields_and_keeps_full_location():
    captured = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"places": [{
                "id": "place-1",
                "displayName": {"text": "Example Dry Roofing"},
                "formattedAddress": "10 Main Street, Tampa, FL 33602",
                "nationalPhoneNumber": "(813) 555-0199",
                "rating": 4.7,
                "userRatingCount": 31,
            }]}

    def post(url, **kwargs):
        captured.update({"url": url, **kwargs})
        return Response()

    places = GooglePlacesClient("secret", post=post).text_search(
        "roofing Tampa FL", state_code="FL", county_name="Hillsborough Co."
    )

    assert captured["headers"]["X-Goog-FieldMask"] == (
        "places.id,places.displayName,places.formattedAddress,"
        "places.nationalPhoneNumber,places.rating,places.userRatingCount,places.websiteUri,"
        "nextPageToken"
    )
    assert captured["json"]["pageSize"] == 20
    assert places[0].place_id == "place-1"
    assert places[0].state_name == "Florida"
    assert places[0].county_name == "Hillsborough County"
    assert places[0].website_uri is None


def test_places_prefilter_rejects_low_rating_or_low_review_candidates():
    response = type("Response", (), {
        "raise_for_status": lambda self: None,
        "json": lambda self: {"places": [
            {"id": "low-reviews", "displayName": {"text": "A"},
             "rating": 4.9, "userRatingCount": 19},
            {"id": "low-rating", "displayName": {"text": "B"},
             "rating": 4.1, "userRatingCount": 90},
            {"id": "passes", "displayName": {"text": "C"},
             "rating": 4.5, "userRatingCount": 20},
        ]},
    })()
    client = GooglePlacesClient("secret", post=lambda *args, **kwargs: response)
    assert [item.place_id for item in client.text_search("plumber Austin TX")] == ["passes"]


def test_text_search_pages_at_most_sixty_and_filters_websites():
    calls = []

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self.payload

    def post(_url, **kwargs):
        calls.append(kwargs["json"])
        page = len(calls)
        payload = {"places": [{
            "id": f"place-{page}", "displayName": {"text": f"Place {page}"},
            "formattedAddress": "1 Main St, Tampa, FL", "rating": 4.8,
            "userRatingCount": 30,
            **({"websiteUri": "https://example.com"} if page == 2 else {}),
        }]}
        if page < 3:
            payload["nextPageToken"] = f"token-{page}"
        return Response(payload)

    client = GooglePlacesClient("secret", post=post)
    places = client.text_search(
        "roofing Tampa FL", max_pages=3, missing_website_only=True,
    )

    assert [item.place_id for item in places] == ["place-1", "place-3"]
    assert calls[0].get("pageToken") is None
    assert calls[1]["pageToken"] == "token-1"
    assert calls[2]["pageToken"] == "token-2"
    assert client.request_count == 3


def test_text_search_error_never_leaks_api_key():
    def fail(*_args, **_kwargs):
        raise RuntimeError("request failed with secret-key-value")

    client = GooglePlacesClient("secret-key-value", post=fail)
    try:
        client.text_search("roofing Tampa FL")
    except RuntimeError as exc:
        assert "secret-key-value" not in str(exc)
        assert "Google Places Text Search failed" in str(exc)
    else:
        raise AssertionError("expected sanitized API failure")
