# @status: green — the screenshot register states only what was measured
# @issues: none
# @todo: none
#
# A screenshot taken after a scroll gesture has a scroll offset nobody recorded. The
# register defaulting it to 0 turns "unknown" into a positive claim that the page was
# at the top, which is the one thing it certainly was not. The schema types the field
# as optional precisely so an unmeasured offset can be left unstated.

"""build_media must not invent a scroll offset it was never given."""

from __future__ import annotations

from pathlib import Path

import pytest

from auditreel.build_run import RunBuildError, build_media

RECORDING = {"path": "recordings/session.mov"}
INFO = {"duration_s": 81.2, "fps": 30.0}


def _shot(**over) -> dict:
    base = {
        "id": "shot-results-1", "path": "screenshots/03-results-page-1.png",
        "kind": "viewport", "captured_at": "2026-08-02T18:27:11+00:00",
        "source_url": "https://www.google.com/search?q=roofing+contractors+Orlando+Florida",
    }
    base.update(over)
    return base


@pytest.fixture
def run_dir(tmp_path):
    (tmp_path / "recordings").mkdir()
    (tmp_path / "recordings" / "session.mov").write_bytes(b"not really a movie")
    (tmp_path / "screenshots").mkdir()
    (tmp_path / "screenshots" / "03-results-page-1.png").write_bytes(b"not really a png")
    return tmp_path


def test_an_unmeasured_scroll_offset_is_left_out(run_dir):
    media = build_media(
        {"recording": RECORDING, "screenshots": [_shot()]}, run_dir, INFO, cuts=None,
    )
    assert "scroll_offset_css_px" not in media["screenshots"][0]


def test_a_measured_scroll_offset_is_kept(run_dir):
    media = build_media(
        {"recording": RECORDING, "screenshots": [_shot(scroll_offset_css_px=0)]},
        run_dir, INFO, cuts=None,
    )
    assert media["screenshots"][0]["scroll_offset_css_px"] == 0


def test_a_screenshot_that_is_not_on_disk_stops_the_build(run_dir):
    with pytest.raises(RunBuildError, match="shot-missing"):
        build_media(
            {"recording": RECORDING,
             "screenshots": [_shot(id="shot-missing", path="screenshots/nope.png")]},
            run_dir, INFO, cuts=None,
        )
