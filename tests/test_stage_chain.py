"""Content-hashed, fail-closed skill stage ledger."""

import json

import pytest

from auditreel.stage_chain import AuditReelChain, STAGES


def test_chain_requires_exact_order_and_preceding_content_hash(tmp_path):
    candidate = tmp_path / "candidate.json"
    candidate.write_text('{"schema":"auditreel.audit-candidate/v3"}')
    chain = AuditReelChain(tmp_path / "chain.json")
    first = chain.record("source-google", None, candidate, "passed")
    assert first["output_sha256"]

    candidate.write_text('{"schema":"tampered"}')
    qualified = tmp_path / "qualified.json"
    qualified.write_text("{}")
    with pytest.raises(ValueError, match="preceding content hash"):
        chain.record("qualify-lead", candidate, qualified, "passed")


def test_blocked_stage_prevents_downstream_execution(tmp_path):
    output = tmp_path / "candidate.json"
    output.write_text("{}")
    chain = AuditReelChain(tmp_path / "chain.json")
    chain.record("source-google", None, output, "blocked", reasons=["no API key"])
    with pytest.raises(ValueError, match="previous stage is not passed"):
        chain.record("qualify-lead", output, tmp_path / "next.json", "passed")


def test_release_qa_never_passes_without_explicit_human_approval(tmp_path):
    chain = AuditReelChain(tmp_path / "chain.json")
    previous = None
    for index, stage in enumerate(STAGES[:-1]):
        artifact = tmp_path / f"{index}.json"
        artifact.write_text(json.dumps({"stage": stage}))
        chain.record(stage, previous, artifact, "passed")
        previous = artifact
    report = tmp_path / "qa.json"
    report.write_text('{"human_approved":false}')
    result = chain.record("release-qa", previous, report, "passed")
    assert result["status"] == "human_review_required"


def test_chain_records_and_locks_maps_first_contract_metadata(tmp_path):
    artifact = tmp_path / "source.json"
    artifact.write_text("{}")
    path = tmp_path / "chain.json"
    chain = AuditReelChain(
        path, contract="no-site-low-rank-maps-first-v1",
        evidence_authority="consumer_maps_rank",
        capture_entrypoint="google_maps_direct",
    )
    chain.record("source-google", None, artifact, "passed")
    value = json.loads(path.read_text())
    assert value["capture_entrypoint"] == "google_maps_direct"
    with pytest.raises(ValueError, match="capture_entrypoint"):
        AuditReelChain(
            path, contract="no-site-low-rank-maps-first-v1",
            evidence_authority="consumer_maps_rank",
            capture_entrypoint="google_search_to_maps",
        )._entries()
