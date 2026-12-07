# @status: green — v5 orchestrator
# @issues: none
# @todo: none
#
# Subcommands rather than one run-everything entry point, because the browser
# performance is driven interactively (Claude in Chrome) and cannot be a subprocess.
# The scriptable parts sit either side of it:
#
#   preflight  - egress, screen recording, disk. Refuses before anything is captured.
#   record     - start/stop the window recorder around the performance.
#   finish     - validate, probe, gate.
#
# Every subcommand is safe to re-run and none of them delete a previous artifact.

"""bin/auditreel-v5 — preflight, record, finish."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from auditreel.capture import egress as egress_mod
from auditreel.capture import recorder
from auditreel.paths import REPO_ROOT


def _out(msg: str) -> None:
    print(msg, flush=True)


def _fail(msg: str) -> int:
    print(f"BLOCKED: {msg}", file=sys.stderr, flush=True)
    return 1


# ---------------------------------------------------------------- preflight


def cmd_preflight(args: argparse.Namespace) -> int:
    """Everything that must be true before a single Google request is made."""
    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    _out("egress")
    try:
        current = egress_mod.lookup()
        _out(f"  {current.describe()}")
        if args.order_sensitive:
            egress_mod.require_us_egress(current)
            _out("  US egress confirmed: ranking claims are permitted")
        elif not current.is_us:
            _out("  not US: this run may not make any ranking or ordering claim")
    except egress_mod.EgressBlocked as exc:
        return _fail(str(exc))

    _out("screen recording")
    try:
        bounds = recorder.chrome_window_bounds(args.window_title)
        _out(f"  Chrome window {bounds.width}x{bounds.height} at ({bounds.x}, {bounds.y})")
        recorder.tcc_preflight(bounds, run_dir / "scratch")
        _out("  capture produces real pixels")
    except recorder.RecorderError as exc:
        return _fail(str(exc))

    (run_dir / "preflight.json").write_text(json.dumps({
        # An egress record with no verification time cannot be aged out, so a stale
        # one reads as fresh forever. Stamp it here rather than leaving the caller to.
        "egress": current.to_manifest(
            args.now or datetime.now(timezone.utc).isoformat(timespec="seconds")
        ),
        "session_class": egress_mod.classify_session(
            signed_out=args.signed_out, egress=current
        ),
        "window": {"x": bounds.x, "y": bounds.y,
                   "width": bounds.width, "height": bounds.height},
    }, indent=2) + "\n")

    _out(f"\npreflight passed -> {run_dir / 'preflight.json'}")
    return 0


# ------------------------------------------------------------------- record


def cmd_record(args: argparse.Namespace) -> int:
    """Start the recorder and hold until interrupted, printing the start timestamp.

    The timestamp matters: it is one half of the timebase reconciliation, and the page
    supplies the other half when it flashes.
    """
    run_dir = Path(args.run_dir)
    out = run_dir / "recordings" / "session.mov"

    try:
        bounds = recorder.chrome_window_bounds(args.window_title)
        rec = recorder.start(out, bounds, show_clicks=not args.no_clicks)
    except recorder.RecorderError as exc:
        return _fail(str(exc))

    _out(f"recording -> {out}")
    _out(f"started_at_ms={rec.started_at_ms:.0f}")
    _out("perform the audit now; press Ctrl-C here when finished")

    try:
        rec._proc.wait()
    except KeyboardInterrupt:
        # The expected way this ends. Say so, then fall through to the clean stop
        # below: SIGINT to screencapture is what finalises the container, and killing
        # it instead leaves a file ffprobe cannot read.
        _out("\ninterrupt received; finalising the recording")

    try:
        recorder.stop(rec)
    except recorder.RecorderError as exc:
        return _fail(str(exc))

    info = recorder.probe(out)
    _out(f"{info['duration_s']:.2f}s at {info['fps']:.2f}fps, "
         f"{info['width']}x{info['height']}")
    return 0


# ------------------------------------------------------------------- finish


def cmd_build(args: argparse.Namespace) -> int:
    """capture.json + voice artifacts -> a validated video-manifest.json."""
    from auditreel.build_run import RunBuildError, build

    run_dir = Path(args.run_dir)
    try:
        manifest = build(run_dir)
    except Exception as exc:  # narrow types all inherit from these two in practice
        if isinstance(exc, (RunBuildError, FileNotFoundError, KeyError)):
            return _fail(f"{type(exc).__name__}: {exc}")
        raise

    _out(f"manifest -> {run_dir / 'video-manifest.json'}")
    _out(f"  {len(manifest['beats'])} beats, {len(manifest['cues'])} cues, "
         f"{len(manifest['captions'])} captions, "
         f"{manifest['output']['duration_s']:.2f}s")
    _out(f"  narration: {len(manifest['narration']['sentences'])} sentences, "
         f"all evidence-bound")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """Lint, render through Remotion, then master to the SOP's delivery loudness."""
    import subprocess

    from auditreel.finish import mix

    run_dir = Path(args.run_dir).resolve()
    manifest_path = run_dir / "video-manifest.json"
    if not manifest_path.exists():
        return _fail(f"no manifest at {manifest_path}")

    repo = REPO_ROOT
    mask = str(json.loads(manifest_path.read_text())
               .get("capture", {}).get("masked_chrome_css_px", args.chrome_mask))

    # Remotion writes whatever level the voice take happened to be at. Mastering it
    # here, into a separate file, keeps the gate honest: `finish` measures a delivery
    # it did not produce, rather than measuring and fixing in the same breath.
    raw = run_dir / "final.raw.mp4"
    proc = subprocess.run(
        ["node", str(repo / "renderer" / "scripts" / "render.ts"),
         str(manifest_path), str(raw), "--chrome-mask", mask],
        cwd=repo / "renderer",
    )
    if proc.returncode != 0:
        return _fail("Remotion render failed; see the output above")

    try:
        loudness = mix.normalise(raw, run_dir / "final.mp4")
    except mix.MixError as exc:
        return _fail(f"mastering failed: {exc}")

    _out(f"rendered -> {run_dir / 'final.mp4'}")
    _out(f"  mastered to {loudness.integrated_lufs:.2f} LUFS, "
         f"peak {loudness.true_peak_db:.2f} dBTP (unmastered render kept at {raw.name})")
    return 0


def cmd_finish(args: argparse.Namespace) -> int:
    """Validate and gate an assembled manifest and its render."""
    from auditreel.finish import asr_gate, mix
    from auditreel.manifest_schema import validate
    from auditreel.qa_v5 import run_all
    from auditreel.qa_v5 import write as write_qa

    run_dir = Path(args.run_dir)
    manifest_path = run_dir / "video-manifest.json"
    if not manifest_path.exists():
        return _fail(f"no manifest at {manifest_path}")

    manifest = json.loads(manifest_path.read_text())

    _out("manifest")
    result = validate(manifest)
    if not result.ok:
        for err in result.errors[:8]:
            _out(f"  {err}")
        return _fail(f"{len(result.errors)} manifest violation(s)")
    _out(f"  valid: {len(manifest['beats'])} beats, {len(manifest['cues'])} cues")

    final = run_dir / "final.mp4"
    probe = black = loudness = clipping = None
    if final.exists():
        _out("render")
        probe = mix.probe(final)
        _out(f"  {probe['width']}x{probe['height']} {probe['fps']:.2f}fps "
             f"{probe['duration_s']:.2f}s {probe['video_codec']}+{probe['audio_codec']}")
        black = mix.find_black_frames(final, probe["duration_s"])
        loudness = mix.measure_loudness(final)
        clipping = mix.has_clipping(final)
        _out(f"  {loudness.integrated_lufs:.2f} LUFS, "
             f"peak {loudness.true_peak_db:.2f} dBTP, clipping={clipping}")

        mix.poster(final, run_dir / "poster.jpg", probe["duration_s"] * 0.3)
        mix.contact_sheet(final, run_dir / "contact-sheet.jpg", probe["duration_s"])
        _out("  poster and contact sheet written")
    else:
        _out("render\n  no final.mp4 yet")

    # The ASR gate reads the narration stem, not the final mix: measuring the mix means
    # measuring the music bed too, and a quiet bed would inflate the error rate on a
    # perfectly good take.
    asr = None
    stem = run_dir / (manifest["audio"].get("narration_stem") or "narration-stem.wav")
    if stem.exists():
        _out("speech")
        script = " ".join(s["text"] for s in manifest["narration"]["sentences"])
        proper_nouns = [
            manifest["business"]["name"],
            manifest["competitor"]["name"],
            manifest["business"]["city"],
        ]
        try:
            asr = asr_gate.verify(stem, script, proper_nouns)
            _out(f"  WER {asr.wer:.1%}, numbers "
                 f"{'exact' if not asr.missing_numbers else asr.missing_numbers}, "
                 f"names {'matched' if not asr.mismatched_names else asr.mismatched_names}")
        except asr_gate.ASRUnavailable as exc:
            _out(f"  unavailable: {exc}")
    else:
        _out(f"speech\n  no narration stem at {stem}")

    report = run_all(
        manifest, probe=probe, black_frames=black,
        loudness=loudness, clipping=clipping, asr=asr,
    )
    path = write_qa(report, run_dir / "qa-report.json", human_approved=False)

    _out(f"\nQA {sum(1 for c in report.checks if c.status == 'PASS')}"
         f"/{len(report.checks)} -> {path}")
    for check in report.blocking_failures:
        _out(f"  FAIL {check.check}: {check.detail}")

    if report.blocking_failures:
        return _fail(f"{len(report.blocking_failures)} blocking failure(s)")

    _out("\nall automated gates pass. CAMPAIGN_READY stays false until a human "
         "watches it with sound and says so.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="auditreel-v5", description=__doc__)
    parser.add_argument("--run-dir", required=True)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("preflight", help="egress and screen-recording checks")
    p.add_argument("--window-title", default="")
    p.add_argument("--signed-out", action="store_true", default=True)
    p.add_argument("--order-sensitive", action="store_true", default=True,
                   help="the reel will make a ranking or ordering claim")
    p.add_argument("--now", default="",
                   help="override the verification timestamp; defaults to now, UTC")
    p.set_defaults(func=cmd_preflight)

    p = sub.add_parser("record", help="record the Chrome window")
    p.add_argument("--window-title", default="")
    p.add_argument("--no-clicks", action="store_true")
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("build", help="capture.json -> video-manifest.json")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("render", help="lint and render through Remotion")
    p.add_argument("--chrome-mask", default="0")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("finish", help="validate, probe and gate the render")
    p.set_defaults(func=cmd_finish)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
