# @status: green, covered by tests/test_costs.py
# @issues: none
# @todo: none

"""Spend tracking against the shared $5/day cap.

Primary backend shells out to outreach-skills' ``cost-ledger.sh`` so AuditReel's
spend rolls up into the SAME live ledger as the outreach pipeline (one shared
cap, per the plan). If that script, or its jq/helper deps, is unavailable, we
degrade to a local JSON ledger under ``state/`` with the same shape, and record
that we fell back via ``mode == "local"``.

The pipeline calls ``check(cost)`` before each paid call and ``record(...)``
after, so the cap is enforced inline rather than post-hoc.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path


class CostCapExceeded(RuntimeError):
    """A paid call would push today's spend past the daily cap."""


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class LocalLedger:
    """A crash-tolerant-enough local ledger mirroring cost-ledger.sh's shape."""

    def __init__(self, path, daily_cap=5.0):
        self.path = Path(path)
        self.daily_cap = float(daily_cap)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self):
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text())
            except (ValueError, OSError):
                data = None
            if data and data.get("date") == _today_utc():
                return data
            if data and data.get("date"):
                archive = self.path.parent / "ledger-archive"
                archive.mkdir(exist_ok=True)
                (archive / f"{data['date']}.json").write_text(json.dumps(data))
        return {"date": _today_utc(), "spend_usd": 0.0,
                "daily_cap_usd": self.daily_cap, "ledger": []}

    def _write(self, data):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, self.path)

    def today(self):
        data = self._load()
        cap = data["daily_cap_usd"] or self.daily_cap
        return {
            "date": data["date"],
            "spend_usd": data["spend_usd"],
            "daily_cap_usd": cap,
            "pct": int(data["spend_usd"] / cap * 100) if cap else 0,
        }

    def record(self, skill, model, tokens_in, tokens_out, cost):
        data = self._load()
        data["ledger"].append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "skill": skill, "model": model,
            "tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": cost,
        })
        data["spend_usd"] = round(data["spend_usd"] + cost, 6)
        self._write(data)


class ShellLedger:
    """Backend that shells out to outreach-skills' cost-ledger.sh."""

    def __init__(self, script_path, env=None):
        self.script_path = str(script_path)
        self.env = {**os.environ, **(env or {})}

    def _run(self, *args):
        return subprocess.run(
            ["bash", self.script_path, *args],
            capture_output=True, text=True, env=self.env, timeout=30,
        )

    def today(self):
        proc = self._run("today")
        if proc.returncode != 0:
            raise RuntimeError(f"cost-ledger.sh today failed: {proc.stderr.strip()}")
        return json.loads(proc.stdout.strip())

    def record(self, skill, model, tokens_in, tokens_out, cost):
        proc = self._run("inc", skill, model, str(tokens_in), str(tokens_out), str(cost))
        if proc.returncode != 0:
            raise RuntimeError(f"cost-ledger.sh inc failed: {proc.stderr.strip()}")


class CostLedger:
    """Cap enforcement over whichever backend is available."""

    def __init__(self, backend, mode):
        self.backend = backend
        self.mode = mode  # "shared" | "local" | "fake"

    @classmethod
    def open(cls, ledger_script=None, state_dir="state", daily_cap=5.0, env=None):
        """Prefer the shared shell ledger; fall back to a local ledger."""
        if ledger_script and Path(ledger_script).exists():
            backend = ShellLedger(ledger_script, env=env)
            try:
                backend.today()  # probe: valid JSON + exit 0
                return cls(backend, mode="shared")
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
                pass
        local = LocalLedger(Path(state_dir) / "spend-today.json", daily_cap=daily_cap)
        return cls(local, mode="local")

    def today(self):
        return self.backend.today()

    def spend(self) -> float:
        return float(self.today()["spend_usd"])

    def cap(self) -> float:
        return float(self.today()["daily_cap_usd"])

    def remaining(self) -> float:
        return self.cap() - self.spend()

    def can_afford(self, cost) -> bool:
        return self.spend() + cost <= self.cap() + 1e-9

    def check(self, cost):
        if not self.can_afford(cost):
            raise CostCapExceeded(
                f"spend {self.spend():.4f} + {cost:.4f} exceeds cap {self.cap():.2f}"
            )

    def record(self, skill, model, tokens_in, tokens_out, cost):
        self.backend.record(skill, model, tokens_in, tokens_out, cost)
