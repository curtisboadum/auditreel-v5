"""Versioned fail-closed contracts shared by the AuditReel skill stages."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass

from auditreel import maps_first


OBJECTIVE_SEVERE_WEBSITE_KINDS = {
    "dead_link",
    "broken_primary_action",
    "unusable_mobile_layout",
    "blocking_overlay",
    "fatal_page_error",
    "broken_above_fold_media",
}


@dataclass(frozen=True)
class AuditCandidate:
    entity_id: str
    name: str
    place_id: str
    query: str
    city: str
    state_code: str
    state_name: str
    county_name: str | None
    phone: str | None
    formatted_address: str
    profile_url: str
    target_rank: int
    above_fold_count: int
    rating: float
    review_count: int
    competitor_name: str
    competitor_rank: int
    competitor_review_count: int
    competitor_sponsored: bool
    website_state: str
    decision_maker_source: str
    website_findings: tuple[dict, ...] = ()
    decision_maker_role: str = "Owner or general manager"
    contract: str = "no-site-low-rank-v1"
    evidence_authority: str = "consumer_maps_rank"
    capture_entrypoint: str = maps_first.LEGACY_CAPTURE_ENTRYPOINT
    schema: str = "auditreel.audit-candidate/v3"

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class CandidateDecision:
    eligible: bool
    reasons: tuple[str, ...]
    website_lane: str | None


@dataclass(frozen=True)
class StageResult:
    stage: str
    status: str
    input_hash: str
    output_hash: str | None
    artifact: str | None
    reasons: tuple[str, ...] = ()
    schema: str = "auditreel.skill-stage-result/v1"


def content_hash(value) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _objective_severe_finding(findings: tuple[dict, ...]) -> dict | None:
    for finding in findings:
        box = finding.get("bbox") or {}
        exact_box = all(float(box.get(key) or 0) > 0 for key in ("width", "height"))
        exact_target = bool(finding.get("selector") and finding.get("expected_text"))
        if (
            finding.get("kind") in OBJECTIVE_SEVERE_WEBSITE_KINDS
            and int(finding.get("severity") or 0) >= 8
            and finding.get("objective") is True
            and exact_box
            and exact_target
        ):
            return finding
    return None


def qualify_candidate(candidate: AuditCandidate) -> CandidateDecision:
    reasons: list[str] = []
    expected_authorities = {
        "no-site-low-rank-v1": "consumer_maps_rank",
        maps_first.CONTRACT: maps_first.AUTHORITY,
        "google-places-relevance-v1": "places_ui_relevance",
    }
    expected_entrypoints = {
        "no-site-low-rank-v1": maps_first.LEGACY_CAPTURE_ENTRYPOINT,
        maps_first.CONTRACT: maps_first.CAPTURE_ENTRYPOINT,
        "google-places-relevance-v1": "google_places_ui",
    }
    if candidate.contract not in expected_authorities:
        reasons.append("unknown_audit_contract")
    elif candidate.evidence_authority != expected_authorities[candidate.contract]:
        reasons.append("contract_evidence_authority_mismatch")
    if (candidate.contract in expected_entrypoints
            and candidate.capture_entrypoint != expected_entrypoints[candidate.contract]):
        reasons.append("contract_capture_entrypoint_mismatch")
    if candidate.target_rank <= candidate.above_fold_count:
        reasons.append("target_above_fold")
    if candidate.rating < 4.2:
        reasons.append("rating_below_4.2")
    if candidate.review_count < 20:
        reasons.append("review_count_below_20")
    gap = candidate.competitor_review_count - candidate.review_count
    ratio = candidate.competitor_review_count / max(candidate.review_count, 1)
    if gap < 50:
        reasons.append("review_gap_below_50")
    if ratio < 2:
        reasons.append("review_ratio_below_2")
    if candidate.competitor_sponsored or candidate.competitor_rank >= candidate.target_rank:
        reasons.append("comparable_competitor_missing")
    if not candidate.phone:
        reasons.append("contact_phone_missing")
    if (not candidate.place_id or not candidate.name or not candidate.city
            or not candidate.state_name or not candidate.formatted_address
            or not candidate.profile_url):
        reasons.append("entity_identity_incomplete")
    if not candidate.decision_maker_source or not candidate.decision_maker_role:
        reasons.append("decision_maker_provenance_missing")

    # V1 is deliberately one narrow creative lane. Dead links and bad-site
    # audits require different proof choreography and must not silently fall
    # through to the no-website template.
    lane = "missing_website" if candidate.website_state == "missing_link" else None
    if lane is None:
        reasons.append("missing_website_required")
    return CandidateDecision(not reasons, tuple(reasons), lane)
