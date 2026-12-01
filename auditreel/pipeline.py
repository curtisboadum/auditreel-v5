# @status: green, helpers covered by tests/test_pipeline.py; run() proven by bin/auditreel-one
# @issues: none
# @todo: none

"""AuditReel CLI.

The default route is the fail-closed evidence and HyperFrames campaign pipeline.
The former six-scene FFmpeg route remains explicit legacy regression coverage and
can never be marked campaign-ready.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import logging
import os
import sys

from auditreel import cards, captions, compose, config, costs, effects
from auditreel import facts as facts_mod
from auditreel import recorder, scenes as scenes_mod, script_gen, tts

log = logging.getLogger("auditreel")

# Single source of truth for the scene order lives in scenes.py.
SCENE_ORDER = scenes_mod.SCENE_ORDER
CARD_SCENES = {"intro", "gap", "cta"}
RECORD_SCENES = {"their_listing", "competitor_listing", "website"}

# Conservative per-1k-character estimates for the paid path, by model.
ELEVEN_USD_PER_1K = {"eleven_multilingual_v2": 0.22, "eleven_flash_v2_5": 0.11}
DEFAULT_ELEVEN_USD_PER_1K = 0.22
FISH_USD_PER_M_UTF8_BYTES = 15.0


def _rate(model):
    return ELEVEN_USD_PER_1K.get(model, DEFAULT_ELEVEN_USD_PER_1K)


def estimate_tts_cost(text: str, model: str, engine_name: str) -> float:
    if engine_name == "fish_audio":
        if model == "s2.1-pro-free":
            return 0.0
        return len(text.encode("utf-8")) / 1_000_000 * FISH_USD_PER_M_UTF8_BYTES
    return len(text) / 1000 * _rate(model)


# --- pure helpers ----------------------------------------------------------

def scene_offsets(order, durations) -> dict:
    """Cumulative start offset of each scene in the concatenated timeline."""
    offsets, acc = {}, 0.0
    for key in order:
        offsets[key] = acc
        acc += durations[key]
    return offsets


def caption_scenes(order, alignments, durations) -> list:
    """Pair each scene's alignment with its cumulative offset for captions."""
    offsets = scene_offsets(order, durations)
    return [{"offset": offsets[k], "alignment": alignments[k]} for k in order]


def build_clips(order, video_map, audio_map) -> list:
    """Assemble ordered SceneClips from per-scene (video, kind) + (audio, dur)."""
    clips = []
    for key in order:
        video, kind = video_map[key]
        audio, duration = audio_map[key]
        clips.append(compose.SceneClip(video, audio, kind, duration))
    return clips


def select_engine(settings, force=None):
    """Return the configured Fish engine, or diagnostic macOS speech fallback."""
    tts_cfg = settings["tts"]
    if force == "macsay":
        return tts.MacSayTTS(rate=tts_cfg.get("say_rate")), "macsay"
    if force != "fish_audio":
        force = None
    key = tts.resolve_fish_audio_key(
        names=tts_cfg.get("key_names"),
        dotenv_path=settings["paths"].get("dotenv", ".env"),
    )
    if not key:
        if force == "fish_audio":
            raise RuntimeError("--engine fish_audio requested but no API key resolved")
        return tts.MacSayTTS(rate=tts_cfg.get("say_rate")), "macsay"
    voice_id = tts_cfg.get("voice_id")
    voice_name = tts_cfg.get("voice_name")
    if not voice_id:
        raise RuntimeError("Fish Audio voice_id is required for deterministic narration")
    engine = tts.FishAudioTTS(
        api_key=key, voice_id=voice_id, voice_name=voice_name,
        model=tts_cfg.get("model", "s2.1-pro-free"),
        temperature=tts_cfg.get("temperature", 0.7),
        top_p=tts_cfg.get("top_p", 0.7),
        speed=tts_cfg.get("speed", 0.98),
        volume=tts_cfg.get("volume", 0),
        normalize_loudness=tts_cfg.get("normalize_loudness", True),
        chunk_length=tts_cfg.get("chunk_length", 200),
        mp3_bitrate=tts_cfg.get("mp3_bitrate", 192),
        latency=tts_cfg.get("latency", "normal"),
    )
    return engine, "fish_audio"


# --- retry -----------------------------------------------------------------

def _retry(fn, attempts=3, label=""):
    last = None
    for i in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - stage-level retry boundary
            last = exc
            log.warning("%s attempt %d/%d failed: %s", label, i, attempts, exc)
    raise last


def _exists(path):
    return os.path.exists(path) and os.path.getsize(path) > 0


def _content_hash(text) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_text(path):
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError:
        return None


def _fresh(artifact_path, hash_path, expected_hash) -> bool:
    """A cached artifact is reusable only if it exists AND the recorded hash of
    its inputs matches, so a regenerated script never leaves stale audio/cards."""
    return _exists(artifact_path) and _read_text(hash_path) == expected_hash


# --- stages ----------------------------------------------------------------

def _scene_cost(text, model, engine_name="elevenlabs"):
    return estimate_tts_cost(text, model, engine_name)


def _billable_failure(exc) -> bool:
    """True only for a 5xx (provider likely generated then errored). 4xx (auth/
    quota) and network failures are not billed, so must not be recorded."""
    import requests

    resp = getattr(exc, "response", None)
    return (isinstance(exc, requests.HTTPError) and resp is not None
            and resp.status_code >= 500)


def _stage_tts(engine, engine_name, script, out_dir, cost_ledger, resume):
    audio_map, alignments = {}, {}
    paid = engine_name in {"fish_audio", "elevenlabs"} and cost_ledger is not None
    model = getattr(engine, "model", "")

    # Split scenes into already-synthesized (cached) and to-do (uncached). A
    # cached scene is only reused when the narration text still hashes to what
    # was synthesized, so a regenerated script forces a re-synth.
    todo = {}
    for key in SCENE_ORDER:
        audio_path = os.path.join(out_dir, f"audio_{key}.{engine.ext}")
        align_path = os.path.join(out_dir, f"align_{key}.json")
        hash_path = os.path.join(out_dir, f"audio_{key}.hash")
        text_hash = _content_hash(script[key])
        if resume and _exists(align_path) and _fresh(audio_path, hash_path, text_hash):
            audio_map[key] = (audio_path, compose.ffprobe_duration(audio_path))
            alignments[key] = json.loads(open(align_path).read())
        else:
            todo[key] = (audio_path, align_path, hash_path, text_hash)

    # Aggregate pre-check over ONLY the uncached scenes: cached scenes were paid
    # for on a prior run, so counting them could wrongly block a --resume at the cap.
    if paid and todo:
        est = sum(_scene_cost(script[k], model, engine_name) for k in todo)
        log.info("tts: est $%.4f for %d uncached scenes; $%.4f left under the cap",
                 est, len(todo), cost_ledger.remaining())
        cost_ledger.check(est)  # raises CostCapExceeded before any paid call

    for key, (audio_path, align_path, hash_path, text_hash) in todo.items():
        text = script[key]
        try:
            result = _retry(lambda t=text, p=audio_path: engine.synthesize(t, p),
                            label=f"tts[{key}]")
            with open(align_path, "w") as fh:
                json.dump(result.alignment, fh)
            with open(hash_path, "w") as fh:
                fh.write(text_hash)
            audio_map[key] = (audio_path, result.duration)
            alignments[key] = result.alignment
            if paid:  # 2xx confirmed -> generation was billed
                cost_ledger.record("auditreel", engine.model, len(text), 0,
                                   _scene_cost(text, model, engine_name))
        except Exception as exc:
            # Bill a failure ONLY when the provider likely generated then errored
            # (a 5xx). A 4xx (auth/quota) or a network error is not billed, so
            # recording it would over-count the shared cap (the 401-on-quota case).
            if paid and _billable_failure(exc):
                cost_ledger.record("auditreel", engine.model, len(text), 0,
                                   _scene_cost(text, model, engine_name))
            raise
    return audio_map, alignments


def _stage_record(facts, settings, out_dir, resume, headless):
    plan = {s.key: s for s in scenes_mod.build_scenes(facts, settings["scenes"])}
    video_map = {}
    to_record = {}
    for key in RECORD_SCENES:
        mp4 = os.path.join(out_dir, f"scene_{key}.mp4")
        png = os.path.join(out_dir, f"scene_{key}.png")
        if resume and _exists(mp4):
            video_map[key] = (mp4, "clip")
        elif resume and _exists(png):
            video_map[key] = (png, "still")
        else:
            to_record[key] = plan[key]
    if to_record:
        with recorder.browser_session(headless=headless) as session:
            for key, scene in to_record.items():
                result = recorder.record_scene(
                    session, url=scene.url, key=key, out_dir=out_dir,
                    target_seconds=scene.target_seconds,
                    fps=settings["video"]["fps"],
                )
                video_map[key] = (result.path, result.kind)
                if result.blocked:
                    log.info("scene %s blocked (%s); used still", key, result.blocked)
    return video_map


def _stage_screen_effects(af, settings, out_dir, video_map, durations, resume):
    """Composite each recorded scene into the Screen-Studio look (keyframed zoom
    + inset on the branded background). Card scenes are untouched."""
    plan = {s.key: s for s in scenes_mod.build_scenes(af, settings["scenes"])}
    width, height = settings["video"]["width"], settings["video"]["height"]
    layout = effects.composite_layout(
        width, height, inset_scale=settings["video"].get("inset_scale", 0.92))
    assets = compose.screen_effect_assets(
        os.path.join(out_dir, "fx"), settings["brand"], layout, width, height)
    fps = settings["video"]["fps"]
    for key in RECORD_SCENES:
        src, kind = video_map[key]
        fx_path = os.path.join(out_dir, f"fx_{key}.mp4")
        if resume and _exists(fx_path):
            video_map[key] = (fx_path, "composited")
            continue
        scene = plan[key]
        dur = durations[key]
        # A recorded clip gets a spring-smoothed synthetic cursor (a human hand);
        # a screenshot fallback has no motion to accompany, so skip it there.
        working = src
        if kind == "clip":
            cur_path = os.path.join(out_dir, f"cur_{key}.mp4")
            wx, wy = effects.synth_cursor_waypoints(scene.focus, dur)
            _retry(lambda s=src, p=cur_path, x=wx, y=wy: compose.overlay_cursor(
                s, x, y, dur, p, width=width, height=height, fps=fps),
                attempts=2, label=f"cursor[{key}]")
            working = cur_path
        spec = effects.ZoomSpec.for_scene(dur, target=scene.zoom_target, focus=scene.focus)
        _retry(lambda s=working, k=kind, p=fx_path, sp=spec: compose.apply_screen_effects(
            s, dur, sp, layout, assets, p, width=width, height=height, fps=fps,
            is_still=(k == "still")), attempts=2, label=f"fx[{key}]")
        video_map[key] = (fx_path, "composited")
    return video_map


def run_legacy(entity_id, settings=None, competitor_id=None, resume=False,
               headless=True, engine=None):
    """Run the full pipeline for one entity. Returns a summary dict."""
    from auditreel.campaign import validate_entity_id

    entity_id = validate_entity_id(entity_id)
    settings = settings or config.load_settings()
    out_dir = os.path.join(settings["paths"]["out_dir"], entity_id)
    os.makedirs(out_dir, exist_ok=True)
    summary = {"entity_id": entity_id, "out_dir": out_dir}

    # 1. facts (+ render-time website liveness so a stale "site is dead" audit
    #    never becomes a false claim over footage of the site loading)
    af = facts_mod.load_facts(
        settings["paths"]["leads_db"], entity_id, competitor_id,
        min_gap_ratio=settings.get("facts", {}).get("min_gap_ratio",
                                                    facts_mod.DEFAULT_MIN_GAP_RATIO),
    )
    # Refresh narrated numbers from the live listings and re-check the gap thesis
    # so narration never contradicts the footage; then probe website liveness.
    af = _verify_facts_live(af, settings, headless)
    if af.has_website:
        af = dataclasses.replace(af, website_live=_probe_website_live(af.website))
        summary["website_live"] = af.website_live
    with open(os.path.join(out_dir, "facts.json"), "w") as fh:
        json.dump(_facts_json(af), fh, indent=2)
    summary["lead"] = f"{af.name} ({af.trade}, {af.city} {af.state})"
    summary["competitor"] = f"{af.competitor.name} ({af.competitor.review_count} reviews)"
    summary["review_count"] = af.review_count
    summary["gap_ratio"] = round(af.gap_ratio, 1)

    # 2. script
    script = script_gen.build_narration(af, settings["sender"])
    with open(os.path.join(out_dir, "script.json"), "w") as fh:
        json.dump(script, fh, indent=2)

    # 3. tts (with shared cost cap)
    cost_ledger = costs.CostLedger.open(
        ledger_script=settings["paths"].get("cost_ledger"),
        state_dir=settings["paths"]["state_dir"],
    )
    tts_engine, engine_name = select_engine(settings, force=engine)
    audio_map, alignments = _stage_tts(tts_engine, engine_name, script, out_dir,
                                       cost_ledger, resume)
    durations = {k: audio_map[k][1] for k in SCENE_ORDER}
    summary["engine"] = engine_name
    summary["total_narration_s"] = round(sum(durations.values()), 1)

    # 4. cards
    card_paths = _stage_cards(af, settings, out_dir, resume)

    # 5. record + Screen-Studio composite (zoom + inset on branded background)
    video_map = _stage_record(af, settings, out_dir, resume, headless)
    video_map = _stage_screen_effects(af, settings, out_dir, video_map, durations, resume)
    for key in CARD_SCENES:
        video_map[key] = (card_paths[key], "still")

    # 6. captions (pack the events ONCE, then feed both the .ass and the PNGs)
    cap_scenes = caption_scenes(SCENE_ORDER, alignments, durations)
    cap_style = captions.CaptionStyle.from_settings(
        settings["captions"], highlight=settings["brand"].get("accent"))
    events = captions.caption_events(cap_scenes, settings["captions"]["max_words"],
                                     settings["captions"]["max_seconds"])
    with open(os.path.join(out_dir, "captions.ass"), "w") as fh:
        fh.write(captions.render_ass(events, cap_style))
    caps = captions.render_caption_pngs(
        events, os.path.join(out_dir, "caps"), cap_style,
        width=settings["video"]["width"], height=settings["video"]["height"],
    )
    summary["caption_events"] = len(caps)

    # 7. compose + gate
    clips = build_clips(SCENE_ORDER, video_map, audio_map)
    final = os.path.join(out_dir, "final.mp4")
    logo = settings["brand"].get("logo")
    logo = logo if logo and os.path.exists(logo) else None
    _retry(lambda: compose.compose(clips, out_path=final, captions=caps,
                                   logo_path=logo, crf=settings["video"]["crf"],
                                   width=settings["video"]["width"],
                                   height=settings["video"]["height"],
                                   fps=settings["video"]["fps"],
                                   logo_opacity=settings["brand"].get("logo_opacity", 0.4)),
           attempts=2, label="compose")
    # `video` is the correct key; `narration` is the deprecated alias whose name
    # described speech length while actually gating the rendered file.
    window = settings.get("video") or settings["narration"]
    dur = compose.gate_render(final, window["min_seconds"], window["max_seconds"])
    summary["final"] = final
    summary["final_duration_s"] = round(dur, 1)
    summary["has_audio"] = compose.has_audio_stream(final)
    summary["clips"] = {k: video_map[k][1] for k in SCENE_ORDER}
    return summary


def run(entity_id, settings=None, competitor_id=None, resume=False,
        headless=True, engine=None, renderer="hyperframes", run_model_qa=True,
        prefilter_candidate=None, contract="no-site-low-rank-v1",
        places_ui_approval=None):
    """Default to the evidence-led campaign renderer; keep legacy explicit."""
    from auditreel import campaign

    entity_id = campaign.validate_entity_id(entity_id)
    settings = settings or config.load_settings()
    if renderer == "legacy":
        summary = run_legacy(
            entity_id, settings=settings, competitor_id=competitor_id,
            resume=resume, headless=headless, engine=engine,
        )
        summary["renderer"] = "legacy"
        summary["campaign_ready"] = False
        return summary
    return campaign.run(
        entity_id, settings, competitor_id=competitor_id, resume=resume,
        headless=headless, engine_force=engine, renderer=renderer,
        run_model_qa=run_model_qa, prefilter_candidate=prefilter_candidate,
        contract=contract, places_ui_approval=places_ui_approval,
    )


def _stage_cards(af, settings, out_dir, resume):
    expected = {k: os.path.join(out_dir, f"card_{k}.png") for k in CARD_SCENES}
    # Hash the card template inputs so a facts/brand change re-renders the cards.
    contexts = cards.build_card_contexts(af, settings)
    ctx_hash = _content_hash(json.dumps(contexts, sort_keys=True))
    hash_path = os.path.join(out_dir, "cards.hash")
    if resume and all(_exists(p) for p in expected.values()) \
            and _read_text(hash_path) == ctx_hash:
        return expected
    paths = cards.render_cards(af, settings, out_dir)
    with open(hash_path, "w") as fh:
        fh.write(ctx_hash)
    return paths


def _verify_facts_live(af, settings, headless):
    """Refresh the narrated review counts/rating from the live listing pages the
    recorder will show, and re-check the gap thesis against those numbers.

    Best-effort per listing (a parse miss or block keeps the stored value), but a
    gap thesis that no longer holds on live numbers halts with NotVideoReadyError
    rather than shipping a video whose claim the footage contradicts.
    """
    if not settings.get("facts", {}).get("verify_live", True):
        return af
    them, comp = {}, {}
    try:
        with recorder.browser_session(headless=headless) as session:
            them = recorder.scrape_listing_stats(session, af.maps_url, name=af.name)
            comp = recorder.scrape_listing_stats(session, af.competitor.maps_url)
    except Exception as exc:  # noqa: BLE001 - verification is best-effort
        log.info("fact verification unavailable (%s); using stored numbers", exc)
        return af

    lead_updates = {}
    if them.get("review_count"):
        lead_updates["review_count"] = them["review_count"]
    if them.get("rating") is not None:
        lead_updates["rating"] = them["rating"]
    # A stale "no website" audit is overturned only by a name-related site that
    # actually loads, so the no-site narration never contradicts the footage.
    if not af.has_website and them.get("website"):
        candidate = them["website"]
        url = candidate if candidate.startswith("http") else f"https://{candidate}"
        if _probe_website_live(url) is True:
            lead_updates["website"] = url
            log.info("live listing shows a working site (%s); dropping no-site path", url)
    comp_updates = {}
    if comp.get("review_count"):
        comp_updates["review_count"] = comp["review_count"]
    if comp.get("rating") is not None:
        comp_updates["rating"] = comp["rating"]

    new_comp = (dataclasses.replace(af.competitor, **comp_updates)
                if comp_updates else af.competitor)
    af = dataclasses.replace(af, competitor=new_comp, **lead_updates)

    min_ratio = settings.get("facts", {}).get("min_gap_ratio",
                                              facts_mod.DEFAULT_MIN_GAP_RATIO)
    if af.competitor.review_count < min_ratio * af.review_count:
        raise facts_mod.NotVideoReadyError(
            "gap thesis no longer holds after live verification: competitor "
            f"{af.competitor.review_count} vs lead {af.review_count}")
    return af


def _probe_website_live(url, timeout=8):
    """Three-state liveness: True (loads with real content), False (confirmed
    down: unreachable or 404/410), None (uncertain: timeout, blocked, 5xx, tiny
    body). Never returns False for a merely-uncertain result, so a stale audit
    can't turn an ambiguous probe into a false "your site is dead" claim."""
    import requests

    try:
        resp = requests.get(
            url, timeout=timeout, allow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                                    "Chrome/124.0 Safari/537.36"},
        )
    except requests.ConnectionError as exc:
        log.info("website unreachable (dead) %s: %s", url, exc)
        return False
    except Exception as exc:  # noqa: BLE001 - timeout/redirects/etc. => uncertain
        log.info("website probe uncertain %s: %s", url, exc)
        return None
    if resp.status_code in (404, 410):
        return False
    if resp.status_code >= 400:
        return None  # 401/403/429/5xx: blocked or flaky, not confirmed dead
    return True if len(resp.content) > 500 else None


def _facts_json(af):
    data = dataclasses.asdict(af)
    data["gap_ratio"] = round(af.gap_ratio, 2)
    data["has_website"] = af.has_website
    return data


# --- CLI -------------------------------------------------------------------

def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="auditreel-one",
                                     description="Render one audit video end-to-end.")
    parser.add_argument("entity_id")
    parser.add_argument("--competitor", help="explicit competitor entity_id")
    parser.add_argument("--resume", action="store_true",
                        help="skip stages whose artifacts already exist")
    parser.add_argument("--headful", action="store_true",
                        help="record with a visible browser (stealthier on Maps)")
    parser.add_argument("--engine", choices=["auto", "macsay", "fish_audio"],
                        default="auto")
    parser.add_argument("--renderer", choices=["hyperframes", "legacy"],
                        default="hyperframes")
    parser.add_argument("--skip-model-qa", action="store_true",
                        help="local diagnostic only; output remains blocked")
    parser.add_argument("--settings", help="path to settings.yaml")
    args = parser.parse_args(argv)

    settings = config.load_settings(args.settings)
    summary = run(
        args.entity_id, settings=settings, competitor_id=args.competitor,
        resume=args.resume, headless=not args.headful,
        engine=None if args.engine == "auto" else args.engine,
        renderer=args.renderer, run_model_qa=not args.skip_model_qa,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
