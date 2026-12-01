# @status: green, exercises tests/test_manifest.py
# @issues: none
# @todo: none

"""Deterministic HyperFrames production contract derived from evidence and VO."""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass

from auditreel import captions as captioning
from auditreel import maps_first
from auditreel.evidence import BoundingBox, EvidenceBundle
from auditreel.issues import AuditBeat
from auditreel.performance_trace import PerformanceTrace

CONTRARIAN_CTA = (
    "Don't take my word for it. Run this exact search yourself. "
    "If it looks fine, leave it alone. "
    "If not, reply \"show me\" and I'll send the first version I'd test."
)
MAPS_FIRST_CTA = (
    "Don't take my word for it. Run this exact search in Google Maps yourself. "
    "If it looks fine, leave it alone. "
    "If not, reply \"show me\" and I'll send the first version I'd test."
)

MANIFEST_SCHEMA = "auditreel.video-manifest/v4"

# Human wording for the on-screen evidence badge. Internal provenance IDs must
# never reach rendered pixels; every badge string routes through this map.
DISPLAY_LABELS = {
    "competitor.rank": "competitor position",
    "competitor.review_count": "competitor reviews",
    "search.above_fold_count": "first-screen results",
    "search.query": "the exact search",
    "search.screenshot": "the search results",
    "search.signed_out": "signed-out search",
    "search.sponsored_before_target": "sponsored results above",
    "target.name": "your listing",
    "target.rank": "your position",
    "target.review_count": "your reviews",
    "target.website_control_visible": "your profile buttons",
    "target.website_screenshot": "your website",
    "target.website_state": "your website link",
    "target.website_uri_present": "your website address",
}

_RAW_EVIDENCE_ID = re.compile(r"[a-z_]+\.[a-z_.]+")


def display_label(evidence_id: str | None) -> str:
    """Badge wording for an evidence ID; never echoes the raw dotted ID."""
    if not evidence_id:
        return "on-screen evidence"
    label = DISPLAY_LABELS.get(evidence_id)
    if label:
        return label
    tail = evidence_id.rsplit(".", 1)[-1].replace("_", " ").strip()
    return tail if tail and not _RAW_EVIDENCE_ID.fullmatch(tail) else "on-screen evidence"


def enforce_caption_sentence_gaps(events: list[dict], *, fps: int = 30,
                                  gap_frames: int = 3) -> list[dict]:
    """Guarantee a rendered clear gap at every terminal caption boundary."""
    result = [dict(event, words=[dict(word) for word in event.get("words", ())])
              for event in events]
    result.sort(key=lambda event: float(event["start_seconds"]))
    required = gap_frames / fps
    for previous, following in zip(result, result[1:]):
        if not re.search(r"[.!?][\"'’]?\s*$", str(previous.get("text") or "")):
            continue
        following_start = float(following["start_seconds"])
        previous_end = float(previous["end_seconds"])
        if following_start - previous_end >= required - 1e-6:
            continue
        new_end = max(float(previous["start_seconds"]), following_start - required)
        previous["end_seconds"] = new_end
        for word in previous.get("words") or ():
            if float(word.get("end", new_end)) > new_end:
                word["end"] = new_end
                word["start"] = min(float(word.get("start", new_end)), new_end)
    return result


@dataclass(frozen=True)
class AttentionCue:
    beat_key: str
    kind: str
    start_seconds: float
    end_seconds: float
    evidence_id: str
    focus_box: BoundingBox | None
    phrase: str
    display_label: str = ""

    def __post_init__(self):
        if isinstance(self.focus_box, dict):
            object.__setattr__(self, "focus_box", BoundingBox.from_value(self.focus_box))

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class ManifestBeat:
    key: str
    start_seconds: float
    end_seconds: float
    narration: str
    evidence_ids: tuple[str, ...]
    on_screen_text: str
    transition: str = "cut"

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class ManifestSentence:
    beat_key: str
    text: str
    evidence_ids: tuple[str, ...]
    character_start: int
    character_end: int
    start_seconds: float
    end_seconds: float
    anchor_phrases: tuple[str, ...]

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class ManifestAction:
    action_type: str
    start_seconds: float
    end_seconds: float
    target_evidence_id: str | None
    anchor_phrase: str
    anchor_seconds: float
    beat_key: str
    value: dict
    action_id: str = ""
    target_box: BoundingBox | None = None
    lead_ms: int = 120
    settle_ms: int = 320
    easing: str = "cubic-bezier(.22,.78,.2,1)"
    cursor_path: tuple[tuple[float, float], ...] = ((0.12, 0.16), (0.5, 0.44))
    camera_scale: float = 1.0
    expected_text: str = ""
    target_role: str = ""
    runtime_trace_bound: bool = False
    display_label: str = ""

    def __post_init__(self):
        if isinstance(self.target_box, dict):
            object.__setattr__(self, "target_box", BoundingBox.from_value(self.target_box))
        object.__setattr__(self, "cursor_path", tuple(tuple(point) for point in self.cursor_path))

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class VideoManifest:
    width: int
    height: int
    fps: int
    duration_seconds: float
    beats: tuple[ManifestBeat, ...]
    cues: tuple[AttentionCue, ...]
    captions: dict
    voice: dict
    cta: str
    sentences: tuple[ManifestSentence, ...] = ()
    actions: tuple[ManifestAction, ...] = ()
    renderer: str = "hyperframes"
    template_version: str = "no-site-low-rank-v1"
    creative_variant: str = "baseline"
    capture_entrypoint: str = maps_first.LEGACY_CAPTURE_ENTRYPOINT
    schema: str = MANIFEST_SCHEMA

    def __post_init__(self):
        object.__setattr__(self, "beats", tuple(
            beat if isinstance(beat, ManifestBeat) else ManifestBeat(**beat)
            for beat in self.beats
        ))
        object.__setattr__(self, "cues", tuple(
            cue if isinstance(cue, AttentionCue) else AttentionCue(**cue)
            for cue in self.cues
        ))
        object.__setattr__(self, "sentences", tuple(
            item if isinstance(item, ManifestSentence) else ManifestSentence(**item)
            for item in self.sentences
        ))
        object.__setattr__(self, "actions", tuple(
            item if isinstance(item, ManifestAction) else ManifestAction(**item)
            for item in self.actions
        ))

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


def _duration(alignment: dict) -> float:
    ends = alignment.get("character_end_times_seconds") or []
    return float(ends[-1]) if ends else 0.0


def _box_for(bundle: EvidenceBundle, evidence_id: str | None) -> BoundingBox | None:
    if not evidence_id:
        return None
    provenance = bundle.provenance.get(evidence_id)
    return provenance.bbox if provenance else None


def _phrase_time(text: str, alignment: dict, phrase: str) -> float:
    index = text.lower().find(phrase.lower())
    starts = alignment.get("character_start_times_seconds") or []
    if index < 0 or index >= len(starts):
        return 0.45
    return float(starts[index])


def _sentence_ranges(beat: AuditBeat, alignment: dict, global_character_offset: int,
                     time_offset: float) -> tuple[list[ManifestSentence], list[dict]]:
    starts = list(alignment.get("character_start_times_seconds") or ())
    ends = list(alignment.get("character_end_times_seconds") or ())
    cursor = 0
    manifest_sentences: list[ManifestSentence] = []
    local_ranges: list[dict] = []
    for sentence in beat.sentences:
        start = beat.spoken_text.find(sentence.text, cursor)
        if start < 0:
            raise ValueError(f"{beat.key}: sentence text does not match narration")
        end = start + len(sentence.text)
        anchor = " ".join(sentence.text.split()[:5]).rstrip(".,!?")
        manifest_sentences.append(ManifestSentence(
            beat_key=beat.key,
            text=sentence.text,
            evidence_ids=sentence.evidence_ids,
            character_start=global_character_offset + start,
            character_end=global_character_offset + end,
            start_seconds=time_offset + float(starts[start]),
            end_seconds=time_offset + float(ends[end - 1]),
            anchor_phrases=(anchor,),
        ))
        local_ranges.append({"start": start, "end": end, "text": sentence.text})
        cursor = end + 1
    return manifest_sentences, local_ranges


def _action(action_type: str, beat: ManifestBeat, phrase: str,
            evidence_id: str | None, alignment: dict, *,
            action_id: str, expected_text: str = "", target_role: str = "",
            target_box: BoundingBox | None = None, **value) -> ManifestAction:
    anchor = beat.start_seconds + _phrase_time(beat.narration, alignment, phrase)
    lead_ms = int(value.pop("lead_ms", 120))
    start = max(beat.start_seconds, anchor - lead_ms / 1000)
    scale = float(value.get("scale", 1.0))
    if target_box:
        center = (target_box.x + target_box.width / 2, target_box.y + target_box.height / 2)
        cursor_path = ((0.14, 0.18), (center[0] / 1920, center[1] / 1080))
    else:
        cursor_path = ((0.14, 0.18), (0.50, 0.44))
    return ManifestAction(
        action_id=action_id,
        action_type=action_type,
        start_seconds=start,
        end_seconds=min(beat.end_seconds, start + float(value.pop("duration", 1.2))),
        target_evidence_id=evidence_id,
        anchor_phrase=phrase,
        anchor_seconds=anchor,
        beat_key=beat.key,
        value=value,
        target_box=target_box,
        lead_ms=lead_ms,
        settle_ms=int(value.pop("settle_ms", 320)),
        easing=str(value.pop("easing", "cubic-bezier(.22,.78,.2,1)")),
        cursor_path=cursor_path,
        camera_scale=scale,
        expected_text=expected_text,
        target_role=target_role,
        runtime_trace_bound=False,
        display_label=display_label(evidence_id),
    )


def bind_performance_trace(actions: tuple[ManifestAction, ...],
                           trace: PerformanceTrace) -> tuple[ManifestAction, ...]:
    """Bind attention geometry exclusively from the live browser performance."""
    events = {event.action_id: event for event in trace.events}
    bound = []
    for action in actions:
        event = events.get(action.action_id)
        if event is None:
            bound.append(action)
            continue
        center = (event.bbox.x + event.bbox.width / 2,
                  event.bbox.y + event.bbox.height / 2)
        bound.append(dataclasses.replace(
            action,
            target_box=event.bbox,
            cursor_path=(action.cursor_path[0], (center[0] / 1920, center[1] / 1080)),
            runtime_trace_bound=True,
        ))
    return tuple(bound)


def _narrative_timeline(narrative: list[AuditBeat], alignments: dict[str, dict], *,
                        maps_direct: bool) -> tuple[
                            list[ManifestBeat], list[AttentionCue],
                            list[dict], list[ManifestSentence], float]:
    beats: list[ManifestBeat] = []
    cues: list[AttentionCue] = []
    caption_events: list[dict] = []
    sentences: list[ManifestSentence] = []
    offset = 0.0
    character_offset = 0
    attention_kinds = {
        "typed_search": "zoom",
        "local_results": "spotlight",
        "rank_reveal": "circle",
        "evidence_proof": "circle",
        "first_test": "zoom",
        "cta": "zoom",
    }
    cue_phrases = {
        "typed_search": "typed",
        "local_results": ("initial Maps results" if maps_direct else "local results"),
        "rank_reveal": "found you at position",
        "evidence_proof": "website",
        "first_test": "first test",
        "cta": "run this exact search",
    }
    for index, beat in enumerate(narrative):
        alignment = alignments[beat.key]
        duration = max(0.1, _duration(alignment))
        beat_start = float(alignment.get("timeline_start_seconds", offset))
        end = beat_start + duration
        beats.append(ManifestBeat(
            beat.key, beat_start, end, beat.spoken_text, beat.evidence_ids,
            beat.on_screen_text, "fade" if index in (0, len(narrative) - 1) else "cut",
        ))
        beat_sentences, local_ranges = _sentence_ranges(
            beat, alignment, character_offset, beat_start
        )
        sentences.extend(beat_sentences)
        for event in captioning.caption_events([{
            "offset": beat_start,
            "alignment": alignment,
            "sentence_ranges": local_ranges,
        }], max_words=4, max_seconds=2.6, sentence_gap_seconds=3 / 30):
            caption_events.append({
                "text": event.text,
                "start_seconds": event.start,
                "end_seconds": event.end,
                "words": [dataclasses.asdict(word) for word in event.words],
            })
        focus_id = beat.focus_evidence_id
        if focus_id and beat.key not in {"first_test", "cta"}:
            phrase = cue_phrases.get(beat.key, beat.on_screen_text.split(":", 1)[0][:48])
            local_start = min(max(0.2, _phrase_time(beat.spoken_text, alignment, phrase)),
                              max(0.2, duration - 0.8))
            cue_start = beat_start + local_start
            cues.append(AttentionCue(
                beat.key,
                attention_kinds[beat.key],
                cue_start,
                min(end, cue_start + min(5.5, max(0.6, duration - local_start))),
                focus_id,
                None,
                phrase,
                display_label=display_label(focus_id),
            ))
        offset = max(offset, end)
        character_offset += len(beat.spoken_text) + int(alignment.get("separator_length", 2))

    # Keep the visual beat active through the provider's natural inter-section
    # pause. Captions remain governed by exact sentence/word timestamps.
    for index in range(len(beats) - 1):
        if beats[index].end_seconds < beats[index + 1].start_seconds:
            beats[index] = dataclasses.replace(
                beats[index], end_seconds=beats[index + 1].start_seconds
            )
    caption_events = enforce_caption_sentence_gaps(caption_events, fps=30, gap_frames=3)
    return beats, cues, caption_events, sentences, offset


def _action_specs(bundle: EvidenceBundle, *, maps_direct: bool,
                  places_ui: bool) -> list[tuple]:
    specs: list[tuple] = [
        ("type", "typed_search", ("ran" if places_ui else "typed"), "search.query", {
            "text": bundle.query, "duration": 2.8, "char_delay_ms": [45, 110],
            "word_pause_ms": [120, 180], "enter_pause_ms": [250, 400],
        }),
        ("zoom", "typed_search", ("Google Maps" if maps_direct else "Google"), "search.query", {
            "duration": 0.8, "scale": 1.08,
        }),
        ("hold", "typed_search", ("standardized" if places_ui else "fresh"), "search.query", {
            "duration": 0.95,
        }),
        ("hold", "local_results", ("initial Maps results" if maps_direct else
                                    "initial viewport" if places_ui else "first screen"),
         "search.above_fold_count", {
            "duration": 1.2,
        }),
        ("scroll", "rank_reveal", ("result position" if places_ui else "found you"),
         "target.rank", {
            "delta_y": 720, "duration": 0.42, "settle_ms": 350,
        }),
        ("zoom", "rank_reveal", "position", "target.rank", {
            "duration": 0.9, "scale": 1.12,
        }),
        ("spotlight", "rank_reveal", "reviews", "target.review_count", {"duration": 1.0}),
        ("scroll", "rank_reveal", bundle.competitor.name, "competitor.rank", {
            "delta_y": -720, "duration": 0.8, "settle_ms": 350,
        }),
        ("circle", "rank_reveal", "visible review gap", "competitor.review_count", {"duration": 1.1}),
        ("click", "evidence_proof", ("official place data" if places_ui else
                                      "live Maps profile" if maps_direct else "live profile"),
         "target.website_state", {
            "duration": 0.8, "destination": "profile",
        }),
        ("zoom", "evidence_proof", ("Website control" if places_ui else "action row"),
         "target.website_state", {
            "duration": 1.0, "scale": 1.16,
        }),
        ("spotlight", "evidence_proof", ("no Website control" if places_ui else "website button"),
         "target.website_state", {
            "duration": 1.1,
        }),
        ("move", "evidence_proof", "no website path", "target.website_state", {
            "duration": 0.8,
        }),
        ("hold", "first_test", "first test", "target.website_state", {
            "duration": 1.2, "editorial_card": "no_website_first_test",
        }),
        ("move", "cta", "take my word", "search.query", {
            "duration": 0.8, "destination": "search",
        }),
        ("hold", "cta", "exact search", "target.rank", {"duration": 1.1}),
        ("move", "cta", "looks fine", "target.rank", {"duration": 0.9}),
        ("hold", "cta", "reply \"show me\"", "target.rank", {"duration": 1.5}),
    ]
    if not maps_direct:
        specs.insert(3, (
            "click", "local_results", ("relevance list" if places_ui else "opened Maps"),
            "search.above_fold_count", {
                "duration": 0.95,
                "destination": ("places_ui_results" if places_ui else "local_results"),
            },
        ))
    else:
        specs.insert(4, (
            "move", "local_results", "first screen", "search.above_fold_count", {
                "duration": 1.8,
            },
        ))
        specs.insert(5, (
            "move", "local_results", "kept scrolling", "target.rank", {
                "duration": 0.8,
            },
        ))
    if places_ui:
        specs.insert(11, (
            "hold", "evidence_proof", "website address", "target.website_uri_present",
            {"duration": 0.8},
        ))
    return specs


def _build_actions(action_specs: list[tuple], beats_by_key: dict[str, ManifestBeat],
                   bundle: EvidenceBundle, alignments: dict[str, dict], *,
                   places_ui: bool) -> list[ManifestAction]:
    actions: list[ManifestAction] = []
    for source_index, (action_type, beat_key, phrase, evidence_id, value) in enumerate(action_specs):
        beat = beats_by_key.get(beat_key)
        if beat is None:
            continue
        provenance = bundle.provenance.get(evidence_id) if evidence_id else None
        expected_text = str(provenance.value) if provenance and provenance.value is not None else ""
        target_role = str(evidence_id or "screen").rsplit(".", 1)[-1]
        if evidence_id and evidence_id.startswith("competitor."):
            target_role = "competitor_" + target_role
        if places_ui and evidence_id == "target.rank":
            expected_text = bundle.target.name
            target_role = "name"
        elif places_ui and evidence_id == "competitor.rank":
            expected_text = bundle.competitor.name
            target_role = "competitor_name"
        website_finding = next((item for item in bundle.website_findings
                                if item.finding_id == evidence_id), None)
        if website_finding is not None:
            expected_text = website_finding.expected_text
            target_role = "website_finding"
        if evidence_id == "target.website_state" and expected_text == "missing_link":
            expected_text = "Website"
            target_role = "profile_actions"
        # Live-video overlays may only use geometry captured during the
        # actual performance. Preflight boxes remain screenshot fallback data.
        target_box = None if action_type in {"zoom", "spotlight", "circle"} else \
            _box_for(bundle, evidence_id)
        actions.append(_action(
            action_type, beat, phrase, evidence_id, alignments[beat_key],
            action_id=f"{source_index:02d}-{beat_key}-{action_type}",
            expected_text=expected_text,
            target_role=target_role,
            target_box=target_box,
            **value,
        ))
    actions.sort(key=lambda item: item.start_seconds)
    for index in range(len(actions) - 1):
        if actions[index].end_seconds > actions[index + 1].start_seconds:
            actions[index] = dataclasses.replace(
                actions[index], end_seconds=actions[index + 1].start_seconds
            )
    return [
        dataclasses.replace(action, end_seconds=beats_by_key[action.beat_key].end_seconds)
        if action.beat_key == "first_test" and action.value.get("editorial_card")
        else action
        for action in actions
    ]


def build_video_manifest(bundle: EvidenceBundle, narrative: list[AuditBeat],
                         alignments: dict[str, dict], voice: dict, *,
                         cta: str | None = None,
                         template_version: str = "no-site-low-rank-v1") -> VideoManifest:
    maps_direct = template_version == maps_first.CONTRACT
    if cta is None:
        cta = MAPS_FIRST_CTA if maps_direct else CONTRARIAN_CTA
    beats, cues, caption_events, sentences, offset = _narrative_timeline(
        narrative, alignments, maps_direct=maps_direct
    )
    beats_by_key = {beat.key: beat for beat in beats}
    places_ui = template_version == "google-places-relevance-v1"
    specs = _action_specs(bundle, maps_direct=maps_direct, places_ui=places_ui)
    actions = _build_actions(specs, beats_by_key, bundle, alignments, places_ui=places_ui)
    return VideoManifest(
        width=1920,
        height=1080,
        fps=30,
        duration_seconds=offset,
        beats=tuple(beats),
        cues=tuple(cues),
        captions={
            "max_words": 4,
            "max_lines": 2,
            "max_chars_per_line": 32,
            "sentence_gap_frames": 3,
            "position": "fixed_lower_third",
            "safe_bottom_px": 190,
            "avoid_active_evidence": True,
            "events": caption_events,
        },
        voice=dict(voice),
        cta=cta,
        sentences=tuple(sentences),
        actions=tuple(actions),
        template_version=template_version,
        capture_entrypoint=bundle.capture_entrypoint,
        creative_variant=("places_ui_relevance" if places_ui else "baseline"),
    )


def competitor_phrase(bundle: EvidenceBundle) -> str:
    return bundle.competitor.name


def _caption_events(alignment: dict, offset: float, max_words: int = 6) -> list[dict]:
    chars = list(alignment.get("characters") or ())
    starts = list(alignment.get("character_start_times_seconds") or ())
    ends = list(alignment.get("character_end_times_seconds") or ())
    words = []
    index = 0
    while index < len(chars):
        while index < len(chars) and str(chars[index]).isspace():
            index += 1
        if index >= len(chars):
            break
        start = index
        while index < len(chars) and not str(chars[index]).isspace():
            index += 1
        words.append({
            "text": "".join(chars[start:index]),
            "start_seconds": offset + float(starts[start]),
            "end_seconds": offset + float(ends[index - 1]),
        })
    events = []
    for position in range(0, len(words), max_words):
        group = words[position:position + max_words]
        events.append({
            "text": " ".join(word["text"] for word in group),
            "start_seconds": group[0]["start_seconds"],
            "end_seconds": group[-1]["end_seconds"],
        })
    return events


def _validate_badge_labels(manifest: VideoManifest) -> list[str]:
    """No badge string may be missing or echo a raw dotted provenance ID."""
    errors = []
    for cue in manifest.cues:
        if not cue.display_label or _RAW_EVIDENCE_ID.fullmatch(cue.display_label):
            errors.append(
                f"{cue.beat_key}/{cue.kind}: badge label missing or raw provenance ID"
            )
    for action in manifest.actions:
        if action.action_type in {"zoom", "spotlight", "circle"} and (
                not action.display_label
                or _RAW_EVIDENCE_ID.fullmatch(action.display_label)):
            errors.append(
                f"{action.action_id}: badge label missing or raw provenance ID"
            )
    return errors


def validate_manifest(manifest: VideoManifest, *, cue_tolerance_seconds: float = 0.15,
                      require_runtime_trace: bool = False) -> list[str]:
    errors = []
    if manifest.renderer != "hyperframes":
        errors.append("campaign-ready manifest must use hyperframes")
    if manifest.schema != MANIFEST_SCHEMA:
        errors.append(f"campaign manifest must use schema {MANIFEST_SCHEMA}")
    if manifest.template_version not in {
        "no-site-low-rank-v1", maps_first.CONTRACT, "google-places-relevance-v1",
    }:
        errors.append("campaign manifest uses an unknown evidence template")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", manifest.creative_variant):
        errors.append("creative variant must be a stable lowercase identifier")
    expected_cta = MAPS_FIRST_CTA if manifest.template_version == maps_first.CONTRACT else CONTRARIAN_CTA
    if manifest.cta != expected_cta:
        errors.append("CTA must use the approved contrarian reply copy")
    expected_entrypoint = {
        "no-site-low-rank-v1": maps_first.LEGACY_CAPTURE_ENTRYPOINT,
        maps_first.CONTRACT: maps_first.CAPTURE_ENTRYPOINT,
        "google-places-relevance-v1": "google_places_ui",
    }.get(manifest.template_version)
    if expected_entrypoint and manifest.capture_entrypoint != expected_entrypoint:
        errors.append("manifest capture entrypoint does not match its template")
    if not 50 <= manifest.duration_seconds <= 58:
        errors.append("campaign timeline must be between 50 and 58 seconds")
    if manifest.captions.get("position") != "fixed_lower_third":
        errors.append("captions must stay in the fixed lower third")
    if int(manifest.captions.get("sentence_gap_frames") or 0) < 3:
        errors.append("captions require three clear frames between sentences")
    if abs(manifest.duration_seconds - (manifest.beats[-1].end_seconds if manifest.beats else 0)) > 0.01:
        errors.append("timeline duration does not match ordered beats")
    ordered = sorted(manifest.cues, key=lambda cue: cue.start_seconds)
    for cue in ordered:
        if cue.end_seconds <= cue.start_seconds:
            errors.append(f"{cue.beat_key}: cue has non-positive duration")
        beat = next((item for item in manifest.beats if item.key == cue.beat_key), None)
        if beat is None or cue.start_seconds < beat.start_seconds - cue_tolerance_seconds \
                or cue.end_seconds > beat.end_seconds + cue_tolerance_seconds:
            errors.append(f"{cue.beat_key}: cue is not synchronized to narration")
    for first, second in zip(ordered, ordered[1:]):
        if second.start_seconds < first.end_seconds:
            errors.append(
                f"attention overlap: {first.beat_key}/{first.kind} and "
                f"{second.beat_key}/{second.kind}"
            )
    for event in manifest.captions.get("events") or ():
        containing = [sentence for sentence in manifest.sentences
                      if sentence.start_seconds <= event["start_seconds"]
                      and event["end_seconds"] <= sentence.end_seconds]
        if not containing:
            errors.append(f"caption crosses sentence boundary: {event['text']}")
        word_count = len(event["text"].split())
        if not 2 <= word_count <= 4:
            errors.append(f"caption must contain two to four words: {event['text']}")
    if manifest.voice.get("engine") == "fish_audio":
        expected = {
            "voice_id": "22222222222222222222222222222222",
            "model": "s2.1-pro-free",
        }
        for key, value in expected.items():
            if manifest.voice.get(key) != value:
                errors.append(f"Fish voice metadata has wrong {key}")
        if manifest.voice.get("timestamp_source") != "fish_word_segments":
            errors.append("Fish voice metadata requires exact timestamp source")
        if manifest.voice.get("timestamp_complete") is not True:
            errors.append("Fish voice metadata requires complete native timestamps")
        if manifest.voice.get("take_id") not in {"A", "B", "C"}:
            errors.append("Fish voice metadata requires selected take ID")
        if manifest.voice.get("condition_on_previous_chunks") is not True:
            errors.append("Fish voice must condition on previous chunks")
    errors.extend(_validate_badge_labels(manifest))
    for action in manifest.actions:
        beat = next((item for item in manifest.beats if item.key == action.beat_key), None)
        if beat and action.anchor_phrase.casefold() not in beat.narration.casefold():
            errors.append(f"{action.action_id}: action anchor phrase is not in narration")
        if abs(action.start_seconds - action.anchor_seconds) > cue_tolerance_seconds:
            errors.append(f"{action.beat_key}: action is more than 150ms from narration anchor")
        if action.end_seconds <= action.start_seconds:
            errors.append(f"{action.action_id}: action has non-positive duration")
        if not 100 <= action.lead_ms <= 150:
            errors.append(f"{action.action_id}: action lead must be between 100 and 150ms")
        if not 250 <= action.settle_ms <= 500:
            errors.append(f"{action.action_id}: action settle must be between 250 and 500ms")
        if action.action_type == "zoom" and not 1.08 <= action.camera_scale <= 1.18:
            errors.append(f"{action.action_id}: zoom scale must be between 1.08 and 1.18")
        if action.action_type in {"zoom", "spotlight", "circle"}:
            if not action.expected_text or not action.target_role:
                errors.append(f"{action.action_id}: attention target lacks expected DOM identity")
            if require_runtime_trace and (not action.runtime_trace_bound or action.target_box is None):
                errors.append(f"{action.action_id}: attention target lacks runtime trace geometry")
    ordered_actions = sorted(manifest.actions, key=lambda item: item.start_seconds)
    for first, second in zip(ordered_actions, ordered_actions[1:]):
        if first.end_seconds > second.start_seconds + 1e-6:
            errors.append(f"action overlap: {first.action_id} and {second.action_id}")
        allowed_gap = (
            4.0 if second.beat_key == "cta"
            or manifest.template_version == "google-places-relevance-v1" else 3.0
        )
        if second.start_seconds - first.end_seconds > allowed_gap + 1e-6:
            errors.append(f"unexplained static hold before {second.action_id}")
    return errors
