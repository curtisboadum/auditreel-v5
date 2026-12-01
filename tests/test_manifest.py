# @status: green, exercises auditreel/manifest.py
# @issues: none
# @todo: none

"""Video manifest cue timing and deterministic attention control."""

import dataclasses
from datetime import datetime, timezone

from auditreel.evidence import build_evidence_bundle
from auditreel.issues import build_customer_narrative, select_issues
from auditreel.manifest import build_video_manifest, validate_manifest
from auditreel.maps_first import CONTRACT as MAPS_FIRST_CONTRACT


def _inputs():
    bundle = build_evidence_bundle({
        "query": "roofer Tampa FL",
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "source_url": "https://www.google.com/maps/search/roofer+Tampa+FL",
        "screenshot": "/tmp/search.png",
        "results": [
            {"name": "First Roof", "rank": 1, "rating": 4.9,
             "review_count": 600, "above_fold": True, "website_state": "linked",
             "website_url": "https://first.example", "profile_url": "https://maps/first",
             "bbox": {"x": 20, "y": 180, "width": 600, "height": 190}},
            {"name": "Example Dry", "rank": 8, "rating": 4.5,
             "review_count": 201, "above_fold": False, "website_state": "missing_link",
             "profile_url": "https://maps/stay",
             "bbox": {"x": 20, "y": 500, "width": 600, "height": 190}},
        ],
    }, "Example Dry")
    narrative = build_customer_narrative(
        bundle, select_issues(bundle), "https://cal.com/flowaudit/audit"
    )
    return bundle, narrative


def _alignment(text):
    chars = list(text)
    return {
        "characters": chars,
        "character_start_times_seconds": [i * 0.07 for i in range(len(chars))],
        "character_end_times_seconds": [(i + 1) * 0.07 for i in range(len(chars))],
    }


def test_manifest_uses_word_timestamps_dom_boxes_and_one_focus_at_a_time():
    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    manifest = build_video_manifest(bundle, narrative, alignments, voice={"name": "Hale"})

    assert manifest.width == 1920 and manifest.height == 1080
    assert 50 <= manifest.duration_seconds <= 58
    assert manifest.schema == "auditreel.video-manifest/v4"
    assert manifest.template_version == "no-site-low-rank-v1"
    assert manifest.creative_variant == "baseline"
    assert manifest.cta.startswith("Don't take my word for it.")
    assert manifest.voice["name"] == "Hale"
    assert manifest.sentences
    assert manifest.actions
    assert all(sentence.character_end > sentence.character_start for sentence in manifest.sentences)
    assert {action.action_type for action in manifest.actions} >= {"type", "scroll", "zoom", "spotlight", "hold"}
    assert all(cue.focus_box is None for cue in manifest.cues)
    assert all(cue.end_seconds > cue.start_seconds for cue in manifest.cues)
    assert validate_manifest(manifest) == []


def test_canonical_actions_carry_motion_contract_and_stay_voice_anchored():
    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    video = build_video_manifest(bundle, narrative, alignments, voice={})

    assert all(action.lead_ms <= 150 for action in video.actions)
    assert all(action.settle_ms >= 250 for action in video.actions)
    assert all(action.easing == "cubic-bezier(.22,.78,.2,1)" for action in video.actions)
    assert all(action.cursor_path for action in video.actions)
    assert all(1.08 <= action.camera_scale <= 1.18
               for action in video.actions if action.action_type == "zoom")
    assert all(action.target_box is None for action in video.actions
               if action.action_type in {"zoom", "spotlight", "circle"})


def test_maps_first_manifest_has_direct_entrypoint_and_no_search_to_maps_click():
    bundle, _ = _inputs()
    bundle = dataclasses.replace(bundle, capture_entrypoint="google_maps_direct")
    narrative = build_customer_narrative(
        bundle, select_issues(bundle), "https://cal.com/flowaudit/audit",
        contract=MAPS_FIRST_CONTRACT,
    )
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    video = build_video_manifest(
        bundle, narrative, alignments, voice={}, template_version=MAPS_FIRST_CONTRACT,
    )
    assert video.capture_entrypoint == "google_maps_direct"
    assert video.template_version == MAPS_FIRST_CONTRACT
    assert "in Google Maps yourself" in video.cta
    assert not any(
        action.action_type == "click"
        and action.value.get("destination") == "local_results"
        for action in video.actions
    )
    assert validate_manifest(video) == []


def test_actions_refresh_attention_every_four_seconds_without_collisions():
    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    video = build_video_manifest(bundle, narrative, alignments, voice={})
    actions = sorted(video.actions, key=lambda item: item.start_seconds)

    assert actions[0].start_seconds <= 2
    assert all(second.start_seconds - first.end_seconds <= (
                   4.0 if second.beat_key == "cta" else 3.0
               ) + 1e-6 for first, second in zip(actions, actions[1:]))
    assert all(first.end_seconds <= second.start_seconds
               for first, second in zip(actions, actions[1:]))
    assert actions[-1].end_seconds >= video.duration_seconds - 5


def test_caption_timeline_has_three_clear_frames_between_all_sentences_including_beats():
    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    video = build_video_manifest(bundle, narrative, alignments, voice={})
    events = video.captions["events"]

    terminal = (".", "!", "?", '."', '!"', '?"')
    for first, second in zip(events, events[1:]):
        if first["text"].rstrip().endswith(terminal):
            gap = second["start_seconds"] - first["end_seconds"]
            assert gap >= 3 / 30 - 1e-6


def test_manifest_captions_never_cross_explicit_sentence_ranges():
    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    video = build_video_manifest(bundle, narrative, alignments, voice={})
    sentence_ranges = [(item.start_seconds, item.end_seconds) for item in video.sentences]
    for event in video.captions["events"]:
        assert any(
            start <= event["start_seconds"] and event["end_seconds"] <= end
            for start, end in sentence_ranges
        )


def test_validator_rejects_overlapping_attention_devices():
    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    manifest = build_video_manifest(bundle, narrative, alignments, voice={})
    cue = manifest.cues[0]
    duplicate = cue.__class__(**{**cue.to_dict(), "kind": "spotlight"})
    broken = manifest.__class__(**{**manifest.to_dict(), "cues": [*manifest.cues, duplicate]})
    assert any("overlap" in error for error in validate_manifest(broken))


def test_validator_blocks_visual_action_more_than_150ms_from_spoken_anchor():
    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    video = build_video_manifest(bundle, narrative, alignments, voice={})
    first = video.actions[0]
    late = dataclasses.replace(first, start_seconds=first.anchor_seconds + .151)
    broken = dataclasses.replace(video, actions=(late, *video.actions[1:]))
    assert any("150ms" in error for error in validate_manifest(broken))


def test_badge_labels_are_human_and_never_raw_provenance_ids():
    import re

    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    manifest = build_video_manifest(bundle, narrative, alignments, voice={})
    raw = re.compile(r"[a-z_]+\.[a-z_.]+")
    assert manifest.cues
    for cue in manifest.cues:
        assert cue.display_label
        assert not raw.fullmatch(cue.display_label), cue.display_label
    for action in manifest.actions:
        assert action.display_label
        assert not raw.fullmatch(action.display_label), action.display_label


def test_validator_rejects_raw_provenance_id_badge_label():
    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    manifest = build_video_manifest(bundle, narrative, alignments, voice={})
    leaked = dataclasses.replace(manifest.cues[0], display_label="target.website_cta_count")
    broken = dataclasses.replace(manifest, cues=(leaked, *manifest.cues[1:]))
    assert any("badge label" in error for error in validate_manifest(broken))


def test_validator_pins_manifest_schema_v4():
    bundle, narrative = _inputs()
    alignments = {beat.key: _alignment(beat.spoken_text) for beat in narrative}
    manifest = build_video_manifest(bundle, narrative, alignments, voice={})
    stale = dataclasses.replace(manifest, schema="auditreel.video-manifest/v3")
    assert any("schema" in error for error in validate_manifest(stale))
