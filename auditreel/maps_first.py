"""Shared identifiers for the direct Google Maps consumer contract."""

CONTRACT = "no-site-low-rank-maps-first-v1"
AUTHORITY = "consumer_maps_rank"
CAPTURE_ENTRYPOINT = "google_maps_direct"
LEGACY_CAPTURE_ENTRYPOINT = "google_search_to_maps"
SEARCH_SELECTOR = (
    '#searchboxinput,input[aria-label*="Search Google Maps"],'
    'input[name="q"][role="combobox"]'
)
