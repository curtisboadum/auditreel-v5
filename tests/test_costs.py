# @status: green, exercises auditreel/costs.py
# @issues: none
# @todo: none

"""costs.py, shared daily spend cap (shell ledger + local fallback)."""

import json
import shutil
import time
from pathlib import Path

import pytest

from auditreel import costs

LEDGER_SCRIPT = Path("state/cost-ledger.sh")


class _FakeBackend:
    def __init__(self, spend, cap):
        self._spend = spend
        self._cap = cap
        self.records = []

    def today(self):
        return {
            "date": "2026-07-13",
            "spend_usd": self._spend,
            "daily_cap_usd": self._cap,
            "pct": int(self._spend / self._cap * 100),
        }

    def record(self, skill, model, tin, tout, cost):
        self.records.append((skill, model, tin, tout, cost))
        self._spend += cost


def test_can_afford_boundary():
    ledger = costs.CostLedger(_FakeBackend(spend=4.99, cap=5.0), mode="fake")
    assert ledger.can_afford(0.01) is True
    assert ledger.can_afford(0.02) is False


def test_check_raises_when_over_cap():
    ledger = costs.CostLedger(_FakeBackend(spend=5.0, cap=5.0), mode="fake")
    with pytest.raises(costs.CostCapExceeded):
        ledger.check(0.01)


def test_record_delegates_to_backend():
    backend = _FakeBackend(spend=0.0, cap=5.0)
    ledger = costs.CostLedger(backend, mode="fake")
    ledger.record("auditreel", "eleven_flash_v2_5", 1700, 0, 0.03)
    assert backend.records == [("auditreel", "eleven_flash_v2_5", 1700, 0, 0.03)]
    assert ledger.spend() == 0.03


def test_local_ledger_fresh_and_accumulates(tmp_path):
    backend = costs.LocalLedger(tmp_path / "spend-today.json", daily_cap=5.0)
    assert backend.today()["spend_usd"] == 0
    assert backend.today()["daily_cap_usd"] == 5.0
    backend.record("auditreel", "say", 0, 0, 0.0)
    backend.record("auditreel", "eleven", 100, 0, 0.02)
    assert round(backend.today()["spend_usd"], 3) == 0.02


def test_local_ledger_rolls_over_stale_date(tmp_path):
    path = tmp_path / "spend-today.json"
    path.write_text(json.dumps({
        "date": "2000-01-01", "spend_usd": 4.0, "daily_cap_usd": 5.0, "ledger": [],
    }))
    backend = costs.LocalLedger(path, daily_cap=5.0)
    # Stale day is archived and today starts clean.
    assert backend.today()["spend_usd"] == 0


def test_open_falls_back_to_local_when_script_missing(tmp_path):
    ledger = costs.CostLedger.open(
        ledger_script=tmp_path / "does-not-exist.sh",
        state_dir=tmp_path / "state",
        daily_cap=5.0,
    )
    assert ledger.mode == "local"
    assert ledger.cap() == 5.0
    assert ledger.can_afford(0.5) is True


@pytest.mark.skipif(
    not (LEDGER_SCRIPT.exists() and shutil.which("jq") and shutil.which("bash")),
    reason="shell ledger deps missing",
)
def test_shell_ledger_uses_isolated_state_dir(tmp_path):
    # Point OUTREACH_STATE_DIR at a temp dir so the REAL shared ledger is untouched.
    ledger = costs.CostLedger.open(
        ledger_script=LEDGER_SCRIPT,
        state_dir=tmp_path / "state",
        daily_cap=5.0,
        env={"OUTREACH_STATE_DIR": str(tmp_path)},
    )
    assert ledger.mode == "shared"
    start = ledger.spend()
    ledger.record("auditreel-test", "eleven_flash_v2_5", 100, 0, 0.02)
    time.sleep(0.05)
    assert ledger.spend() >= start + 0.019
    # And it wrote under the temp dir, not the real one.
    assert (tmp_path / "state" / "spend-today.json").exists()
