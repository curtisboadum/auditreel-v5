# @status: green — fill narration templates from captured evidence
# @issues: none
# @todo: none
#
# The one place narration text is produced. A beat renders only when every slot it
# `requires` has been filled from real evidence; otherwise the beat is dropped whole.
# Dropping is deliberate — softening a sentence to survive missing evidence is how a
# reel ends up saying something nobody checked.

"""Render the locked templates against a capture's evidence."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from auditreel.narration.linter import assert_clean

TEMPLATES = Path(__file__).resolve().parent / "templates" / "v5.yaml"


class MissingEvidence(Exception):
    pass


@dataclass
class RenderedBeat:
    beat: str
    sentence_id: str
    text: str
    claim_type: str
    order_sensitive: bool
    evidence_ids: list[str]


def load_templates(path: Path = TEMPLATES) -> dict[str, Any]:
    return yaml.safe_load(path.read_text())


def _tidy(text: str) -> str:
    """Collapse the whitespace YAML folding leaves behind, and the gaps left by an
    intentionally empty slot such as a suppressed recency note."""
    return re.sub(r"\s+", " ", text).replace(" .", ".").replace(" ,", ",").strip()


def website_state_sentence(tpl: dict, state: str) -> str:
    text = tpl["website_state_text"].get(state)
    if text is None:
        raise MissingEvidence(f"unknown website state {state!r}")
    return _tidy(text)


def recency_sentence(tpl: dict, verdict: str) -> str:
    return _tidy(tpl["recency_note_text"].get(verdict, ""))


def render(
    tpl: dict,
    slots: dict[str, Any],
    evidence_for_slot: dict[str, list[str]],
) -> list[RenderedBeat]:
    """Fill each beat, skipping any whose required slots were not captured."""
    out: list[RenderedBeat] = []
    index = 1

    for beat in tpl["beats"]:
        required = beat.get("requires", [])
        missing = [s for s in required if slots.get(s) in (None, "")]
        if missing:
            continue

        text = beat["text"]
        used: set[str] = set()

        # A beat can assert something without interpolating a slot — the cold open
        # claims "I ran this search". `binds` attaches that evidence explicitly so no
        # sentence reaches the render unsourced.
        for name in beat.get("binds", []):
            used.update(evidence_for_slot.get(name, []))

        for name, value in slots.items():
            token = "{" + name + "}"
            if token in text:
                text = text.replace(token, str(value))
                used.update(evidence_for_slot.get(name, []))

        text = _tidy(text)
        if not text:
            continue

        out.append(
            RenderedBeat(
                beat=beat["beat"],
                sentence_id=f"b{index:02d}",
                text=text,
                claim_type=beat["claim_type"],
                order_sensitive=bool(beat.get("order_sensitive")),
                evidence_ids=sorted(used),
            )
        )
        index += 1

    return out


def render_and_gate(
    tpl: dict,
    slots: dict[str, Any],
    evidence_for_slot: dict[str, list[str]],
) -> list[RenderedBeat]:
    """Render, then refuse to return anything the language gate rejects."""
    beats = render(tpl, slots, evidence_for_slot)

    unsourced = [b.beat for b in beats if not b.evidence_ids]
    if unsourced:
        raise MissingEvidence(
            "beats rendered with no evidence ids: " + ", ".join(unsourced)
        )

    assert_clean(
        [
            {
                "id": b.sentence_id,
                "text": b.text,
                "evidence_ids": b.evidence_ids,
                "claim_type": b.claim_type,
            }
            for b in beats
        ]
    )
    return beats


def word_count(beats: list[RenderedBeat]) -> int:
    return sum(len(b.text.split()) for b in beats)
