# @status: green, covered by tests/test_facts.py
# @issues: none
# @todo: none

"""Read one lead (and its strongest same-trade/metro competitor) from the
contractor-leads store into an ``AuditFacts`` value object.

The store is opened **read-only** (SQLite URI ``mode=ro``): AuditReel never
writes leads.db. The competitor, in A-P0, is auto-picked as the same-trade,
same-metro lead with the highest review_count (a real, large gap) unless an
explicit ``competitor_id`` is supplied. Any missing required field raises
``MissingFactError`` rather than shipping a half-built video.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from urllib.parse import quote_plus

# Website statuses we treat as "worth auditing on camera", a dead/outdated/
# missing site is the story. "OK" leads are competitors, not targets.
BAD_WEBSITE_STATUSES = ("NONE", "DEAD", "OUTDATED")

_REQUIRED = ("name", "trade", "city", "review_count")

# Default minimum competitor:lead review ratio for a gap video to make sense.
DEFAULT_MIN_GAP_RATIO = 2.0

_DNC_MARKERS = ("dnc", "do not call", "do-not-call", "donotcall")


class MissingFactError(ValueError):
    """A field required to build the audit is absent or empty."""


class NotVideoReadyError(ValueError):
    """The lead exists but the gap thesis does not hold (no real review gap)."""


@dataclass(frozen=True)
class CompetitorFacts:
    entity_id: str
    name: str
    review_count: int
    rating: float | None
    maps_url: str


@dataclass(frozen=True)
class AuditFacts:
    entity_id: str
    name: str
    trade: str
    city: str
    state: str | None
    rating: float | None
    review_count: int
    website: str | None
    website_status: str | None
    maps_url: str
    flaw: str | None
    flaw_confidence: str | None
    best_review: dict | None
    owner_name: str | None
    owner_verified: bool
    score: int | None
    competitor: CompetitorFacts
    # None = not probed (trust the stored website_status); True/False = a live
    # render-time check. Guards against a stale "your site is dead" claim.
    website_live: bool | None = None

    @property
    def has_website(self) -> bool:
        return bool(self.website)

    @property
    def gap_ratio(self) -> float:
        """Competitor reviews per one of the lead's, the headline number."""
        return self.competitor.review_count / max(self.review_count, 1)


@dataclass(frozen=True)
class CaptureFacts:
    """Registry identity/contact used only to locate fresh browser evidence."""
    entity_id: str
    name: str
    trade: str
    city: str
    state: str
    phone: str
    owner_name: str | None
    owner_verified: bool
    source_url: str


def _connect_ro(db_path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _row_data(conn, entity_id):
    row = conn.execute(
        "SELECT data FROM leads WHERE entity_id = ?", (entity_id,)
    ).fetchone()
    if row is None:
        raise KeyError(entity_id)
    data = json.loads(row["data"])
    data["entity_id"] = entity_id
    return data


def _maps_url(data) -> str:
    """Prefer a stored Maps URL; otherwise build a Maps search from name+city."""
    for key in ("google_profile_url", "source_url"):
        url = data.get(key)
        if url and "google.com/maps" in url:
            return url
    query = " ".join(
        p for p in (data.get("name"), data.get("city"), data.get("state")) if p
    )
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(query)


def _to_int(value):
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None


def _is_dnc(data) -> bool:
    """A do-not-call / suppressed business must not be featured on camera."""
    if data.get("dnc") or data.get("do_not_call"):
        return True
    reasons = " ".join(str(r) for r in (data.get("disqualify_reasons") or [])).lower()
    return any(marker in reasons for marker in _DNC_MARKERS)


def _pick_competitor(conn, lead):
    """Highest-review-count non-DNC lead sharing the target's trade and city."""
    rows = conn.execute(
        "SELECT entity_id, data FROM leads WHERE suppressed = 0 AND trade = ?"
        " AND entity_id != ?",
        (lead["trade"], lead["entity_id"]),
    ).fetchall()
    best = None
    best_reviews = -1
    for row in rows:
        data = json.loads(row["data"])
        if data.get("city") != lead.get("city") or _is_dnc(data):
            continue
        reviews = _to_int(data.get("review_count")) or 0
        if reviews > best_reviews:
            best_reviews = reviews
            data["entity_id"] = row["entity_id"]
            best = data
    return best


def _competitor_facts(data) -> CompetitorFacts:
    reviews = _to_int(data.get("review_count"))
    if not reviews:
        raise MissingFactError("competitor has no review_count")
    return CompetitorFacts(
        entity_id=data["entity_id"],
        name=data.get("name") or "a top competitor",
        review_count=reviews,
        rating=data.get("rating"),
        maps_url=_maps_url(data),
    )


def load_facts(db_path, entity_id, competitor_id=None,
               min_gap_ratio=DEFAULT_MIN_GAP_RATIO) -> AuditFacts:
    """Load ``entity_id`` (and a competitor) into AuditFacts, or raise.

    ``KeyError`` if the entity is unknown; ``MissingFactError`` if a required
    field is empty or no competitor can be found; ``NotVideoReadyError`` if the
    competitor's review count is under ``min_gap_ratio`` x the lead's (no gap
    thesis, a market-leading lead would otherwise get a backwards video).
    """
    conn = _connect_ro(db_path)
    try:
        lead = _row_data(conn, entity_id)

        for field in _REQUIRED:
            value = lead.get(field)
            if value in (None, "", []):
                raise MissingFactError(f"lead {entity_id} missing required field: {field}")

        review_count = _to_int(lead.get("review_count"))
        if not review_count:
            raise MissingFactError(f"lead {entity_id} has no review_count")

        if competitor_id:
            comp_data = _row_data(conn, competitor_id)
        else:
            comp_data = _pick_competitor(conn, lead)
        if comp_data is None:
            raise MissingFactError(
                f"no same-trade/metro competitor found for {entity_id}"
            )
        competitor = _competitor_facts(comp_data)
        if competitor.review_count < min_gap_ratio * review_count:
            raise NotVideoReadyError(
                f"{entity_id}: competitor {competitor.review_count} reviews vs lead "
                f"{review_count} is under the {min_gap_ratio}x gap threshold"
            )
    finally:
        conn.close()

    return AuditFacts(
        entity_id=entity_id,
        name=lead["name"],
        trade=lead["trade"],
        city=lead["city"],
        state=lead.get("state"),
        rating=lead.get("rating"),
        review_count=review_count,
        website=lead.get("website"),
        website_status=lead.get("website_status"),
        maps_url=_maps_url(lead),
        flaw=lead.get("flaw"),
        flaw_confidence=lead.get("flaw_confidence"),
        best_review=lead.get("best_review"),
        owner_name=lead.get("owner_name"),
        owner_verified=bool(lead.get("owner_verified")),
        score=_to_int(lead.get("score")),
        competitor=competitor,
    )


def load_capture_facts(db_path, entity_id: str) -> CaptureFacts:
    """Load only durable identity/contact; Maps supplies all volatile proof."""
    conn = _connect_ro(db_path)
    try:
        row = conn.execute(
            "SELECT phone, suppressed, data FROM leads WHERE entity_id = ?", (entity_id,)
        ).fetchone()
        if row is None:
            raise KeyError(entity_id)
        data = json.loads(row["data"])
    finally:
        conn.close()
    if row["suppressed"] or _is_dnc(data):
        raise NotVideoReadyError(f"lead {entity_id} is suppressed or do-not-contact")
    values = {
        "name": data.get("name"),
        "trade": data.get("trade"),
        "city": data.get("city"),
        "state": data.get("state"),
        "phone": row["phone"] or data.get("phone"),
        "source_url": data.get("source_url"),
    }
    missing = [key for key, value in values.items() if not value]
    if missing:
        raise MissingFactError(
            f"lead {entity_id} capture identity incomplete: {', '.join(missing)}"
        )
    return CaptureFacts(
        entity_id=entity_id,
        name=str(values["name"]),
        trade=str(values["trade"]),
        city=str(values["city"]),
        state=str(values["state"]),
        phone=str(values["phone"]),
        owner_name=data.get("owner_name"),
        owner_verified=bool(data.get("owner_verified")),
        source_url=str(values["source_url"]),
    )
