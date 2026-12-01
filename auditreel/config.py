# @status: green, covered by tests/test_config.py
# @issues: none
# @todo: none

"""Load and lightly normalize config/settings.yaml."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SETTINGS = REPO_ROOT / "config" / "settings.yaml"
BRAND_DIR = REPO_ROOT / "config" / "brand"


def load_settings(path=None) -> dict:
    path = Path(path) if path else DEFAULT_SETTINGS
    with open(path) as fh:
        return yaml.safe_load(fh)
