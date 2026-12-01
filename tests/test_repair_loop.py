# @status: green — bounded repair cycle tests
# @issues: none
# @todo: none
#
# The whole value of this module is that it stops. Every test here is about a way the
# loop could fail to stop, or could reach a verdict it is not allowed to reach.

"""The loop stops on every path, and never certifies its own output."""

from __future__ import annotations

import json

import pytest

from auditreel.repair_loop import (
    MAX_REPAIR_PASSES,
    BudgetExhausted,
    LoopResult,
    NoProgress,
    Pass,
    run,
    write_history,
)


def _fixed(hashes, failures):
    """Render/QA pair driven by scripted sequences."""
    state = {"i": -1}

    def render(index):
        state["i"] += 1
        return hashes[min(state["i"], len(hashes) - 1)]

    def qa():
        return failures[min(state["i"], len(failures) - 1)]

    return render, qa


def test_a_clean_first_render_ends_immediately():
    render, qa = _fixed(["h0"], [[]])
    result = run(render=render, qa=qa, repair=lambda f: ["x"])
    assert result.stopped_because == "CLEAN"
    assert len(result.passes) == 1
    assert result.clean


def test_a_repair_that_fixes_it_ends_clean():
    render, qa = _fixed(["h0", "h1"], [["duration"], []])
    result = run(render=render, qa=qa, repair=lambda f: ["shortened the cta"])
    assert result.stopped_because == "CLEAN"
    assert len(result.passes) == 2
    assert result.passes[0].findings_addressed == ["shortened the cta"]


def test_the_ceiling_stops_a_loop_that_never_converges():
    render, qa = _fixed(["h0", "h1", "h2", "h3"], [["x"], ["x"], ["x"], ["x"]])
    result = run(render=render, qa=qa, repair=lambda f: ["tried"])
    assert result.stopped_because == "MAX_PASSES_REACHED"
    assert len(result.passes) == MAX_REPAIR_PASSES + 1
    assert not result.clean


def test_an_unchanged_render_raises_no_progress():
    """SOP Step 52: if the hash does not materially change, stop repairing."""
    render, qa = _fixed(["h0", "h0"], [["x"], ["x"]])
    with pytest.raises(NoProgress) as exc:
        run(render=render, qa=qa, repair=lambda f: ["claimed a fix"])
    assert "did not change the output" in str(exc.value)


def test_a_declined_repair_stops_rather_than_re_rendering():
    render, qa = _fixed(["h0", "h1"], [["x"], ["x"]])
    result = run(render=render, qa=qa, repair=lambda f: [])
    assert result.stopped_because == "REPAIR_DECLINED"
    assert len(result.passes) == 1


def test_an_exhausted_budget_stops_before_rendering():
    """Out-of-band spend cap: it must bite before the expensive call, not after."""
    rendered = []

    def render(index):
        rendered.append(index)
        return f"h{index}"

    with pytest.raises(BudgetExhausted):
        run(render=render, qa=lambda: [], repair=lambda f: ["x"], budget_remaining=lambda: 0.0)
    assert rendered == [], "the budget check must precede the render"


def test_budget_is_rechecked_before_every_pass():
    calls = {"n": 0}

    def budget():
        calls["n"] += 1
        return 100.0 if calls["n"] < 2 else 0.0

    render, qa = _fixed(["h0", "h1"], [["x"], ["x"]])
    with pytest.raises(BudgetExhausted):
        run(render=render, qa=qa, repair=lambda f: ["x"], budget_remaining=budget)
    assert calls["n"] >= 2


# ------------------------------------------------- the verdict it may not reach


def test_even_a_clean_loop_is_not_campaign_ready():
    """The loop may re-render as often as it is allowed to. It may never decide the
    reel is fit to send; only a person watching it with sound does that."""
    render, qa = _fixed(["h0"], [[]])
    data = run(render=render, qa=qa, repair=lambda f: ["x"]).to_dict()
    assert data["clean"] is True
    assert data["CAMPAIGN_READY"] is False
    assert data["STATUS"] == "AWAITING_HUMAN_APPROVAL"


def test_a_failed_loop_is_marked_for_human_review():
    render, qa = _fixed(["h0", "h1", "h2"], [["x"], ["x"], ["x"]])
    data = run(render=render, qa=qa, repair=lambda f: ["x"]).to_dict()
    assert data["STATUS"] == "BLOCKED_FOR_HUMAN_REVIEW"
    assert data["CAMPAIGN_READY"] is False


def test_the_generator_and_the_evaluator_are_separate_callables():
    """Hard rule 14: the thing that fixes the reel must not grade it."""
    import inspect

    params = inspect.signature(run).parameters
    assert {"render", "qa", "repair"} <= set(params)


def test_history_records_every_pass_and_why_it_stopped(tmp_path):
    result = LoopResult(
        passes=[Pass(0, "h0", ["duration"]), Pass(1, "h1", [])],
        stopped_because="CLEAN",
    )
    data = json.loads(write_history(result, tmp_path / "repair-history.json").read_text())
    assert len(data["passes"]) == 2
    assert data["stopped_because"] == "CLEAN"
    assert data["passes"][0]["blocking_failures"] == ["duration"]
