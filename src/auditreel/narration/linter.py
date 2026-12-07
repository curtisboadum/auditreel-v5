# @status: green — narration language gate (SOP Steps 18, 23, 24, 45)
# @issues: none
# @todo: none
#
# This is the gate that lets the reel be blunt without being wrong. The brief asks for
# pressure; the SOP forbids inventing causation, financial loss, guarantees, or claims
# about things nobody looked at. Both are satisfiable, but only if the forbidden shapes
# are checked mechanically rather than remembered.
#
# Run over the TEMPLATES before capture (so hype cannot be retrofitted once the evidence
# is known) and over the FINAL narration before render.

"""Reject narration that claims more than the evidence can support."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

Severity = str  # "blocker" | "warning"


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: Severity
    sentence_id: str
    matched: str
    message: str


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern[str]
    message: str
    severity: Severity = "blocker"


def _p(expr: str) -> re.Pattern[str]:
    return re.compile(expr, re.IGNORECASE)


# SOP Step 24, plus the specific phrasings banned in Steps 5, 7, 11, 16, 17 and 18.
# Written as shapes rather than literals: an owner cannot tell the difference between
# "this is why you rank lower" and "that's why you're ranking lower", and neither can
# the SOP's intent.
RULES: tuple[Rule, ...] = (
    Rule(
        "causation/ranking",
        _p(r"\b(that'?s|this is|here'?s)\s+why\b.{0,40}\b(rank|position|outrank|show(s|ing)?\s+up)"),
        "states a cause for the ranking. The capture proves display order, not why.",
    ),
    Rule(
        "causation/because",
        _p(r"\brank(s|ing|ed)?\b.{0,30}\bbecause\b|\bbecause\b.{0,30}\b(you|they)\s+(have|don'?t have|lack)\b.{0,30}\b(review|website|photo)"),
        "attributes ranking to a named factor. Not provable from a search capture.",
    ),
    Rule(
        "causation/google-intent",
        _p(
            r"\bgoogle\s+(penali[sz]ed|punish(es|ed)?|is\s+hiding|rewards?"
            r"|(does\s+not|does\s?n'?t)\s+(trust|like))\b"
        ),
        "asserts intent or action by Google that was not observed.",
    ),
    Rule(
        "guarantee",
        _p(r"\bguarantee(d|s)?\b|\bwe(\s+will|'ll)\s+get\s+you\b|\bwill\s+(move|put|get)\s+you\s+to\s+(number\s*one|the\s+top|#1)\b"),
        "promises an outcome. SOP Step 24 bans ranking, lead and revenue guarantees.",
    ),
    Rule(
        "financial-loss",
        _p(r"\b(losing|lost|costing|cost)\s+you\b.{0,25}\b(thousand|million|\$|\d{3,})|\b(losing|costing)\s+(thousands|millions)\b"),
        "invents a financial loss. No revenue figure was measured.",
    ),
    Rule(
        "stolen-customers",
        _p(r"\b(stealing|steal|taking|took)\b.{0,20}\byour\s+(customer|client|job|lead)s?\b"),
        "claims customers were diverted. Not observable from a search page.",
    ),
    Rule(
        "absolute/nobody-finds-you",
        _p(r"\bnobody\s+(can\s+)?(find|sees?)\s+you\b|\bno\s+one\s+(can\s+)?(find|sees?)\s+you\b"),
        "absolute claim about all customers from a single captured search.",
    ),
    Rule(
        "absolute/never-always",
        _p(r"\byou\s+never\b|\byou\s+always\b|\bcustomers\s+(don'?t|do\s+not)\s+trust\s+you\b"),
        "absolute claim about behaviour. State the sampled observation instead.",
    ),
    Rule(
        "social/unverified",
        _p(r"\b(your\s+)?social\s+(media|profile)s?\b.{0,30}\b(terrible|bad|awful|nonexistent|non-existent|probably)\b"
           r"|\bprobably\b.{0,25}\bsocial\b"),
        "criticises social presence without a verified state (SOP Step 18).",
    ),
    Rule(
        "website/absolute-absence",
        _p(r"\byou\s+(do\s?n'?t|do\s+not)\s+have\s+a\s+website\b|\bthey\s+have\s+no\s+website\b"),
        "claims no website exists anywhere. Only 'not linked on the profile' is provable "
        "without an independent search (SOP Steps 14, 15, 55).",
    ),
    Rule(
        "reviews-cause-rank",
        _p(r"\breviews?\b.{0,30}\b(guarantee|cause[sd]?|drive[sn]?|determine[sd]?)\b.{0,20}\brank"),
        "asserts reviews cause ranking.",
    ),
    Rule(
        "buried",
        _p(r"\bburied\b.{0,20}\b(on|in)\s+google\b|\bbottom\s+of\s+google\b"),
        "loaded framing banned by SOP Step 7.",
    ),
    Rule(
        "unoptimised",
        _p(r"\b(un|non-)optimi[sz]ed\b"),
        "vague. SOP Step 17 requires naming the exact missing element.",
        severity="warning",
    ),
    Rule(
        "vendor-promise",
        _p(r"\bflowaudit\s+will\b|\bwe\s+will\s+fix\b.{0,20}\brank"),
        "promises a vendor outcome on ranking.",
    ),
)


def lint_text(text: str, sentence_id: str = "-") -> list[Finding]:
    findings = []
    for rule in RULES:
        match = rule.pattern.search(text)
        if match:
            findings.append(
                Finding(
                    rule=rule.name,
                    severity=rule.severity,
                    sentence_id=sentence_id,
                    matched=match.group(0).strip(),
                    message=rule.message,
                )
            )
    return findings


def lint_sentences(sentences: Iterable[dict]) -> list[Finding]:
    """Lint manifest narration sentences, including the structural rules."""
    findings: list[Finding] = []
    for s in sentences:
        sid = s.get("id", "-")
        findings.extend(lint_text(s.get("text", ""), sid))

        if not s.get("evidence_ids"):
            findings.append(
                Finding(
                    "provenance/no-evidence",
                    "blocker",
                    sid,
                    "",
                    "sentence carries no evidence ids; SOP Step 25 forbids rendering it.",
                )
            )

        # An interpretation dressed as an observation is the subtle version of the
        # causation problem, so the claim type has to match the language used.
        text = s.get("text", "")
        if s.get("claim_type") == "direct_observation" and re.search(
            r"\bmeans\b|\bso\s+(they|customers)\b|\bwhich\s+is\s+why\b", text, re.IGNORECASE
        ):
            findings.append(
                Finding(
                    "claim-type/mislabelled",
                    "blocker",
                    sid,
                    text[:60],
                    "reads as interpretation but is labelled a direct observation "
                    "(SOP Step 23).",
                )
            )
    return findings


def blockers(findings: Iterable[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity == "blocker"]


class NarrationRejected(Exception):
    pass


def assert_clean(sentences: Iterable[dict]) -> None:
    found = blockers(lint_sentences(sentences))
    if found:
        raise NarrationRejected(
            f"{len(found)} narration blocker(s):\n  - "
            + "\n  - ".join(f"[{f.rule}] {f.sentence_id}: {f.matched!r} — {f.message}" for f in found)
        )
