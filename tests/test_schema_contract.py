# @status: green — cross-language schema contract
# @issues: none
# @todo: none
#
# The plan's section 5 rule: one canonical schema, contract-tested across languages.
# Python (jsonschema) and TypeScript (Ajv) validate the SAME file, so this test exists
# to prove they reach the same verdict on the same bytes. If they ever disagree, that
# is schema drift showing up as a red test instead of as a broken render.

"""Assert the Python and TypeScript manifest validators agree, file for file."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from auditreel.manifest_schema import validate
from tests.fixtures.build_fixture import VARIANTS, build, variant

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tests" / "fixtures"
VALIDATE_CLI = REPO / "renderer" / "scripts" / "validate-cli.ts"

needs_node = pytest.mark.skipif(
    shutil.which("node") is None or not VALIDATE_CLI.exists(),
    reason="node or the TypeScript validator CLI is unavailable",
)


def _typescript_verdicts(paths: list[Path]) -> dict[str, bool]:
    proc = subprocess.run(
        ["node", str(VALIDATE_CLI), *[str(p) for p in paths]],
        capture_output=True,
        text=True,
        cwd=REPO,
        check=True,
    )
    return {Path(v["path"]).name: v["ok"] for v in json.loads(proc.stdout)}


def _fixture_paths() -> list[Path]:
    return [FIXTURES / "manifest-v5-valid.json"] + [
        FIXTURES / f"invalid-{name.replace('_', '-')}.json" for name in VARIANTS
    ]


def test_fixture_files_are_current():
    """The committed JSON must match the builder; a stale fixture tests nothing."""
    on_disk = json.loads((FIXTURES / "manifest-v5-valid.json").read_text())
    assert on_disk == build(), (
        "tests/fixtures/manifest-v5-valid.json is stale; "
        "regenerate with `uv run python tests/fixtures/build_fixture.py`"
    )


def test_python_accepts_the_valid_fixture():
    result = validate(build())
    assert result.ok, result.errors


@pytest.mark.parametrize("name", VARIANTS)
def test_python_rejects_each_invalid_variant(name):
    assert not validate(variant(name), invariants=False).ok, (
        f"variant {name!r} should not validate"
    )


@needs_node
def test_validators_agree_on_every_fixture():
    paths = _fixture_paths()
    ts = _typescript_verdicts(paths)

    disagreements = []
    for path in paths:
        py = validate(json.loads(path.read_text()), invariants=False).ok
        if py != ts[path.name]:
            disagreements.append(
                f"{path.name}: python={'accept' if py else 'reject'} "
                f"typescript={'accept' if ts[path.name] else 'reject'}"
            )

    assert not disagreements, "schema drift between languages:\n  " + "\n  ".join(
        disagreements
    )


@needs_node
def test_typescript_accepts_the_valid_fixture():
    ts = _typescript_verdicts([FIXTURES / "manifest-v5-valid.json"])
    assert ts["manifest-v5-valid.json"] is True
