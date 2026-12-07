# @status: green — the per-run inputs, in one validated place
# @issues: none
# @todo: none
#
# Everything that changes between prospects lives here and nowhere else. The Example run
# proved the pipeline by hardcoding the query, two place ids and a competitor site into
# the capture script, which made the second run a copy-paste job — and copy-paste is how
# a reel ends up narrating one business over another's footage.
#
# The brief is read before a single Google request is made, so a missing field stops the
# run at zero cost rather than after a capture has been spent against the daily cap.
#
# What is NOT here: anything observed. The brief says who we are auditing and what to
# search for. What Google returned, where the target ranked, whether a website control
# exists — all of that is capture output, and mixing the two is how an assumption gets
# laundered into evidence.

"""Load and validate the inputs a capture run needs before it starts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Six pages of ten is the depth the narration's "I went N deep" is worth saying. Fewer
# reads as a token effort; more spends captures against the daily cap for little.
DEFAULT_PAGES = 6


class BriefInvalid(Exception):
    """The run cannot start, and no request has been made."""


@dataclass(frozen=True)
class Party:
    """One side of the comparison."""

    name: str
    place_id: str
    name_variants: tuple[str, ...] = ()
    website: str | None = None

    @property
    def profile_url(self) -> str:
        return f"https://www.google.com/maps/place/?q=place_id:{self.place_id}"

    @property
    def variants(self) -> tuple[str, ...]:
        """Every spelling the absence check must rule out, name included.

        An absence proved against one spelling is not an absence. "Example & Sons"
        and "Example and Sons" are the same business to a customer and different
        strings to a matcher.
        """
        return tuple(dict.fromkeys((self.name, *self.name_variants)))


@dataclass(frozen=True)
class Brief:
    run: str
    entity_id: str
    trade: str
    city: str
    state: str
    prospect: Party
    competitor: Party
    geo_pin: dict[str, Any]
    phone: str | None = None
    pages: int = DEFAULT_PAGES

    @property
    def query(self) -> str:
        """SOP Step 2: trade + city + state, never the company name.

        Searching the company name asks whether Google can find a business by its own
        name, which it always can. The audit is about the search a customer runs.
        """
        return f"{self.trade} {self.city} {self.state}"

    @property
    def geolocation(self) -> dict[str, float]:
        return {"latitude": self.geo_pin["lat"], "longitude": self.geo_pin["lng"],
                "accuracy": 50}

    def to_manifest_business(self) -> dict[str, Any]:
        return {
            "name": self.prospect.name,
            "trade": self.trade,
            "city": self.city,
            "state": self.state,
            "query": self.query,
            "phone": self.phone,
            "profile_url": self.prospect.profile_url,
        }


def _require(data: dict, key: str, where: str) -> Any:
    if key not in data or data[key] in (None, ""):
        raise BriefInvalid(f"brief is missing {where}.{key}")
    return data[key]


def _party(data: dict, where: str) -> Party:
    return Party(
        name=_require(data, "name", where),
        place_id=_require(data, "place_id", where),
        name_variants=tuple(data.get("name_variants") or ()),
        website=data.get("website"),
    )


def load(path: Path | str) -> Brief:
    """Read a brief, or refuse to start."""
    path = Path(path)
    if not path.exists():
        raise BriefInvalid(f"no brief at {path}")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise BriefInvalid(f"brief at {path} is not valid JSON: {exc}") from exc

    pin = _require(data, "geo_pin", "<root>")
    for axis in ("lat", "lng", "label"):
        _require(pin, axis, "geo_pin")

    brief = Brief(
        run=_require(data, "run", "<root>"),
        entity_id=_require(data, "entity_id", "<root>"),
        trade=_require(data, "trade", "<root>"),
        city=_require(data, "city", "<root>"),
        state=_require(data, "state", "<root>"),
        prospect=_party(_require(data, "prospect", "<root>"), "prospect"),
        competitor=_party(_require(data, "competitor", "<root>"), "competitor"),
        geo_pin=pin,
        phone=data.get("phone"),
        pages=int(data.get("pages", DEFAULT_PAGES)),
    )

    if brief.prospect.place_id == brief.competitor.place_id:
        raise BriefInvalid(
            "prospect and competitor are the same place id; the comparison would be "
            "a business against itself"
        )
    if not brief.competitor.website:
        raise BriefInvalid(
            "competitor.website is required: the reel's contrast is a working website "
            "control against a missing one, and the working one has to be probed"
        )
    if brief.pages < 1:
        raise BriefInvalid(f"pages must be at least 1, got {brief.pages}")
    return brief
