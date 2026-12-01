# @status: green — preflight stamps a real egress verification time
# @issues: none
# @todo: none
#
# Egress is a point-in-time observation, not a durable property: a US exit recorded
# today is a Colombian exit tomorrow with the same file on disk. A record with no
# verified_at cannot be aged out, so a stale one reads as fresh forever. The manifest
# schema types verified_at as date-time for that reason, and `--now` defaulting to ""
# quietly wrote an empty string into the one field that makes the record falsifiable.

"""preflight must stamp WHEN it verified egress, not just what it saw."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from auditreel import cli_v5
from auditreel.capture import egress as egress_mod


class _Bounds:
    x, y, width, height = 0, 121, 1063, 861


@pytest.fixture
def _stub(monkeypatch, tmp_path):
    monkeypatch.setattr(
        cli_v5.egress_mod,
        "lookup",
        lambda: egress_mod.Egress(
            ip="203.0.113.7", country="US", region="Florida",
            city="Miami", org="AS141039 PacketHub S.A.", raw={},
        ),
    )
    monkeypatch.setattr(cli_v5.recorder, "chrome_window_bounds", lambda *_a, **_k: _Bounds())
    monkeypatch.setattr(cli_v5.recorder, "tcc_preflight", lambda *_a, **_k: None)
    return tmp_path


def _run(run_dir, *extra) -> dict:
    assert cli_v5.main(["--run-dir", str(run_dir), "preflight", *extra]) == 0
    return json.loads((run_dir / "preflight.json").read_text())


def test_verified_at_defaults_to_a_real_timestamp(_stub):
    before = datetime.now(timezone.utc)
    written = _run(_stub)["egress"]["verified_at"]

    assert written, "preflight wrote an egress record with no verification time"
    stamped = datetime.fromisoformat(written)
    assert stamped.tzinfo is not None, "verified_at must carry an offset, not a naive clock"
    assert (stamped - before).total_seconds() == pytest.approx(0, abs=120)


def test_explicit_now_still_wins(_stub):
    fixed = "2026-08-02T18:28:32+00:00"
    assert _run(_stub, "--now", fixed)["egress"]["verified_at"] == fixed
