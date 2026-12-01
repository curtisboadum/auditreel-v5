# @status: green, exercises auditreel/capture/recorder.py
# @issues: none
# @todo: none

"""capture/recorder.py — the AppleScript that aims the recorder at a Chrome window.

The generated script was never asserted on, so `first window 1` (invalid
AppleScript) shipped as the default path and the recorder could not start at all.
These tests compile the script with `osacompile`, which catches a syntax error
without querying or touching Chrome.
"""

import shutil
import subprocess

import pytest

from auditreel.capture import recorder


needs_osacompile = pytest.mark.skipif(
    shutil.which("osacompile") is None, reason="osacompile is macOS-only"
)


def compile_error(script: str) -> str:
    """Empty string when the script parses, else osacompile's message."""
    proc = subprocess.run(
        ["osacompile", "-o", "/dev/null", "-e", script],
        capture_output=True, text=True,
    )
    return "" if proc.returncode == 0 else proc.stderr.strip()


@needs_osacompile
def test_bounds_script_compiles_without_a_title():
    # The default `record` path passes no title; this is the case that was broken.
    assert compile_error(recorder.bounds_script("")) == ""


@needs_osacompile
def test_bounds_script_compiles_with_a_title():
    assert compile_error(recorder.bounds_script("Example audit")) == ""


@needs_osacompile
def test_bounds_script_compiles_when_the_title_holds_a_quote():
    # A quote in the title would otherwise close the string literal and emit
    # another unparseable script.
    assert compile_error(recorder.bounds_script('Sons "Roofing" Co')) == ""


def test_bounds_script_without_a_title_takes_the_front_window():
    script = recorder.bounds_script("")
    assert "first window" in script
    assert "whose name contains" not in script
    # The original bug: a bare index left dangling after `first window`.
    assert "first window 1" not in script


def test_bounds_script_with_a_title_filters_by_name():
    script = recorder.bounds_script("Example audit")
    assert 'whose name contains "Example audit"' in script


def test_bounds_script_escapes_quotes_in_the_title():
    script = recorder.bounds_script('Sons "Roofing" Co')
    assert r'\"Roofing\"' in script
