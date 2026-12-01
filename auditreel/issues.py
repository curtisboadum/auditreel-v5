"""Evidence-only issue scoring and customer-perspective sales narration."""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass

from auditreel import maps_first
from auditreel.evidence import EvidenceAuthority, EvidenceBundle
from auditreel.locations import STATE_NAMES, expand_spoken_locations, find_spoken_location_abbreviations


@dataclass(frozen=True)
class AuditIssue:
    issue_type: str
    severity: int
    customer_impact: str
    evidence_ids: tuple[str, ...]
    narration_variant: str

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class NarrationSentence:
    text: str
    evidence_ids: tuple[str, ...]

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class AuditBeat:
    key: str
    sentences: tuple[NarrationSentence, ...]
    evidence_ids: tuple[str, ...]
    on_screen_text: str
    focus_evidence_id: str | None

    @property
    def spoken_text(self) -> str:
        return " ".join(sentence.text for sentence in self.sentences)

    def to_dict(self) -> dict:
        value = dataclasses.asdict(self)
        value["spoken_text"] = self.spoken_text
        return value


def select_issues(bundle: EvidenceBundle) -> list[AuditIssue]:
    """Return mandatory visibility plus up to two high-confidence weaknesses."""
    issues = [AuditIssue(
        "search_visibility",
        min(10, 5 + bundle.results_before_target // 2),
        "Customers see other result cards before they reach this profile.",
        ("search.query", "target.rank", "search.above_fold_count"),
        "rank_below_first_screen",
    )]
    if bundle.target.website_state in {"missing_link", "dead_link"}:
        issues.append(AuditIssue(
            "website_friction", 8,
            "A comparison shopper has no working website path from the profile.",
            ("target.website_state",), bundle.target.website_state,
        ))
    elif bundle.website_findings:
        finding = max(bundle.website_findings, key=lambda item: item.severity)
        issues.append(AuditIssue(
            "website_friction", finding.severity,
            finding.description,
            (finding.finding_id,), finding.kind,
        ))
    target_reviews = bundle.target.review_count
    competitor_reviews = bundle.competitor.review_count
    if target_reviews is not None and competitor_reviews is not None \
            and competitor_reviews >= max(20, target_reviews * 2):
        issues.append(AuditIssue(
            "review_gap", 7,
            "The first visible competitor presents more public proof at a glance.",
            ("target.review_count", "competitor.review_count"), "verified_count_gap",
        ))
    return sorted(issues, key=lambda issue: (issue.issue_type != "search_visibility", -issue.severity))[:3]


def _sentence(text: str, *evidence_ids: str) -> NarrationSentence:
    return NarrationSentence(text, tuple(evidence_ids))


def _beat(key: str, sentences: tuple[NarrationSentence, ...], on_screen: str,
          focus: str | None) -> AuditBeat:
    evidence = tuple(dict.fromkeys(
        evidence_id for sentence in sentences for evidence_id in sentence.evidence_ids
    ))
    return AuditBeat(key, sentences, evidence, on_screen, focus)


def build_customer_narrative(bundle: EvidenceBundle, issues: list[AuditIssue],
                             cta_url: str,
                             contract: str = "no-site-low-rank-v1") -> list[AuditBeat]:
    """Build the no-website/low-rank six-beat, native-cadence audit."""
    if bundle.target.website_state != "missing_link":
        raise ValueError("no-site-low-rank-v1 requires website_state=missing_link")
    if contract not in {
        "no-site-low-rank-v1", maps_first.CONTRACT, "google-places-relevance-v1",
    }:
        raise ValueError(f"unknown audit contract: {contract}")
    expected_authority = (
        EvidenceAuthority.PLACES_UI_RELEVANCE
        if contract == "google-places-relevance-v1"
        else EvidenceAuthority.CONSUMER_MAPS_RANK
    )
    if bundle.authority != expected_authority:
        raise ValueError("audit contract and evidence authority do not match")
    target = bundle.target
    competitor = bundle.competitor
    review_gap = max(0, (competitor.review_count or 0) - (target.review_count or 0))
    spoken_query = expand_spoken_locations(bundle.query)
    for state in set(re.findall(r"\b(?:" + "|".join(
            re.escape(value) for value in sorted(STATE_NAMES.values(), key=len, reverse=True)
        ) + r")\b", spoken_query)):
        spoken_query = re.sub(rf"(?<![,])\s+{re.escape(state)}\b", f", {state}", spoken_query)
    if contract == "google-places-relevance-v1":
        return [
            _beat("typed_search", (
                _sentence(
                    f"{target.name.rstrip('.')}, I ran {spoken_query} through a standardized Google Places search.",
                    "search.query", "target.name",
                ),
            ), f"Standardized Places search: {spoken_query}", "search.query"),
            _beat("local_results", (
                _sentence(
                    f"The official relevance list put {bundle.above_fold_count} businesses in the initial viewport before your listing appeared.",
                    "search.above_fold_count", "target.rank",
                ),
            ), "Below the initial result viewport", "search.above_fold_count"),
            _beat("rank_reveal", (
                _sentence(
                    f"You appeared at result position {bundle.target_rank} in this standardized Google Places search, with {target.review_count:,} reviews.",
                    "target.rank", "target.review_count",
                ),
                _sentence(
                    f"{competitor.name} appeared above you with {competitor.review_count:,}, so the visible review gap is {review_gap:,}.",
                    "target.rank", "target.review_count", "competitor.rank", "competitor.review_count",
                ),
            ), f"{competitor.review_count:,} reviews vs {target.review_count:,}", "target.review_count"),
            _beat("evidence_proof", (
                _sentence(
                    "The official place data had no website address, and the rendered details showed no Website control.",
                    "target.website_uri_present", "target.website_control_visible",
                ),
                _sentence(
                    "That left no website path to inspect from this result.",
                    "target.website_state",
                ),
            ), "No Website control in Place Details", "target.website_state"),
            _beat("first_test", (
                _sentence(
                    "The first test I'd run is one fast mobile page: a clear service and location promise, one tap-to-call or quote action, and review proof.",
                    "target.website_state", "target.review_count", "competitor.review_count",
                ),
            ), "First test: one useful mobile page", "target.website_state"),
            _beat("cta", (
                _sentence("Don't take my word for it.", "search.query", "target.rank"),
                _sentence("Run this exact search yourself.", "search.query", "target.rank"),
                _sentence("If it looks fine, leave it alone.", "target.rank", "competitor.rank"),
                _sentence(
                    "If not, reply \"show me\" and I'll send the first version I'd test.",
                    "target.rank", "competitor.rank",
                ),
            ), "Reply “show me” for the first fix", "target.rank"),
        ]

    if contract == maps_first.CONTRACT:
        return [
            _beat("typed_search", (
                _sentence(
                    f"{target.name.rstrip('.')}, I typed {spoken_query} into Google Maps in this fresh, signed-out Chrome session.",
                    "search.query", "target.name",
                ),
            ), f"Google Maps search: {spoken_query}", "search.query"),
            _beat("local_results", (
                _sentence(
                    f"The initial Maps results filled the first screen with {bundle.above_fold_count} businesses before your listing appeared, so I kept scrolling.",
                    "search.above_fold_count", "target.rank",
                ),
            ), "Your profile is below the first Maps screen", "search.above_fold_count"),
            _beat("rank_reveal", (
                _sentence(
                    f"I found you at position {bundle.target_rank}, with {target.review_count:,} reviews.",
                    "target.rank", "target.review_count",
                ),
                _sentence(
                    f"{competitor.name} was above you with {competitor.review_count:,}, so the visible review gap is {review_gap:,}.",
                    "target.rank", "target.review_count", "competitor.rank", "competitor.review_count",
                ),
            ), f"{competitor.review_count:,} reviews vs {target.review_count:,}", "target.review_count"),
            _beat("evidence_proof", (
                _sentence(
                    "On your live Maps profile, the action row showed no website button.",
                    "target.website_state",
                ),
                _sentence(
                    "That left no website path to inspect from Google Maps.",
                    "target.website_state",
                ),
            ), "No Website button on the live Maps profile", "target.website_state"),
            _beat("first_test", (
                _sentence(
                    "The first test I'd run is one fast mobile page: a clear service and location promise, one tap-to-call or quote action, and review proof.",
                    "target.website_state", "target.review_count", "competitor.review_count",
                ),
            ), "First test: one useful mobile page", "target.website_state"),
            _beat("cta", (
                _sentence("Don't take my word for it.", "search.query", "target.rank"),
                _sentence(
                    "Run this exact search in Google Maps yourself.",
                    "search.query", "target.rank",
                ),
                _sentence("If it looks fine, leave it alone.", "target.rank", "competitor.rank"),
                _sentence(
                    "If not, reply \"show me\" and I'll send the first version I'd test.",
                    "target.rank", "competitor.rank",
                ),
            ), "Reply “show me” for the first fix", "target.rank"),
        ]

    beats = [
        _beat("typed_search", (
            _sentence(
                f"{target.name.rstrip('.')}, I typed {spoken_query} into Google in this fresh, signed-out Chrome session.",
                "search.query", "target.name",
            ),
        ), f"Google search: {spoken_query}", "search.query"),
        _beat("local_results", (
            _sentence(
                f"Then I opened Maps and kept scrolling. {bundle.above_fold_count} businesses filled the first screen before your listing appeared.",
                "search.above_fold_count", "target.rank",
            ),
        ), "Your profile is below the first screen", "search.above_fold_count"),
        _beat("rank_reveal", (
            _sentence(
                f"I found you at position {bundle.target_rank}, with {target.review_count:,} reviews.",
                "target.rank", "target.review_count",
            ),
            _sentence(
                f"{competitor.name} was above you with {competitor.review_count:,}, so the visible review gap is {review_gap:,}.",
                "target.rank", "target.review_count", "competitor.rank", "competitor.review_count",
            ),
        ), f"{competitor.review_count:,} reviews vs {target.review_count:,}", "target.review_count"),
    ]

    beats.append(_beat("evidence_proof", (
        _sentence(
            "On your live profile, the action row showed no website button.",
            "target.website_state",
        ),
        _sentence(
            "That left no website path to inspect from Google.",
            "target.website_state",
        ),
    ), "No Website button on the live profile", "target.website_state"))

    beats.append(_beat("first_test", (
        _sentence(
            "The first test I'd run is one fast mobile page: a clear service and location promise, one tap-to-call or quote action, and review proof.",
            "target.website_state", "target.review_count", "competitor.review_count",
        ),
    ), "First test: one useful mobile page", "target.website_state"))
    beats.append(_beat("cta", (
        _sentence(
            "Don't take my word for it.",
            "search.query", "target.rank",
        ),
        _sentence(
            "Run this exact search yourself.",
            "search.query", "target.rank",
        ),
        _sentence(
            "If it looks fine, leave it alone.",
            "target.rank", "competitor.rank",
        ),
        _sentence(
            "If not, reply \"show me\" and I'll send the first version I'd test.",
            "target.rank", "competitor.rank",
        ),
    ), "Reply “show me” for the first fix", "target.rank"))
    return beats


def _competitor_proof_line(competitor) -> str:
    facts = []
    if competitor.rating is not None:
        facts.append(f"a {competitor.rating:.1f} rating")
    if competitor.review_count is not None:
        facts.append(f"{competitor.review_count:,} reviews")
    if competitor.website_state == "linked":
        facts.append("a website button")
    if not facts:
        return "Its first-place card is visible before yours in this search."
    if len(facts) == 1:
        description = facts[0]
    elif len(facts) == 2:
        description = " and ".join(facts)
    else:
        description = ", ".join(facts[:-1]) + ", and " + facts[-1]
    return "The card presents " + description + "."


def _rank_reveal_line(bundle: EvidenceBundle) -> str:
    sponsored = bundle.sponsored_before_target
    qualifier = (
        f", including {sponsored} sponsored placement{'s' if sponsored != 1 else ''},"
        if sponsored else ""
    )
    return (
        f"On the search I ran, I had to scroll past {bundle.results_before_target} "
        f"result cards{qualifier} before I found you at result position {bundle.target_rank}."
    )


def _rank_on_screen(bundle: EvidenceBundle) -> str:
    qualifier = " • sponsored included" if bundle.sponsored_before_target else ""
    return f"Found at result position #{bundle.target_rank}{qualifier}"


_BANNED_PATTERNS = (
    r"\bguarantee(?:d|s)?\b",
    r"\bprobably\b",
    r"\bterrible social",
    r"\$\s?\d[\d,]*",
    r"google (?:leans|prefers|rewards)",
    r"because you (?:do not|don't) have a website",
    r"costing you (?:jobs|money|revenue)",
    r"quiet money",
)


def validate_claims(beats: list[AuditBeat], bundle: EvidenceBundle) -> list[str]:
    errors = []
    for beat in beats:
        for sentence in beat.sentences:
            if not sentence.evidence_ids:
                errors.append(f"{beat.key}: sentence lacks evidence IDs")
            missing = [item for item in sentence.evidence_ids if item not in bundle.provenance]
            if missing:
                errors.append(f"{beat.key}: unknown evidence IDs {missing}")
            lowered = sentence.text.lower()
            for pattern in _BANNED_PATTERNS:
                if re.search(pattern, lowered):
                    errors.append(f"{beat.key}: banned claim pattern {pattern!r}")
            abbreviations = find_spoken_location_abbreviations(sentence.text)
            if abbreviations:
                errors.append(f"{beat.key}: spoken location abbreviations {abbreviations}")
    word_count = len(" ".join(beat.spoken_text for beat in beats).split())
    if not 125 <= word_count <= 145:
        errors.append(f"narration word count {word_count} is outside 125-145")
    return errors
