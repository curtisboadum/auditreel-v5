"""Canonical spoken US location names for scripts, captions, and TTS."""

from __future__ import annotations

import re


STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "DC": "District of Columbia",
}

_STATE_TOKEN = re.compile(
    r"(?<![A-Za-z])(" + "|".join(sorted(STATE_NAMES, key=len, reverse=True)) + r")(?![A-Za-z])"
)
_COUNTY_TOKEN = re.compile(r"\bCo\.(?=\s*(?:,|$))", re.IGNORECASE)


def expand_spoken_locations(text: str) -> str:
    """Expand postal state codes and county abbreviations in narration text."""
    expanded = _COUNTY_TOKEN.sub("County", str(text or ""))
    return _STATE_TOKEN.sub(lambda match: STATE_NAMES[match.group(1).upper()], expanded)


def find_spoken_location_abbreviations(text: str) -> list[str]:
    """Return location abbreviations that would be pronounced as letters."""
    values = [match.group(0) for match in _STATE_TOKEN.finditer(str(text or ""))]
    values.extend(match.group(0) for match in _COUNTY_TOKEN.finditer(str(text or "")))
    return values


def state_name(code: str | None) -> str | None:
    if not code:
        return None
    value = str(code).strip()
    return STATE_NAMES.get(value.upper(), value)


def normalize_county(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = _COUNTY_TOKEN.sub("County", str(value).strip())
    if not re.search(r"\bCounty$", cleaned, re.IGNORECASE):
        cleaned += " County"
    return cleaned
