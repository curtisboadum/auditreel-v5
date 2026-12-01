"""Immutable content-hash ledger for the AuditReel skill workflow."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


STAGES = (
    "source-google",
    "qualify-lead",
    "capture-evidence",
    "direct-script",
    "generate-fish-voice",
    "perform-browser-audit",
    "edit-video",
    "release-qa",
)
STATUSES = {"passed", "blocked", "human_review_required"}


def sha256_file(path: str | Path) -> str:
    source = Path(path)
    if not source.is_file():
        raise ValueError(f"stage artifact does not exist: {source}")
    return hashlib.sha256(source.read_bytes()).hexdigest()


class AuditReelChain:
    def __init__(self, ledger_path: str | Path, *, contract: str | None = None,
                 evidence_authority: str | None = None,
                 capture_entrypoint: str | None = None):
        self.path = Path(ledger_path)
        self.metadata = {
            key: value for key, value in {
                "contract": contract,
                "evidence_authority": evidence_authority,
                "capture_entrypoint": capture_entrypoint,
            }.items() if value is not None
        }

    def _entries(self) -> list[dict]:
        if not self.path.is_file():
            return []
        value = json.loads(self.path.read_text())
        if value.get("schema") != "auditreel.stage-chain/v1":
            raise ValueError("unknown stage-chain schema")
        for key, expected in self.metadata.items():
            observed = value.get(key)
            if observed is not None and observed != expected:
                raise ValueError(f"stage-chain {key} does not match the active contract")
        return list(value.get("entries") or ())

    def record(self, stage: str, input_artifact: str | Path | None,
               output_artifact: str | Path, status: str, *,
               reasons: list[str] | None = None) -> dict:
        entries = self._entries()
        expected_stage = STAGES[len(entries)] if len(entries) < len(STAGES) else None
        if stage != expected_stage:
            raise ValueError(f"expected stage {expected_stage!r}, received {stage!r}")
        if status not in STATUSES:
            raise ValueError(f"unknown stage status: {status}")
        if entries and entries[-1]["status"] != "passed":
            raise ValueError("previous stage is not passed")
        input_hash = sha256_file(input_artifact) if input_artifact else None
        if entries and input_hash != entries[-1]["output_sha256"]:
            raise ValueError("input does not match the preceding content hash")
        output_path = Path(output_artifact)
        output_hash = sha256_file(output_path)
        if stage == "release-qa" and status == "passed":
            try:
                approved = json.loads(output_path.read_text()).get("human_approved") is True
            except (UnicodeDecodeError, json.JSONDecodeError):
                approved = False
            if not approved:
                status = "human_review_required"
        entry = {
            "stage": stage,
            "status": status,
            "input_sha256": input_hash,
            "output_sha256": output_hash,
            "artifact_path": str(output_path.resolve()),
            "reasons": list(reasons or ()),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        entries.append(entry)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "schema": "auditreel.stage-chain/v1",
            **self.metadata,
            "entries": entries,
        }, indent=2, sort_keys=True))
        return entry
