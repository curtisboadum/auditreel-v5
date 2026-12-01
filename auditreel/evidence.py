"""Fail-closed, provenance-tagged evidence for one signed-out Maps search.

Browser code produces a small inert payload. This module validates and converts
that payload into the only facts narration and rendering may consume.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse

from auditreel import maps_first


class EvidenceBlockedError(ValueError):
    """Live evidence is missing, stale, blocked, or unsuitable for a reel."""


class EvidenceAuthority(str, Enum):
    """The authority and precise meaning of an observed result position."""

    CONSUMER_MAPS_RANK = "consumer_maps_rank"
    PLACES_UI_RELEVANCE = "places_ui_relevance"


@dataclass(frozen=True)
class BoundingBox:
    x: float
    y: float
    width: float
    height: float

    @classmethod
    def from_value(cls, value: Mapping | None) -> "BoundingBox | None":
        if not value:
            return None
        box = cls(*(float(value[key]) for key in ("x", "y", "width", "height")))
        if box.width <= 0 or box.height <= 0:
            raise EvidenceBlockedError("invalid DOM bounding box")
        return box

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class SearchResult:
    name: str
    rank: int
    rating: float | None
    review_count: int | None
    above_fold: bool
    profile_url: str
    website_state: str = "unknown"
    website_url: str | None = None
    social_states: dict[str, str] = field(default_factory=dict)
    owner_response_samples: tuple[str, ...] = ()
    photo_count: int | None = None
    category: str | None = None
    sponsored: bool = False
    place_id: str | None = None
    phone: str | None = None
    address: str | None = None
    website_uri_present: bool | None = None
    website_control_visible: bool | None = None
    bbox: BoundingBox | None = None
    fact_boxes: dict[str, BoundingBox] = field(default_factory=dict)

    def to_dict(self) -> dict:
        value = dataclasses.asdict(self)
        return value


@dataclass(frozen=True)
class Provenance:
    evidence_id: str
    kind: str
    value: object
    source_url: str
    captured_at: str
    screenshot_id: str | None = None
    bbox: BoundingBox | None = None

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class Screenshot:
    evidence_id: str
    path: str
    source_url: str
    captured_at: str
    sha256: str | None

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class SourceRights:
    lead_source: str = "existing_database"
    visual_capture: str = "attributed_one_off"
    bulk_maps_extraction: bool = False
    approval_evidence: str | None = None
    provider_terms_confirmed: bool = False


@dataclass(frozen=True)
class DecisionMaker:
    name: str | None = None
    role: str = "Owner or general manager"
    confidence: float = 0.0
    source_url: str | None = None


@dataclass(frozen=True)
class WebsiteFinding:
    finding_id: str
    kind: str
    severity: int
    description: str
    source_url: str
    captured_at: str
    bbox: BoundingBox
    selector: str = ""
    expected_text: str = ""


@dataclass(frozen=True)
class HeroQualification:
    eligible: bool
    reasons: tuple[str, ...]
    review_gap: int
    review_ratio: float
    decision_maker_mode: str


@dataclass(frozen=True)
class EvidenceBundle:
    query: str
    captured_at: str
    source_url: str
    signed_out: bool
    target_name: str
    target_rank: int
    above_fold_count: int
    visible_results: tuple[SearchResult, ...]
    target: SearchResult
    competitor: SearchResult
    screenshots: tuple[Screenshot, ...]
    provenance: dict[str, Provenance]
    source_rights: SourceRights = field(default_factory=SourceRights)
    decision_maker: DecisionMaker = field(default_factory=DecisionMaker)
    website_findings: tuple[WebsiteFinding, ...] = ()
    authority: EvidenceAuthority = EvidenceAuthority.CONSUMER_MAPS_RANK
    position_semantics: str = "signed_out_consumer_maps_position"
    query_parameters: dict[str, object] = field(default_factory=dict)
    attribution_visible: bool = False
    expires_at: str | None = None
    controlled_origin: str | None = None
    capture_entrypoint: str = maps_first.LEGACY_CAPTURE_ENTRYPOINT
    capture_schema: str = "auditreel.evidence/v3"

    @property
    def results_before_target(self) -> int:
        return max(0, self.target_rank - 1)

    @property
    def sponsored_before_target(self) -> int:
        return sum(item.sponsored for item in self.visible_results if item.rank < self.target_rank)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    def write(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True))


def qualify_hero_prospect(bundle: EvidenceBundle, *, min_rating: float = 4.2,
                          min_reviews: int = 20, min_gap: int = 50,
                          min_ratio: float = 2.0,
                          decision_maker_confidence: float = 0.80) -> HeroQualification:
    """Apply every hero-reel gate without filling missing facts by inference."""
    reasons: list[str] = []
    rating = bundle.target.rating
    target_reviews = bundle.target.review_count
    competitor_reviews = bundle.competitor.review_count
    if rating is None or rating < min_rating:
        reasons.append("rating_below_4.2")
    if target_reviews is None or target_reviews < min_reviews:
        reasons.append("review_count_below_20")
    gap = max(0, (competitor_reviews or 0) - (target_reviews or 0))
    ratio = (competitor_reviews or 0) / max(target_reviews or 0, 1)
    if competitor_reviews is None or gap < min_gap:
        reasons.append("review_gap_below_50")
    if competitor_reviews is None or ratio < min_ratio:
        reasons.append("review_ratio_below_2")
    if bundle.competitor.sponsored or bundle.competitor.rank >= bundle.target.rank:
        reasons.append("comparable_competitor_missing")
    if bundle.target.above_fold or bundle.target_rank <= bundle.above_fold_count:
        reasons.append("target_visible_in_initial_viewport")
    if bundle.target.website_state != "missing_link":
        reasons.append("missing_website_required")
    rights = bundle.source_rights
    if (rights.bulk_maps_extraction
            or rights.visual_capture != "attributed_one_off"
            or not rights.lead_source
            or rights.lead_source == "google_maps_bulk_scrape"):
        reasons.append("source_rights_unverified")
    if bundle.authority == EvidenceAuthority.PLACES_UI_RELEVANCE:
        if (not rights.provider_terms_confirmed or not rights.approval_evidence
                or not bundle.attribution_visible):
            reasons.append("places_ui_approval_or_attribution_missing")
        if (bundle.target.website_uri_present is not False
                or bundle.target.website_control_visible is not False):
            reasons.append("places_ui_missing_website_dual_proof_required")
    mode = (
        "named" if bundle.decision_maker.name
        and bundle.decision_maker.confidence >= decision_maker_confidence
        else "role_only"
    )
    return HeroQualification(not reasons, tuple(reasons), gap, ratio, mode)


_WEBSITE_STATES = {"linked", "missing_link", "dead_link", "unknown"}
_SOCIAL_STATES = {"linked", "missing", "unknown"}


def _normalized(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.lower()))


def _target_match(candidate: str, requested: str) -> bool:
    left, right = _normalized(candidate), _normalized(requested)
    return left == right or left.startswith(right + " ") or right.startswith(left + " ")


def _parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise EvidenceBlockedError("capture timestamp is invalid") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _screenshot(path: str, source_url: str, captured_at: str) -> Screenshot:
    file_path = Path(path)
    digest = hashlib.sha256(file_path.read_bytes()).hexdigest() if file_path.is_file() else None
    return Screenshot("search.screenshot", path, source_url, captured_at, digest)


def _result(raw: Mapping, ordinal: int) -> SearchResult:
    name = str(raw.get("name") or "").strip()
    rank = int(raw.get("rank") or ordinal)
    if not name or rank < 1:
        raise EvidenceBlockedError("result card missing name or rank")
    website_state = str(raw.get("website_state") or "unknown")
    if website_state not in _WEBSITE_STATES:
        raise EvidenceBlockedError(f"unknown website state: {website_state}")
    social = dict(raw.get("social_states") or {})
    if any(value not in _SOCIAL_STATES for value in social.values()):
        raise EvidenceBlockedError("unknown social state value")
    rating = float(raw["rating"]) if raw.get("rating") is not None else None
    reviews = int(raw["review_count"]) if raw.get("review_count") is not None else None
    fact_boxes = {
        key: BoundingBox.from_value(value)
        for key, value in dict(raw.get("fact_boxes") or {}).items()
        if value
    }
    return SearchResult(
        name=name,
        rank=rank,
        rating=rating,
        review_count=reviews,
        above_fold=bool(raw.get("above_fold")),
        profile_url=str(raw.get("profile_url") or ""),
        website_state=website_state,
        website_url=raw.get("website_url"),
        social_states=social,
        owner_response_samples=tuple(raw.get("owner_response_samples") or ()),
        photo_count=int(raw["photo_count"]) if raw.get("photo_count") is not None else None,
        category=raw.get("category"),
        sponsored=bool(raw.get("sponsored")),
        place_id=raw.get("place_id"),
        phone=raw.get("phone"),
        address=raw.get("address"),
        website_uri_present=(bool(raw["website_uri_present"])
                             if raw.get("website_uri_present") is not None else None),
        website_control_visible=(bool(raw["website_control_visible"])
                                 if raw.get("website_control_visible") is not None else None),
        bbox=BoundingBox.from_value(raw.get("bbox")),
        fact_boxes=fact_boxes,
    )


def _add_result_provenance(index: dict[str, Provenance], prefix: str,
                           result: SearchResult, source_url: str,
                           captured_at: str) -> None:
    values = {
        "rank": result.rank,
        "name": result.name,
        "rating": result.rating,
        "review_count": result.review_count,
        "website_state": result.website_state,
        "website_url": result.website_url,
        "photo_count": result.photo_count,
        "owner_responses": list(result.owner_response_samples),
        "social_states": result.social_states,
        "sponsored": result.sponsored,
        "place_id": result.place_id,
        "phone": result.phone,
        "address": result.address,
        "website_uri_present": result.website_uri_present,
        "website_control_visible": result.website_control_visible,
    }
    for fact, value in values.items():
        if value is None:
            continue
        evidence_id = f"{prefix}.{fact}"
        index[evidence_id] = Provenance(
            evidence_id, fact, value, result.profile_url or source_url, captured_at,
            screenshot_id=("search.screenshot" if fact in {"rank", "name"}
                           else f"{prefix}.profile_screenshot"),
            bbox=result.fact_boxes.get(fact, result.bbox),
        )


def build_evidence_bundle(payload: Mapping, target_name: str, *,
                          max_age_hours: float = 24) -> EvidenceBundle:
    """Validate a browser capture and select the first comparable result above target."""
    blocked = payload.get("blocked")
    if blocked:
        raise EvidenceBlockedError(f"live search blocked: {blocked}")
    try:
        authority = EvidenceAuthority(
            str(payload.get("authority") or EvidenceAuthority.CONSUMER_MAPS_RANK.value)
        )
    except ValueError as exc:
        raise EvidenceBlockedError("unknown evidence authority") from exc
    if (authority == EvidenceAuthority.CONSUMER_MAPS_RANK
            and payload.get("signed_out", True) is not True):
        raise EvidenceBlockedError("capture was not signed out")
    captured_at = str(payload.get("captured_at") or "")
    age = datetime.now(timezone.utc) - _parse_time(captured_at)
    if age.total_seconds() > max_age_hours * 3600:
        raise EvidenceBlockedError("capture is stale")
    source_url = str(payload.get("source_url") or "")
    query = str(payload.get("query") or "").strip()
    capture_entrypoint = str(payload.get("capture_entrypoint") or (
        "google_places_ui" if authority == EvidenceAuthority.PLACES_UI_RELEVANCE
        else maps_first.LEGACY_CAPTURE_ENTRYPOINT
    ))
    controlled_origin = str(payload.get("controlled_origin") or "").rstrip("/") or None
    if not query:
        raise EvidenceBlockedError("capture lacks query provenance")
    if authority == EvidenceAuthority.CONSUMER_MAPS_RANK:
        if "google.com/maps" not in source_url:
            raise EvidenceBlockedError("capture lacks Maps query provenance")
        if capture_entrypoint not in {
            maps_first.LEGACY_CAPTURE_ENTRYPOINT, maps_first.CAPTURE_ENTRYPOINT,
        }:
            raise EvidenceBlockedError("unknown consumer Maps capture entrypoint")
    else:
        source = urlparse(source_url)
        origin = urlparse(controlled_origin or "")
        if (source.scheme, source.hostname, source.port) != (
                origin.scheme, origin.hostname, origin.port):
            raise EvidenceBlockedError("Places UI capture is outside its controlled origin")
        if source.hostname not in {"127.0.0.1", "localhost"}:
            raise EvidenceBlockedError("Places UI V1 permits only the local controlled origin")
        if payload.get("position_semantics") != "standardized_google_places_relevance":
            raise EvidenceBlockedError("Places UI position semantics are missing")
        parameters = dict(payload.get("query_parameters") or {})
        expected = {
            "text_query": query,
            "rank_preference": "RELEVANCE",
            "language_code": "en",
            "region_code": "US",
        }
        if any(parameters.get(key) != value for key, value in expected.items()):
            raise EvidenceBlockedError("Places UI query parameters are incomplete or inconsistent")
        if payload.get("attribution_visible") is not True:
            raise EvidenceBlockedError("Places UI attribution was not visibly verified")
        expires_at = str(payload.get("expires_at") or "")
        if not expires_at or datetime.now(timezone.utc) >= _parse_time(expires_at):
            raise EvidenceBlockedError("Places UI evidence has expired")

    results = tuple(sorted(
        (_result(raw, i) for i, raw in enumerate(payload.get("results") or (), 1)),
        key=lambda item: item.rank,
    ))
    target = next((item for item in results if _target_match(item.name, target_name)), None)
    if target is None:
        raise EvidenceBlockedError(f"target {target_name!r} not found in captured results")
    if target.bbox is None:
        raise EvidenceBlockedError("target result lacks a DOM bounding box")
    if authority == EvidenceAuthority.PLACES_UI_RELEVANCE:
        if not target.place_id or any(not item.place_id for item in results):
            raise EvidenceBlockedError("Places UI results require exact Place IDs")
        if target.website_state == "missing_link" and (
                target.website_uri_present is not False
                or target.website_control_visible is not False):
            raise EvidenceBlockedError(
                "Places UI missing Website requires absent websiteUri and Website control"
            )
    competitors = [item for item in results if item.rank < target.rank and item.bbox is not None]
    if not competitors:
        raise EvidenceBlockedError("no comparable result ranks above target")
    selected_competitor = str(payload.get("competitor_name") or "").strip()
    competitor = (
        next((item for item in competitors if _target_match(item.name, selected_competitor)), None)
        if selected_competitor else None
    ) or min(competitors, key=lambda item: item.rank)
    if not any(item.above_fold for item in competitors):
        raise EvidenceBlockedError("no above-fold competitor evidence")

    screenshot_values = list(payload.get("screenshots") or ())
    if not screenshot_values:
        screenshot_values = [{
            "evidence_id": "search.screenshot",
            "path": str(payload.get("screenshot") or ""),
            "source_url": source_url,
        }]
    screenshots = tuple(
        dataclasses.replace(
            _screenshot(str(item.get("path") or ""),
                        str(item.get("source_url") or source_url), captured_at),
            evidence_id=str(item.get("evidence_id") or "search.screenshot"),
        )
        for item in screenshot_values
    )
    provenance: dict[str, Provenance] = {
        "search.query": Provenance("search.query", "query", query, source_url, captured_at,
                                     "search.screenshot"),
        "search.signed_out": Provenance(
            "search.signed_out", "capture_mode",
            authority == EvidenceAuthority.CONSUMER_MAPS_RANK,
                                          source_url, captured_at, "search.screenshot"),
        "search.above_fold_count": Provenance(
            "search.above_fold_count", "count",
            sum(1 for item in results if item.above_fold), source_url, captured_at,
            "search.screenshot",
        ),
        "search.sponsored_before_target": Provenance(
            "search.sponsored_before_target", "count",
            sum(item.sponsored for item in results if item.rank < target.rank),
            source_url, captured_at, "search.screenshot",
        ),
    }
    _add_result_provenance(provenance, "target", target, source_url, captured_at)
    _add_result_provenance(provenance, "competitor", competitor, source_url, captured_at)
    rights_value = dict(payload.get("source_rights") or {})
    source_rights = SourceRights(
        lead_source=str(rights_value.get("lead_source") or "existing_database"),
        visual_capture=str(rights_value.get("visual_capture") or "attributed_one_off"),
        bulk_maps_extraction=bool(rights_value.get("bulk_maps_extraction", False)),
        approval_evidence=(str(rights_value["approval_evidence"])
                           if rights_value.get("approval_evidence") else None),
        provider_terms_confirmed=bool(rights_value.get("provider_terms_confirmed", False)),
    )
    decision_value = dict(payload.get("decision_maker") or {})
    decision_maker = DecisionMaker(
        name=(str(decision_value["name"]).strip() if decision_value.get("name") else None),
        role=str(decision_value.get("role") or "Owner or general manager"),
        confidence=float(decision_value.get("confidence") or 0),
        source_url=decision_value.get("source_url"),
    )
    website_findings = tuple(
        WebsiteFinding(
            finding_id=str(item.get("finding_id") or "").strip(),
            kind=str(item.get("kind") or "").strip(),
            severity=int(item.get("severity") or 0),
            description=str(item.get("description") or "").strip(),
            source_url=str(item.get("source_url") or target.website_url or source_url),
            captured_at=str(item.get("captured_at") or captured_at),
            bbox=BoundingBox.from_value(item.get("bbox")),
            selector=str(item.get("selector") or ""),
            expected_text=str(item.get("expected_text") or ""),
        )
        for item in (payload.get("website_findings") or ())
    )
    if any(not item.finding_id or not item.kind or not item.description or item.bbox is None
           for item in website_findings):
        raise EvidenceBlockedError("website finding lacks provenance or DOM bounding box")
    for item in website_findings:
        provenance[item.finding_id] = Provenance(
            item.finding_id, item.kind, item.description, item.source_url,
            item.captured_at, "target.website_screenshot", item.bbox,
        )
    return EvidenceBundle(
        query=query,
        captured_at=captured_at,
        source_url=source_url,
        signed_out=(authority == EvidenceAuthority.CONSUMER_MAPS_RANK),
        target_name=target.name,
        target_rank=target.rank,
        above_fold_count=sum(1 for item in results if item.above_fold),
        visible_results=results,
        target=target,
        competitor=competitor,
        screenshots=screenshots,
        provenance=provenance,
        source_rights=source_rights,
        decision_maker=decision_maker,
        website_findings=website_findings,
        authority=authority,
        position_semantics=str(payload.get("position_semantics") or (
            "signed_out_consumer_maps_position" if authority == EvidenceAuthority.CONSUMER_MAPS_RANK
            else "standardized_google_places_relevance"
        )),
        query_parameters=dict(payload.get("query_parameters") or {}),
        attribution_visible=bool(payload.get("attribution_visible", False)),
        expires_at=(str(payload["expires_at"]) if payload.get("expires_at") else None),
        controlled_origin=controlled_origin,
        capture_entrypoint=capture_entrypoint,
    )
