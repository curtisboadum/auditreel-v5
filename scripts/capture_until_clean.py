# @status: green — bounded retry around the live capture
# @issues: none
# @todo: none
#
# The capture is the generator; it does not grade itself. `take.verify` decides
# whether a recording can carry cues by decoding it, and only a verified take ends
# the loop. Four earlier takes exited 0 and were unusable, which is precisely the
# failure a self-certifying loop would have missed.
#
# The hard-stop triad (brain rule 18):
#   ceiling          MAX_ATTEMPTS, and a persistent ledger so restarts cannot reset it
#   no-progress      two identical failure signatures in a row ends the run
#   out-of-band cap  MAX_SEARCHES_PER_DAY across every invocation, on disk
#
# A CAPTCHA is NOT a retry trigger. It is an immediate, permanent stop: retrying it
# is working around a block Google put there deliberately. Nothing external is
# written at any point; a verified take still stops for a human.

"""Retry the live capture until one take verifies, or stop for a reason worth naming."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditreel.capture import take

REPO = Path(__file__).resolve().parents[1]

MAX_ATTEMPTS = 3               # ceiling, per invocation
MAX_SEARCHES_PER_DAY = 12      # out-of-band cap, across all invocations
COOLDOWN_S = 900               # 15 minutes, matching the v4 traffic policy

CAPTCHA_EXIT = 3


def now() -> datetime:
    return datetime.now(timezone.utc)


def ledger_path(run_dir: Path) -> Path:
    return run_dir / "capture-attempts.json"


def load_ledger(run_dir: Path) -> dict:
    path = ledger_path(run_dir)
    if path.exists():
        return json.loads(path.read_text())
    return {"attempts": []}


def record_attempt(run_dir: Path, outcome: str, detail: str = "") -> dict:
    ledger = load_ledger(run_dir)
    ledger["attempts"].append(
        {"at": now().isoformat(), "outcome": outcome, "detail": detail[:300]})
    path = ledger_path(run_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ledger, indent=2) + "\n")
    return ledger


def searches_today(ledger: dict) -> int:
    today = now().date().isoformat()
    return sum(1 for a in ledger["attempts"] if a["at"][:10] == today)


def log(msg: str) -> None:
    print(f"[loop] {msg}", flush=True)


def run_capture(run_dir: Path) -> int:
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "capture_reel.py"),
         "--run-dir", str(run_dir)],
        cwd=str(REPO),
    )
    return proc.returncode


def attempt(run_dir: Path) -> tuple[str, str]:
    """One capture plus its independent verification. Returns (outcome, detail)."""
    code = run_capture(run_dir)
    if code == CAPTCHA_EXIT:
        return "captcha", "Google served a challenge"
    if code != 0:
        return "capture_failed", f"capture exited {code}"

    checkpoint = json.loads((run_dir / "checkpoint-final-session.json").read_text())
    head, tail = checkpoint.get("head_flash_event_ms"), checkpoint.get("tail_flash_event_ms")
    if head is None or tail is None:
        return "no_markers", "capture recorded no flash pair"

    try:
        mov, tb = take.prepare(
            run_dir / "recordings", run_dir / "recordings" / "session.mov", head, tail)
    except take.TakeUnusable as exc:
        return "unusable", str(exc)

    (run_dir / "timebase.json").write_text(json.dumps(tb.to_manifest(), indent=2) + "\n")
    return "verified", f"offset {tb.offset_ms:.1f}ms, confidence {tb.confidence:.2f}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    args = ap.parse_args()
    run_dir = Path(args.run_dir).resolve()

    ledger = load_ledger(run_dir)
    spent = searches_today(ledger)
    if spent >= MAX_SEARCHES_PER_DAY:
        log(f"STOP: {spent} captures already today, cap is {MAX_SEARCHES_PER_DAY}. "
            "Raising this is an operator decision, not a retry.")
        return 7

    last_detail = None
    for i in range(1, MAX_ATTEMPTS + 1):
        log(f"attempt {i}/{MAX_ATTEMPTS} ({spent + i - 1} used today)")
        outcome, detail = attempt(run_dir)
        record_attempt(run_dir, outcome, detail)
        log(f"  -> {outcome}: {detail}")

        if outcome == "verified":
            log("VERIFIED TAKE. Nothing sent; a human still has to watch it.")
            return 0
        if outcome == "captcha":
            log("CAPTCHA is a hard stop, not a retry. Ending the run.")
            return CAPTCHA_EXIT
        if detail == last_detail:
            log("NO_PROGRESS_DETECTED: identical failure twice. Ending the run.")
            return 8
        last_detail = detail

        if i < MAX_ATTEMPTS:
            log(f"  cooling down {COOLDOWN_S}s before the next attempt")
            time.sleep(COOLDOWN_S)

    log(f"ceiling reached after {MAX_ATTEMPTS} attempts without a verified take")
    return 9


if __name__ == "__main__":
    raise SystemExit(main())
