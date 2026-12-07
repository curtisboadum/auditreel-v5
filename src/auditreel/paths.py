"""Repository paths for the checkout-run operator CLI.

AuditReel is run from a checkout: the canonical JSON Schema, run config and
Remotion renderer live beside the package, not inside it. Centralising the
calculation keeps a future package move from silently validating against the
wrong schema.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "schema" / "video-manifest.v5.json"
CONFIG_DIR = REPO_ROOT / "config"
