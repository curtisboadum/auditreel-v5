"""Evidence-led campaign pipeline. No external sending or publication."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import shutil
import subprocess
from contextlib import ExitStack
from pathlib import Path

from auditreel import capture_browser, browser_performance, compose, contracts, costs, facts, hyperframes_renderer, issues, manifest, maps_first, places_ui, preflight, qa, recorder, stage_chain, tts
from auditreel.evidence import qualify_hero_prospect
from auditreel.performance_trace import PerformanceTrace, validate_trace


def validate_entity_id(entity_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", entity_id):
        raise ValueError("entity_id must be a safe database identifier")
    return entity_id


def readiness_findings(*, renderer: str, engine_name: str, duration: float,
                       alignment_approx: bool, claim_errors: list[str],
                       manifest_errors: list[str], audio: dict,
                       evidence_source: str = "live",
                       browser_visible_percent: float = 100.0,
                       audio_retimed: bool = False) -> list[dict]:
    findings = []
    if renderer != "hyperframes":
        findings.append({"severity": "critical", "message": "legacy renderer is not campaign-ready"})
    if evidence_source != "live":
        findings.append({
            "severity": "critical",
            "message": "replayed evidence is for local preview only; campaign release requires fresh capture",
        })
    if engine_name != "fish_audio" or alignment_approx:
        findings.append({
            "severity": "critical",
            "message": "campaign narration requires Fish Audio exact word timestamps",
        })
    if not 50 <= duration <= 58:
        findings.append({
            "severity": "critical",
            "message": f"duration {duration:.1f}s is outside the 50-58s campaign range",
        })
    if audio_retimed:
        findings.append({"severity": "critical", "message": "post-generated audio retiming is forbidden"})
    if browser_visible_percent < 70:
        findings.append({
            "severity": "critical",
            "message": f"browser visibility is {browser_visible_percent:.1f}%, below 70%",
        })
    findings.extend({"severity": "critical", "message": error} for error in claim_errors)
    findings.extend({"severity": "critical", "message": error} for error in manifest_errors)
    loudness = audio.get("integrated_lufs")
    peak = audio.get("true_peak_dbtp")
    if loudness is None or not -17 <= loudness <= -15:
        findings.append({"severity": "critical", "message": f"audio loudness is {loudness} LUFS"})
    if peak is None or peak > -1.2:
        findings.append({"severity": "critical", "message": f"audio true peak is {peak} dBTP"})
    return findings


def _write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True))


def verify_reference_baseline(path: str | Path, expected_sha256: str) -> str:
    """Protect the user-approved iCloud reference from silent replacement."""
    source = Path(path)
    if not source.is_file():
        raise RuntimeError(f"reference baseline is missing: {source}")
    observed = hashlib.sha256(source.read_bytes()).hexdigest()
    if observed != expected_sha256:
        raise RuntimeError("reference baseline hash changed")
    return observed


def _poster(video_path: Path, poster_path: Path) -> None:
    process = subprocess.run([
        "ffmpeg", "-y", "-ss", "3", "-i", str(video_path),
        "-frames:v", "1", "-q:v", "2", str(poster_path),
    ], capture_output=True, text=True, timeout=120)
    if process.returncode != 0:
        raise RuntimeError("poster extraction failed: " + process.stderr[-1200:])


def animated_thumbnail(video_path: str | Path, output_path: str | Path, *,
                       runner=subprocess.run) -> Path:
    output = Path(output_path)
    process = runner([
        "ffmpeg", "-y", "-ss", "1", "-t", "6", "-i", str(video_path),
        "-vf", "fps=8,scale=720:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse",
        "-loop", "0", str(output),
    ], capture_output=True, text=True, timeout=300)
    if process.returncode != 0:
        raise RuntimeError("animated thumbnail failed: " + process.stderr[-1200:])
    return output


def campaign_voice_cost(text: str, model: str) -> float:
    if model == "s2.1-pro-free":
        return 0.0
    return 3 * len(text.encode("utf-8")) / 1_000_000 * 15.0


def _voice_metadata(engine, engine_name: str) -> dict:
    return {
        "engine": engine_name,
        "name": getattr(engine, "voice_name", None),
        "voice_id": getattr(engine, "voice_id", None),
        "model": getattr(engine, "model", None),
        "temperature": getattr(engine, "temperature", None),
        "top_p": getattr(engine, "top_p", None),
        "stability": getattr(engine, "stability", None),
        "similarity": getattr(engine, "similarity_boost", None),
        "style": getattr(engine, "style", None),
        "speed": getattr(engine, "speed", None),
        "latency": getattr(engine, "latency", None),
        "condition_on_previous_chunks": getattr(engine, "condition_on_previous_chunks", None),
        "timestamp_source": "fish_word_segments" if engine_name == "fish_audio" else "approximate",
    }


def generate_campaign_voice_takes(engine, beat_texts: dict[str, str], out_dir: str | Path,
                                  *, max_chars: int = 1800,
                                  synthesizer=tts.synthesize_master_voiceover):
    """Generate and score all approved full-context Fish cadence profiles."""
    root = Path(out_dir) / "voice-takes"
    root.mkdir(parents=True, exist_ok=True)
    full_text = "\n\n".join(beat_texts.values())
    candidates: list[dict] = []
    generated = {}
    for spec in tts.campaign_voice_take_specs():
        take_engine = engine.for_take(spec)
        output = root / f"take-{spec.take_id}.{take_engine.ext}"
        master = synthesizer(
            take_engine, beat_texts, str(output), str(root / f"take-{spec.take_id}-parts"),
            max_chars=max_chars,
        )
        aligned_text = "".join(master.alignment.get("characters") or ())
        metrics = tts.cadence_metrics(aligned_text, master.alignment)
        item = {
            **spec.to_dict(),
            **metrics,
            "duration_seconds": master.duration,
            "path": str(output),
        }
        candidates.append(item)
        generated[spec.take_id] = (master, take_engine)
    selected = tts.select_best_voice_take(candidates)
    master, selected_engine = generated[selected["take_id"]]
    return master, selected_engine, {
        "selected_take_id": selected["take_id"],
        "takes": candidates,
        "selection_policy": "native timestamps; 50-58s; 155-165 WPM; varied 250-650ms pauses; no >1.4s silence",
    }


def run(entity_id: str, settings: dict, *, competitor_id: str | None = None,
        resume: bool = False, headless: bool = True, engine_force: str | None = None,
        renderer: str = "hyperframes", run_model_qa: bool = True,
        evidence_payload: str | None = None, repair_passes: int = 0,
        prefilter_candidate: dict | None = None,
        contract: str = "no-site-low-rank-v1",
        places_ui_approval: dict | None = None) -> dict:
    with ExitStack() as live_stack:
        return _run(
            entity_id, settings, competitor_id=competitor_id, resume=resume,
            headless=headless, engine_force=engine_force, renderer=renderer,
            run_model_qa=run_model_qa, evidence_payload=evidence_payload,
            repair_passes=repair_passes, prefilter_candidate=prefilter_candidate,
            contract=contract, places_ui_approval=places_ui_approval,
            live_stack=live_stack,
        )


def _run(entity_id: str, settings: dict, *, competitor_id: str | None = None,
         resume: bool = False, headless: bool = True, engine_force: str | None = None,
         renderer: str = "hyperframes", run_model_qa: bool = True,
         evidence_payload: str | None = None, repair_passes: int = 0,
         prefilter_candidate: dict | None = None,
         contract: str = "no-site-low-rank-v1",
         places_ui_approval: dict | None = None,
         live_stack: ExitStack) -> dict:
    """Render one local pilot and leave it blocked unless every release gate passes."""
    entity_id = validate_entity_id(entity_id)
    if contract not in {"no-site-low-rank-v1", maps_first.CONTRACT, places_ui.CONTRACT}:
        raise ValueError(f"unknown campaign contract: {contract}")
    if contract == places_ui.CONTRACT:
        if (not places_ui_approval
                or places_ui_approval.get("schema") != places_ui.APPROVAL_SCHEMA):
            raise places_ui.PlacesUIBlocked(
                "validated written Google approval must be supplied before Places UI capture",
                reason_code="google_terms_approval_missing",
            )
    if not 0 <= repair_passes <= 2:
        raise ValueError("repair_passes must be between zero and two")
    out_dir = Path(settings["paths"]["out_dir"]) / entity_id
    ui_settings = settings.get("google_places_ui", {})
    browser_config = capture_browser.config_from_settings(
        settings,
        (capture_browser.PLACES_UI_LANE
         if contract == places_ui.CONTRACT
         else capture_browser.CONSUMER_MAPS_LANE),
    )
    browser_profile = str(browser_config.profile_dir)
    browser_options = browser_config.session_kwargs()
    baseline = settings.get("reference_baseline") or {}
    baseline_hash = verify_reference_baseline(
        baseline["path"], baseline["sha256"]
    ) if baseline else None
    lead = facts.load_capture_facts(settings["paths"]["leads_db"], entity_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not prefilter_candidate and not evidence_payload:
        raise RuntimeError(
            "campaign generation requires a fresh official Places prefilter candidate"
        )
    live_session = None
    browser_runtime = None
    places_ui_origin = None
    if evidence_payload:
        payload = json.loads(Path(evidence_payload).read_text())
        evidence = preflight.build_evidence_bundle(payload, lead.name)
        evidence_source = "replay"
        capture_mode = "preview_replay"
    elif resume and (out_dir / "capture" / "capture-payload.json").is_file():
        payload = json.loads((out_dir / "capture" / "capture-payload.json").read_text())
        evidence = preflight.build_evidence_bundle(payload, lead.name, max_age_hours=2)
        evidence_source = "live"
        capture_mode = "resumed_live_capture"
    else:
        record_dir = out_dir / "browser-recording"
        live_stack.callback(shutil.rmtree, record_dir, ignore_errors=True)
        if contract == places_ui.CONTRACT:
            ui_key = places_ui.resolve_ui_key()
            if not ui_key:
                raise places_ui.PlacesUIBlocked(
                    "GOOGLE_PLACES_UI_API_KEY is required for official UI capture",
                    reason_code="places_ui_key_missing",
                )
            health_path = ui_settings.get(
                "health_report",
                str(Path(settings["paths"]["state_dir"]) / "places-ui-health.json"),
            )
            places_ui.require_passing_health(
                health_path, query=str(prefilter_candidate.get("query") or ""),
                target_place_id=str(prefilter_candidate.get("place_id") or ""),
            )
            places_ui_origin = live_stack.enter_context(places_ui.serve_places_ui(ui_key))
        live_session = live_stack.enter_context(recorder.browser_session(
            headless=headless, user_data_dir=browser_profile,
            record_video_dir=record_dir,
            record_video_size={"width": 1920, "height": 1080},
            **browser_options,
        ))
        browser_runtime = live_session.runtime.to_dict()
        if contract == places_ui.CONTRACT:
            evidence = places_ui.capture_live_evidence(
                lead, out_dir / "capture", prefilter_candidate=prefilter_candidate,
                session=live_session, origin=places_ui_origin,
                approval=places_ui_approval,
                ttl_hours=int(ui_settings.get("evidence_ttl_hours", 24)),
            )
        else:
            evidence = preflight.capture_live_evidence(
                lead, str(out_dir / "capture"), headless=headless,
                user_data_dir=browser_profile,
                prefilter_candidate=prefilter_candidate,
                browser_options=browser_options,
                session=live_session,
                capture_entrypoint=(
                    maps_first.CAPTURE_ENTRYPOINT
                    if contract == maps_first.CONTRACT
                    else maps_first.LEGACY_CAPTURE_ENTRYPOINT
                ),
            )
        evidence_source = "live"
        capture_mode = (
            "fresh_places_ui_capture" if contract == places_ui.CONTRACT
            else "fresh_maps_direct_capture" if contract == maps_first.CONTRACT
            else "fresh_live_capture"
        )
    source_artifact = out_dir / "source-google.json"
    _write_json(source_artifact, {
        "schema": "auditreel.source-google-selection/v1",
        "rank_authority": ("standardized_google_places_relevance"
                           if contract == places_ui.CONTRACT
                           else "fresh_signed_out_browser_only"),
        "contract": contract,
        "evidence_authority": evidence.authority.value,
        "capture_entrypoint": evidence.capture_entrypoint,
        "candidate": prefilter_candidate,
    })
    candidate = contracts.AuditCandidate(
        entity_id=entity_id,
        name=evidence.target.name,
        place_id=str(evidence.target.place_id or ""),
        query=evidence.query,
        city=lead.city,
        state_code=lead.state,
        state_name=str((prefilter_candidate or {}).get("state_name") or lead.state),
        county_name=(prefilter_candidate or {}).get("county_name"),
        phone=evidence.target.phone,
        formatted_address=str(evidence.target.address or ""),
        profile_url=evidence.target.profile_url,
        target_rank=evidence.target_rank,
        above_fold_count=evidence.above_fold_count,
        rating=float(evidence.target.rating or 0),
        review_count=int(evidence.target.review_count or 0),
        competitor_name=evidence.competitor.name,
        competitor_rank=evidence.competitor.rank,
        competitor_review_count=int(evidence.competitor.review_count or 0),
        competitor_sponsored=evidence.competitor.sponsored,
        website_state=evidence.target.website_state,
        decision_maker_source=lead.source_url,
        decision_maker_role=evidence.decision_maker.role,
        contract=contract,
        evidence_authority=evidence.authority.value,
        capture_entrypoint=evidence.capture_entrypoint,
    )
    candidate_path = out_dir / "audit-candidate.json"
    _write_json(candidate_path, candidate.to_dict())
    candidate_decision = contracts.qualify_candidate(candidate)
    chain = stage_chain.AuditReelChain(
        out_dir / "stage-chain.json", contract=contract,
        evidence_authority=evidence.authority.value,
        capture_entrypoint=evidence.capture_entrypoint,
    )
    chain.record("source-google", None, source_artifact, "passed")
    chain.record(
        "qualify-lead", source_artifact, candidate_path,
        "passed" if candidate_decision.eligible else "blocked",
        reasons=list(candidate_decision.reasons),
    )
    if not candidate_decision.eligible:
        raise facts.NotVideoReadyError(
            "candidate failed contract qualification: "
            + ", ".join(candidate_decision.reasons)
        )
    evidence_path = out_dir / "evidence.json"
    evidence.write(evidence_path)
    chain.record("capture-evidence", candidate_path, evidence_path, "passed")
    if evidence.target_rank <= evidence.above_fold_count:
        raise facts.NotVideoReadyError(
            f"target rank {evidence.target_rank} is already above fold; no visibility pain to prove"
        )
    qualification = qualify_hero_prospect(evidence)
    _write_json(out_dir / "hero-qualification.json", dataclasses.asdict(qualification))
    if not qualification.eligible:
        raise facts.NotVideoReadyError(
            "hero prospect failed qualification: " + ", ".join(qualification.reasons)
        )
    selected_issues = issues.select_issues(evidence)
    narrative = issues.build_customer_narrative(
        evidence, selected_issues, settings["brand"]["cta_url"], contract=contract,
    )
    claim_errors = issues.validate_claims(narrative, evidence)
    _write_json(out_dir / "issues.json", [item.to_dict() for item in selected_issues])
    _write_json(out_dir / "script.json", [beat.to_dict() for beat in narrative])
    (out_dir / "transcript.txt").write_text("\n\n".join(
        f"[{beat.key}]\n{beat.spoken_text}" for beat in narrative
    ))
    chain.record("direct-script", evidence_path, out_dir / "script.json", "passed")

    from auditreel import pipeline  # lazy import avoids the CLI wrapper cycle
    voice_engine, engine_name = pipeline.select_engine(settings, force=engine_force)
    if engine_name != "fish_audio":
        raise RuntimeError("campaign generation blocks unless the approved Fish voice is available")
    beat_texts = {beat.key: beat.spoken_text for beat in narrative}
    ledger = costs.CostLedger.open(
        ledger_script=settings["paths"].get("cost_ledger"),
        state_dir=settings["paths"]["state_dir"],
    )
    if engine_name == "fish_audio":
        estimate = campaign_voice_cost(" ".join(beat_texts.values()), voice_engine.model)
        ledger.check(estimate)
    if engine_name == "fish_audio":
        master, voice_engine, take_report = generate_campaign_voice_takes(
            voice_engine, beat_texts, out_dir,
            max_chars=settings["tts"].get("section_max_chars", 1800),
        )
        canonical_voice = out_dir / "voiceover.opus"
        shutil.copy2(master.path, canonical_voice)
        master = dataclasses.replace(master, path=str(canonical_voice))
    else:
        master = tts.synthesize_master_voiceover(
            voice_engine, beat_texts, str(out_dir / f"voiceover.{voice_engine.ext}"),
            str(out_dir / "voice-parts"),
            max_chars=settings["tts"].get("section_max_chars", 800),
        )
        take_report = {"selected_take_id": None, "takes": []}
    if engine_name == "fish_audio":
        ledger.record(
            "auditreel", voice_engine.model,
            3 * sum(len(value) for value in beat_texts.values()), 0, estimate,
        )
    voice = _voice_metadata(voice_engine, engine_name)
    voice["sections"] = master.sections
    voice["take_id"] = take_report["selected_take_id"]
    voice["takes"] = take_report["takes"]
    selected_take = next((item for item in take_report["takes"]
                          if item["take_id"] == take_report["selected_take_id"]), {})
    voice["timestamp_complete"] = bool(selected_take.get("timestamp_complete"))
    voice["cadence_metrics"] = {
        key: selected_take.get(key) for key in (
            "duration_seconds", "words_per_minute", "sentence_pause_ms",
            "pause_variability_ms", "max_silence_ms",
        )
    }
    _write_json(out_dir / "voice-metadata.json", voice)
    chain.record(
        "generate-fish-voice", out_dir / "script.json", out_dir / "voiceover.opus", "passed"
    )
    video_manifest = manifest.build_video_manifest(
        evidence, narrative, master.beat_alignments, voice, template_version=contract,
    )
    manifest_errors = manifest.validate_manifest(video_manifest)
    _write_json(out_dir / "video-manifest.json", video_manifest.to_dict())

    if renderer == "legacy":
        raise RuntimeError(
            "legacy renderer is available only through pipeline.run_legacy and cannot be campaign-ready"
        )
    browser_video = None
    if evidence_source == "live":
        if live_session is None:
            if contract == places_ui.CONTRACT:
                raise places_ui.PlacesUIBlocked(
                    "Places UI release requires fresh capture and performance in one session",
                    reason_code="places_ui_shared_session_required",
                )
            record_dir = out_dir / "browser-recording"
            live_stack.callback(shutil.rmtree, record_dir, ignore_errors=True)
            live_session = live_stack.enter_context(recorder.browser_session(
                headless=headless, user_data_dir=browser_profile,
                record_video_dir=record_dir,
                record_video_size={"width": 1920, "height": 1080},
                **browser_options,
            ))
            browser_runtime = live_session.runtime.to_dict()
        trace_path = out_dir / "performance-trace.json"
        if contract == places_ui.CONTRACT:
            browser_video = places_ui.record_browser_performance(
                evidence, video_manifest, out_dir / "browser-performance.mp4",
                trace_path=trace_path, origin=places_ui_origin, session=live_session,
            )
        else:
            browser_video = browser_performance.record_browser_performance(
                evidence, video_manifest, out_dir / "browser-performance.mp4", headless=headless,
                trace_path=trace_path,
                user_data_dir=browser_profile, browser_options=browser_options,
                session=live_session,
                capture_entrypoint=evidence.capture_entrypoint,
            )
        # Close Patchright as soon as fresh performance capture is complete. The
        # remaining edit and QA stages operate only on local artifacts.
        live_stack.close()
        live_session = None
        performance_trace = PerformanceTrace.from_dict(json.loads(trace_path.read_text()))
        if performance_trace.capture_entrypoint != evidence.capture_entrypoint:
            raise RuntimeError("performance trace capture entrypoint drifted from evidence")
        trace_errors = validate_trace(performance_trace, video_manifest.actions)
        video_manifest = dataclasses.replace(
            video_manifest,
            actions=manifest.bind_performance_trace(video_manifest.actions, performance_trace),
        )
        manifest_errors = trace_errors + manifest.validate_manifest(
            video_manifest, require_runtime_trace=True
        )
        _write_json(out_dir / "video-manifest.json", video_manifest.to_dict())
        chain.record(
            "perform-browser-audit", out_dir / "voiceover.opus",
            out_dir / "performance-trace.json", "passed",
        )
    render_project = hyperframes_renderer.stage_project(
        out_dir / "hyperframes", evidence, video_manifest, master.path, browser_video
    )
    final_path = out_dir / "final.mp4"
    render_logs = hyperframes_renderer.render(render_project, final_path)
    _write_json(out_dir / "hyperframes-report.json", render_logs)
    normalized_path = out_dir / "final-normalized.mp4"
    qa.normalize_audio(str(final_path), str(normalized_path))
    normalized_path.replace(final_path)
    chain.record(
        "edit-video", out_dir / "performance-trace.json", final_path, "passed"
    )
    _poster(final_path, out_dir / "poster.jpg")
    animated_thumbnail(final_path, out_dir / "preview.gif")
    mobile_path = out_dir / "mobile-preview.mp4"
    qa.mobile_preview(str(final_path), str(mobile_path))

    duration = compose.ffprobe_duration(str(final_path))
    audio_metrics = qa.measure_audio(str(final_path))
    first_test_beat = next((beat for beat in video_manifest.beats
                            if beat.key == "first_test"), None)
    editorial_seconds = (
        (first_test_beat.end_seconds - first_test_beat.start_seconds)
        if first_test_beat else 0
    ) + 4
    browser_visible_percent = round(
        100 * max(0, duration - editorial_seconds) / max(duration, 1), 1
    )
    deterministic = readiness_findings(
        renderer=renderer,
        engine_name=engine_name,
        duration=duration,
        alignment_approx=bool(master.alignment.get("approx")),
        claim_errors=claim_errors,
        manifest_errors=manifest_errors,
        audio=audio_metrics,
        evidence_source=evidence_source,
        browser_visible_percent=browser_visible_percent,
    )
    if (out_dir / "performance-trace.json").is_file():
        deterministic.extend(qa.overlay_alignment_findings(
            video_manifest.to_dict(),
            json.loads((out_dir / "performance-trace.json").read_text()),
            tolerance_px=12,
        ))
    deterministic.extend(qa.detect_black_frames(str(final_path)))
    deterministic.extend(qa.detect_static_spans(
        str(final_path), duration_seconds=duration, final_cta_seconds=4,
    ))
    frames = qa.extract_frames(str(final_path), str(out_dir / "qa-frames"), count=12)
    boundary_frames = qa.extract_caption_boundary_frames(
        str(final_path), video_manifest.to_dict(), str(out_dir / "caption-boundary-frames")
    )
    caption_ocr = qa.ocr_caption_boundary_frames(
        boundary_frames, video_manifest.to_dict()
    )
    deterministic.extend(qa.caption_ocr_findings(
        video_manifest.to_dict(), caption_ocr, fixed_y_tolerance_px=12
    ))
    asr_report, asr_findings = qa.run_asr_comparison(
        str(final_path), str(out_dir / "transcript.txt"), str(out_dir / "asr")
    )
    deterministic.extend(asr_findings)
    action_frames = qa.extract_action_triplet_frames(
        str(final_path), video_manifest.to_dict(), str(out_dir / "action-triplet-frames")
    )
    mobile_frames = qa.extract_frames(
        str(mobile_path), str(out_dir / "mobile-preview-frames"), count=6
    )
    contact_sheet = qa.make_contact_sheet(frames, str(out_dir / "contact-sheet.jpg"))
    mobile_contact_sheet = qa.make_contact_sheet(
        mobile_frames, str(out_dir / "mobile-preview-contact-sheet.jpg")
    )
    boundary_contact_sheet = qa.make_contact_sheet(
        boundary_frames[:12], str(out_dir / "caption-boundary-contact-sheet.jpg")
    )
    metrics = {
        "duration_seconds": duration,
        "audio": audio_metrics,
        "claim_count": sum(len(beat.sentences) for beat in narrative),
        "claim_errors": claim_errors,
        "manifest_errors": manifest_errors,
        "cta": video_manifest.cta,
        "evidence_source": evidence_source,
        "capture_mode": capture_mode,
        "capture_entrypoint": evidence.capture_entrypoint,
        "capture_browser": browser_runtime,
        "caption_boundary_frame_count": len(boundary_frames),
        "caption_ocr_observations": caption_ocr,
        "asr": asr_report,
        "action_triplet_frame_count": len(action_frames),
        "mobile_preview_frame_count": len(mobile_frames),
        "browser_visible_percent": browser_visible_percent,
        "voice_take": voice.get("take_id"),
        "voice_cadence": voice.get("cadence_metrics"),
        "reference_baseline_sha256": baseline_hash,
    }
    _write_json(out_dir / "qa-metrics.json", metrics)
    if run_model_qa:
        try:
            model_report = qa.run_independent_qa(
                str(out_dir),
                [mobile_contact_sheet, *action_frames, *boundary_frames, *frames],
                contact_sheet,
            )
        except Exception as exc:  # model failure is a release blocker, not a missing report
            model_report = {
                "scores": {},
                "findings": [{
                    "severity": "critical",
                    "message": "independent gpt-5.6-sol QA did not complete",
                    "evidence": str(exc),
                }],
                "summary": "Blocked because independent QA failed.",
            }
    else:
        model_report = {
            "scores": {},
            "findings": [{"severity": "critical", "message": "independent QA skipped",
                          "evidence": "run_model_qa=false"}],
            "summary": "Blocked pending independent QA.",
        }
    try:
        fable_report = qa.run_fable_qa(str(out_dir))
    except Exception as exc:
        fable_report = {
            "scores": {},
            "findings": [{
                "severity": "critical",
                "message": "Fable QA did not complete",
                "evidence": str(exc),
            }],
            "summary": "Blocked pending authenticated Fable QA.",
        }
    sentence_count = sum(len(beat.sentences) for beat in narrative)
    provenance_percent = round(100 * (sentence_count - len(claim_errors)) / max(sentence_count, 1))
    report = {
        "schema": "auditreel.qa-report/v4",
        "contract": contract,
        "evidence_authority": evidence.authority.value,
        "capture_entrypoint": evidence.capture_entrypoint,
        "claim_provenance_percent": provenance_percent,
        "deterministic_findings": deterministic,
        "model": model_report,
        "fable": fable_report,
        "human_approved": False,
        "human_audio_listen_required": True,
        "caption_boundary_frames": boundary_frames,
        "caption_boundary_contact_sheet": boundary_contact_sheet,
        "repair_passes": repair_passes,
        "repair_history": [],
        "artifact_hashes": {
            "evidence": hashlib.sha256((out_dir / "evidence.json").read_bytes()).hexdigest(),
            "manifest": hashlib.sha256((out_dir / "video-manifest.json").read_bytes()).hexdigest(),
            "video": hashlib.sha256(final_path.read_bytes()).hexdigest(),
        },
        "max_repair_passes": min(2, int(settings["qa"].get("max_repair_passes", 2))),
        "no_progress_hash": hashlib.sha256(
            json.dumps(video_manifest.to_dict(), sort_keys=True).encode()
        ).hexdigest(),
    }
    report["verdict"] = qa.release_verdict(report)
    _write_json(out_dir / "qa-report.json", report)
    chain.record(
        "release-qa", final_path, out_dir / "qa-report.json",
        "human_review_required" if report["verdict"] != "pass" else "passed",
        reasons=[item.get("message", "") for item in deterministic],
    )
    return {
        "entity_id": entity_id,
        "out_dir": str(out_dir),
        "final": str(final_path),
        "poster": str(out_dir / "poster.jpg"),
        "preview_gif": str(out_dir / "preview.gif"),
        "mobile_preview": str(out_dir / "mobile-preview.mp4"),
        "evidence": str(out_dir / "evidence.json"),
        "manifest": str(out_dir / "video-manifest.json"),
        "qa_report": str(out_dir / "qa-report.json"),
        "outreach_enabled": False,
        "target_rank": evidence.target_rank,
        "competitor": evidence.competitor.name,
        "voice": voice.get("name"),
        "campaign_ready": report["verdict"] == "pass",
        "capture_mode": capture_mode,
        "capture_entrypoint": evidence.capture_entrypoint,
        "capture_browser": browser_runtime,
    }
