# @status: green — capture.json to video-manifest.json
# @issues: none
# @todo: none
#
# The seam between the interactive capture and the deterministic pipeline. The browser
# work cannot be a subprocess (Claude drives it), so the session records what it saw
# into ONE documented file, `capture.json`, and everything downstream is code.
#
# That boundary is deliberate. It means the half of the process that involves judgement
# produces a reviewable artifact, and the half that must be exact is never improvised.

"""Turn a completed capture into a validated manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from auditreel.capture import timebase as tb_mod
from auditreel.finish import audio_bed, cutlist
from auditreel.manifest_schema import validate
from auditreel.manifest_v5 import (
    ManifestBuildError,
    assemble,
    build_beats,
    build_captions,
    build_cues,
    load_words,
    sentence_spans,
)
from auditreel.narration.compose import (
    load_templates,
    recency_sentence,
    render_and_gate,
    website_state_sentence,
)


class RunBuildError(Exception):
    pass


def _require(data: dict, key: str, where: str) -> Any:
    if key not in data:
        raise RunBuildError(f"capture.json is missing {where}.{key}")
    return data[key]


def build_narration(capture: dict) -> tuple[list, dict]:
    """Fill the locked templates from captured slots, then gate the language."""
    tpl = load_templates()
    slots = dict(_require(capture, "slots", "<root>"))

    # These two arrive as enum names and become fixed, approved phrasings. The capture
    # never supplies free text for them, so no unapproved wording can enter the reel.
    slots["website_state"] = website_state_sentence(tpl, slots.pop("website_state_enum"))
    slots["recency_note"] = recency_sentence(tpl, slots.pop("recency_verdict", "inconclusive"))

    beats = render_and_gate(tpl, slots, capture["evidence_for_slot"])
    return beats, tpl


def resolve_timebase(capture: dict, run_dir: Path) -> dict:
    """Reconcile the recorder and event-log clocks, or stop."""
    rec = capture.get("recording") or {}
    if not rec.get("path"):
        raise RunBuildError("capture.json declares no recording; v5 requires real footage")

    video = run_dir / rec["path"]
    if not video.exists():
        raise RunBuildError(f"recording not found at {video}")

    from auditreel.capture import recorder

    info = recorder.probe(video)
    tb = tb_mod.resolve(
        video,
        head_event_ms=_require(rec, "head_flash_event_ms", "recording"),
        tail_event_ms=_require(rec, "tail_flash_event_ms", "recording"),
        fps=info["fps"],
    )
    return {"timebase": tb.to_manifest(), "recording_info": info}


def build_media(capture: dict, run_dir: Path, recording_info: dict, cuts) -> dict:
    from auditreel.finish.mix import sha256

    rec = capture["recording"]
    video = run_dir / rec["path"]

    shots = []
    for shot in capture.get("screenshots", []):
        path = run_dir / shot["path"]
        if not path.exists():
            raise RunBuildError(f"screenshot {shot['id']} not found at {path}")
        entry = {
            "id": shot["id"],
            "path": shot["path"],
            "kind": shot["kind"],
            "sha256": sha256(path),
            "captured_at": shot["captured_at"],
            "source_url": shot["source_url"],
        }
        # Defaulting an unrecorded scroll offset to 0 states that the page was at the
        # top, which for a shot taken after a scroll gesture is the one thing it was
        # not. Unknown stays unknown.
        if shot.get("scroll_offset_css_px") is not None:
            entry["scroll_offset_css_px"] = shot["scroll_offset_css_px"]
        shots.append(entry)

    return {
        "raw_recording": {
            "path": rec["path"],
            "sha256": sha256(video),
            "duration_s": recording_info["duration_s"],
            "fps": recording_info["fps"],
        },
        "cut_map": cuts.to_manifest() if cuts else [],
        "protected_ranges": [
            {"raw_start": r["raw_start"], "raw_end": r["raw_end"], "label": r["label"]}
            for r in capture.get("protected_ranges", [])
        ],
        "screenshots": shots,
    }


def _cue_specs(capture: dict, beats) -> list[dict]:
    """Cues are declared against beat names; bind them to the sentence ids that the
    narration render actually produced, since a dropped beat renumbers everything."""
    by_beat = {b.beat: b.sentence_id for b in beats}
    specs = []
    for cue in capture.get("cues", []):
        sid = by_beat.get(cue["beat"])
        if sid is None:
            # The beat this cue decorates was dropped for want of evidence. Dropping
            # the cue with it is correct: there is nothing left for it to point at.
            continue
        specs.append({**{k: v for k, v in cue.items() if k != "beat"}, "sentence_id": sid})
    return specs


def build(run_dir: Path, capture_path: Path | None = None) -> dict:
    """capture.json + voice artifacts -> a validated v5 manifest."""
    run_dir = Path(run_dir)
    capture = json.loads((capture_path or run_dir / "capture.json").read_text())

    beats, tpl = build_narration(capture)

    alignment = json.loads((run_dir / "word-timestamps.json").read_text())
    words = load_words(alignment)
    spans = sentence_spans(words, [b.text for b in beats])

    resolved = resolve_timebase(capture, run_dir)

    protected = [
        cutlist.Range(r["raw_start"], r["raw_end"], r["label"])
        for r in capture.get("protected_ranges", [])
    ]
    cuts = cutlist.build(
        run_dir / capture["recording"]["path"],
        duration_s=resolved["recording_info"]["duration_s"],
        protected=protected,
    )

    duration_s = max(s.end for s in spans) + capture.get("tail_padding_s", 1.0)
    audio = audio_bed.build_all(run_dir, duration_s)

    manifest_beats = build_beats(
        beats, spans,
        sources=capture["beat_sources"],
        cameras=capture.get("beat_cameras"),
        total_duration_s=duration_s,
    )
    cues = build_cues(words, beats, spans, _cue_specs(capture, beats))
    captions = build_captions(words, beats, spans, capture.get("caption_positions"))

    capture_block = dict(capture["capture"])
    capture_block["timebase"] = resolved["timebase"]

    manifest = assemble(
        run=capture.get("run", run_dir.name),
        entity_id=capture["entity_id"],
        business=capture["business"],
        capture=capture_block,
        media=build_media(capture, run_dir, resolved["recording_info"], cuts),
        beats=manifest_beats,
        cues=cues,
        captions=captions,
        narration_sentences=[
            {
                "id": b.sentence_id,
                "text": b.text,
                "evidence_ids": b.evidence_ids,
                "claim_type": b.claim_type,
                "order_sensitive": b.order_sensitive,
            }
            for b in beats
        ],
        evidence_register=capture["evidence"],
        issues=capture["issues"],
        competitor=capture["competitor"],
        comparison=capture["comparison"],
        cta={
            "url": tpl["cta_url"],
            "visible_from": manifest_beats[-1]["start"],
            "visible_to": manifest_beats[-1]["end"],
            "lines": capture.get("cta_lines", [
                "Run the search yourself.",
                "Comfortable with what you see? Ignore this.",
                "Not comfortable? Book 10 minutes.",
            ]),
        },
        audio={
            "voice_master": "voice-master.wav",
            "narration_stem": "narration-stem.wav",
            "word_timestamps": "word-timestamps.json",
            "section_alignments": None,
            "bed": audio["bed"],
            "sfx": capture.get("sfx", []),
        },
        voice=capture["voice"],
        duration_s=duration_s,
        template_version=tpl["version"],
    )

    result = validate(manifest)
    if not result.ok:
        raise RunBuildError(
            f"assembled manifest is invalid ({len(result.errors)}):\n  - "
            + "\n  - ".join(result.errors[:10])
        )

    cutlist.write_report(cuts, run_dir / "cutlist.json")
    out = run_dir / "video-manifest.json"
    out.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest
