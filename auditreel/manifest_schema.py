# @status: green — canonical manifest validation, Python side
# @issues: none
# @todo: none
#
# The JSON Schema at schema/video-manifest.v5.json is the SINGLE source of truth.
# The TypeScript renderer validates against the very same file via Ajv
# (renderer/src/lib/validateManifest.ts). Do not restate schema rules here; a rule
# that lives in only one language is a rule that will drift.

"""Validate an AuditReel video manifest against the canonical v5 JSON Schema.

Beyond the schema, this module enforces the cross-field invariants that JSON Schema
cannot express, and which the plan treats as release blockers:

* order-sensitive claims may bind only to a ``signed_out_us`` capture on US egress
* every narration evidence id must exist in the evidence register
* the cue attention devices must never overlap in time (SOP Step 32)
* every cue must sit inside the beat that owns its sentence
* the raw recording is authoritative: no cut may fall inside a protected range
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

SCHEMA_ID = "auditreel.video-manifest/v5"
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "video-manifest.v5.json"


class ManifestError(Exception):
    """Raised when a manifest violates the schema or a cross-field invariant."""


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)

    def raise_for_status(self) -> None:
        if not self.ok:
            raise ManifestError(
                f"{len(self.errors)} manifest violation(s):\n  - "
                + "\n  - ".join(self.errors)
            )


def load_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text())


def _schema_errors(manifest: dict[str, Any]) -> list[str]:
    validator = Draft202012Validator(load_schema())
    out = []
    for err in sorted(validator.iter_errors(manifest), key=lambda e: list(e.path)):
        where = "/".join(str(p) for p in err.path) or "<root>"
        out.append(f"schema: {where}: {err.message}")
    return out


# --------------------------------------------------------------- invariants


def _check_evidence_ids_resolve(m: dict) -> list[str]:
    known = {e["id"] for e in m.get("evidence_register", [])}
    errs = []
    for s in m.get("narration", {}).get("sentences", []):
        for eid in s.get("evidence_ids", []):
            if eid not in known:
                errs.append(
                    f"provenance: sentence {s['id']} cites unknown evidence id {eid!r}"
                )
    for c in m.get("cues", []):
        if c.get("evidence_id") and c["evidence_id"] not in known:
            errs.append(
                f"provenance: cue on {c['sentence_id']} cites unknown evidence id "
                f"{c['evidence_id']!r}"
            )
    for issue in m.get("issues", []):
        for eid in issue.get("evidence_ids", []):
            if eid not in known:
                errs.append(
                    f"provenance: issue {issue['type']} cites unknown evidence id {eid!r}"
                )
    for row in m.get("comparison", {}).get("rows", []):
        for eid in row.get("evidence_ids", []):
            if eid not in known:
                errs.append(
                    f"provenance: comparison row {row['field']} cites unknown evidence id {eid!r}"
                )
    return errs


def _check_comparison_rows_are_like_for_like(m: dict) -> list[str]:
    """SOP Step 40. One field per row, and a field may not be compared twice — two rows
    on the same field is how a deck ends up showing whichever framing looks worst."""
    seen: set[str] = set()
    errs = []
    for row in m.get("comparison", {}).get("rows", []):
        field = row["field"]
        if field in seen:
            errs.append(f"comparison: field {field!r} appears in more than one row")
        seen.add(field)
        if isinstance(row["left"], (int, float)) != isinstance(row["right"], (int, float)):
            errs.append(
                f"comparison: row {field!r} compares {type(row['left']).__name__} against "
                f"{type(row['right']).__name__}; both sides must be the same kind of value"
            )
    return errs


def _check_session_class(m: dict) -> list[str]:
    """Plan section 2. A signed-in fallback can never carry an order-sensitive claim."""
    errs = []
    capture = m.get("capture", {})
    session = capture.get("session_class")
    egress = capture.get("egress", {})
    register = {e["id"]: e for e in m.get("evidence_register", [])}

    order_sensitive = [
        s for s in m.get("narration", {}).get("sentences", []) if s.get("order_sensitive")
    ]

    if order_sensitive:
        if session != "signed_out_us":
            errs.append(
                f"session: {len(order_sensitive)} order-sensitive sentence(s) present but "
                f"capture.session_class is {session!r}; a manifest caveat does not rescue "
                "personalised result ordering"
            )
        if egress.get("ip_country") != "US":
            errs.append(
                f"session: order-sensitive claims require US egress, got "
                f"{egress.get('ip_country')!r} ({egress.get('region')!r})"
            )

    for s in order_sensitive:
        for eid in s.get("evidence_ids", []):
            ev = register.get(eid)
            if ev and ev.get("session_class") != "signed_out_us":
                errs.append(
                    f"session: order-sensitive sentence {s['id']} binds to evidence {eid!r} "
                    f"captured as {ev.get('session_class')!r}"
                )
    return errs


def _check_one_attention_device(m: dict) -> list[str]:
    """SOP Step 32. Two attention devices may never be live at the same instant."""
    cues = sorted(m.get("cues", []), key=lambda c: c["cue_start"])
    errs = []
    for a, b in zip(cues, cues[1:]):
        if b["cue_start"] < a["cue_end"]:
            errs.append(
                f"attention: {a['attention_device']} ({a['cue_start']:.2f}-{a['cue_end']:.2f}s) "
                f"overlaps {b['attention_device']} ({b['cue_start']:.2f}-{b['cue_end']:.2f}s)"
            )
    return errs


def _check_cue_within_beat(m: dict) -> list[str]:
    beat_of: dict[str, tuple[float, float, str]] = {}
    for beat in m.get("beats", []):
        for sid in beat.get("sentence_ids", []):
            beat_of[sid] = (beat["start"], beat["end"], beat["beat"])
    errs = []
    for c in m.get("cues", []):
        span = beat_of.get(c["sentence_id"])
        if span is None:
            errs.append(f"timeline: cue on {c['sentence_id']} belongs to no beat")
            continue
        start, end, name = span
        # A cue may trail its beat slightly where a highlight holds across a cut,
        # but it must never start before the beat that motivates it.
        if c["cue_start"] < start - 0.001:
            errs.append(
                f"timeline: cue on {c['sentence_id']} starts {start - c['cue_start']:.2f}s "
                f"before its beat {name!r}"
            )
        if c["cue_end"] > end + 0.5:
            errs.append(
                f"timeline: cue on {c['sentence_id']} outlives beat {name!r} by "
                f"{c['cue_end'] - end:.2f}s"
            )
    return errs


def _check_cuts_respect_protected_ranges(m: dict) -> list[str]:
    """Plan section 3. Temporal and scroll-depth claims bind to the unedited timeline."""
    media = m.get("media", {})
    errs = []
    for cut in media.get("cut_map", []):
        for prot in media.get("protected_ranges", []):
            overlaps = (
                cut["raw_start"] < prot["raw_end"] and prot["raw_start"] < cut["raw_end"]
            )
            if overlaps:
                errs.append(
                    f"timeline: cut {cut['raw_start']:.2f}-{cut['raw_end']:.2f}s "
                    f"({cut['reason']}) falls inside protected range {prot['label']!r}"
                )
    return errs


def _check_timebase(m: dict) -> list[str]:
    tb = m.get("capture", {}).get("timebase", {})
    errs = []
    if abs(tb.get("drift_frames", 99)) > 1:
        errs.append(
            f"timebase: head and tail sync flashes disagree by "
            f"{tb.get('drift_frames')} frames (limit 1)"
        )
    if tb.get("confidence", 0) < 0.9:
        errs.append(f"timebase: marker detection confidence {tb.get('confidence')} below 0.9")
    return errs


def _check_display_labels(m: dict) -> list[str]:
    """v4 rule, retained: a badge must never leak a raw provenance id to the prospect."""
    errs = []
    for c in m.get("cues", []):
        label = c.get("display_label", "")
        if label == c.get("evidence_id") or label.startswith("ev-"):
            errs.append(
                f"badge: cue on {c['sentence_id']} display_label {label!r} echoes a raw evidence id"
            )
    return errs


INVARIANTS = (
    _check_evidence_ids_resolve,
    _check_comparison_rows_are_like_for_like,
    _check_session_class,
    _check_one_attention_device,
    _check_cue_within_beat,
    _check_cuts_respect_protected_ranges,
    _check_timebase,
    _check_display_labels,
)


def validate(manifest: dict[str, Any], *, invariants: bool = True) -> ValidationResult:
    """Validate against the canonical schema, then the cross-field invariants.

    ``invariants=False`` runs schema-only, which is the mode the cross-language
    contract test compares against Ajv (Ajv checks the schema, not our invariants).
    """
    errors = _schema_errors(manifest)
    if errors:
        # Invariant checks assume a structurally valid manifest; running them on a
        # malformed one produces noise, not signal.
        return ValidationResult(ok=False, errors=errors)
    if invariants:
        for check in INVARIANTS:
            errors.extend(check(manifest))
    return ValidationResult(ok=not errors, errors=errors)


def validate_file(path: str | Path, **kw) -> ValidationResult:
    return validate(json.loads(Path(path).read_text()), **kw)
