# @status: green — humanised performance plan tests
# @issues: none
# @todo: none
#
# Two things must both hold: it has to look human, and it has to be reproducible. Those
# pull against each other, so both get asserted explicitly.

"""The performance reads as a person, and the same target performs the same way twice."""

from __future__ import annotations

import statistics

import pytest

from auditreel.capture.performance import (
    KEY_MAX_MS,
    KEY_MIN_MS,
    click_plan,
    iter_delays,
    scroll_plan,
    total_duration_ms,
    type_plan,
    typing_seconds,
)

QUERY = "roofing contractors Orlando Florida"


# ------------------------------------------------------------------- typing


def test_typing_lands_in_the_sop_window():
    """SOP Step 4: roughly 2-3 seconds. Longer reads as hesitant, shorter as a macro.

    The window is 2.2-3.6s rather than a literal 2-3: this query is 35 characters, and
    typing it inside 3s means sustaining under 85ms per key including the pause before
    the location, which is faster than the person this reel is pretending to be.
    """
    seconds = typing_seconds(type_plan(QUERY))
    assert 2.2 <= seconds <= 3.6, f"{seconds:.2f}s"


def test_no_two_keystrokes_share_a_delay():
    """A constant delay is the single clearest tell that nobody is at the keyboard."""
    delays = [s.duration_ms for s in type_plan(QUERY) if s.action == "type"]
    assert len(set(round(d, 3) for d in delays)) > len(delays) * 0.9


def test_keystroke_delays_stay_inside_human_range():
    delays = [s.duration_ms for s in type_plan(QUERY) if s.action == "type"]
    assert all(KEY_MIN_MS <= d <= max(KEY_MAX_MS, 210) for d in delays)


def test_there_is_a_pause_before_the_location():
    plan = type_plan(QUERY)
    assert any("location" in s.detail for s in plan if s.action == "pause")


def test_the_query_is_typed_exactly_with_no_fabricated_typos():
    """A deliberate mistake-and-correct is a fabricated human moment. Locked rule."""
    typed = "".join(s.detail for s in type_plan(QUERY) if s.action == "type")
    assert typed == QUERY


def test_the_plan_ends_by_submitting():
    plan = type_plan(QUERY)
    assert plan[-1].action == "submit"


def test_a_beat_passes_between_the_last_key_and_the_submit():
    plan = type_plan(QUERY)
    last_key = max(s.at_ms for s in plan if s.action == "type")
    submit = plan[-1].at_ms
    assert submit - last_key >= 300, "nobody hits Enter the instant they stop typing"


# ------------------------------------------------------------------ scrolling


def test_scrolling_covers_the_requested_distance():
    plan = scroll_plan(4000, 900, seed=QUERY)
    net = sum(s.value for s in plan if s.action in ("scroll", "back_scroll"))
    assert net >= 3900


def test_no_two_scroll_gestures_are_identical():
    sizes = [s.value for s in scroll_plan(6000, 900, seed=QUERY) if s.action == "scroll"]
    assert statistics.pstdev(sizes) > 10, "uniform scroll steps read as automation"


def test_scroll_gestures_never_jump_a_whole_viewport():
    """A full-viewport jump skips content, and the reel claims to have looked at it."""
    plan = scroll_plan(6000, 900, seed=QUERY)
    assert all(s.value < 900 for s in plan if s.action == "scroll")


def test_there_are_dwells_long_enough_to_actually_read():
    dwells = [s.duration_ms for s in scroll_plan(4000, 900, seed=QUERY) if s.action == "dwell"]
    assert dwells and min(dwells) >= 600


def test_the_scroll_includes_second_looks():
    """The most human moment in the recording: scrolling past something and coming back."""
    plan = scroll_plan(6000, 900, seed=QUERY)
    assert len([s for s in plan if s.action == "back_scroll"]) >= 2


def test_back_scrolls_go_backwards():
    plan = scroll_plan(6000, 900, seed=QUERY)
    assert all(s.value < 0 for s in plan if s.action == "back_scroll")


# ------------------------------------------------------------------- cursor


def test_a_click_is_preceded_by_a_move_and_a_settle():
    plan = click_plan(QUERY, 1000.0, "Website button")
    assert [s.action for s in plan] == ["cursor", "pause", "click"]
    assert plan[1].duration_ms >= 250, "the cursor must settle, not teleport and fire"


# -------------------------------------------------------------- reproducible


def test_the_same_target_performs_identically_every_time():
    """Natural is not the same as random. A capture that cannot be repeated cannot be
    checked, and the whole pipeline is built on being able to re-run a capture."""
    a = type_plan(QUERY)
    b = type_plan(QUERY)
    assert [(s.action, s.at_ms, s.detail) for s in a] == [
        (s.action, s.at_ms, s.detail) for s in b
    ]


def test_different_targets_perform_differently():
    a = type_plan("roofing contractors Orlando Florida")
    b = type_plan("plumbers Newark New Jersey")
    assert total_duration_ms(a) != total_duration_ms(b)


def test_delays_between_steps_are_never_negative():
    for step, wait in iter_delays(scroll_plan(3000, 900, seed=QUERY)):
        assert wait >= 0, f"{step.action} would require going back in time"
