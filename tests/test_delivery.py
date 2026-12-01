from auditreel.delivery import (
    ConsentRecord,
    DeliveryManifest,
    build_outreach_sequence,
    build_delivery_manifest,
    build_pending_delivery_manifest,
    classify_reply,
    sms_delivery_decision,
)


def test_delivery_manifest_requires_passing_qa_and_is_idempotent():
    first = build_delivery_manifest(
        "lead-1", "abc", "pass", "video.mp4", "poster.jpg",
        "token", "2026-08-12T00:00:00Z",
    )
    second = build_delivery_manifest(
        "lead-1", "abc", "pass", "video.mp4", "poster.jpg",
        "token", "2026-08-12T00:00:00Z",
    )
    assert isinstance(first, DeliveryManifest)
    assert first.schema == "auditreel.delivery-manifest/v2"
    assert first.publication_id == second.publication_id
    assert first.human_approved is False
    assert first.external_delivery is False


def test_sms_requires_recorded_consent_and_allows_only_one_followup():
    consent = ConsentRecord(
        channel="sms",
        recipient="+15555550123",
        consent_source="email_reply",
        consent_text="Yes, text the audit to this number.",
        consented_at="2026-07-13T15:00:00Z",
        status="granted",
    )
    allowed = sms_delivery_decision(consent, follow_up_count=0, suppressed=False)
    assert allowed.allowed is True
    assert allowed.requires_stop_language is True

    denied = sms_delivery_decision(consent, follow_up_count=2, suppressed=False)
    assert denied.allowed is False
    assert denied.reason == "follow_up_limit_reached"

    revoked = ConsentRecord(**{**consent.to_dict(), "status": "revoked"})
    assert sms_delivery_decision(revoked, follow_up_count=0, suppressed=False).allowed is False


def test_reply_classification_suppresses_opt_out_and_routes_uncertainty_to_human():
    assert classify_reply("STOP") == "opt_out"
    assert classify_reply("not interested") == "not_interested"
    assert classify_reply("Sure, show me the fix") == "interested"
    assert classify_reply("Can you explain what you found?") == "question"
    assert classify_reply("maybe after the season") == "not_now"
    assert classify_reply("hmm") == "human_review"


def test_outreach_sequence_asks_email_permission_before_branded_opt_in_sms():
    sequence = build_outreach_sequence(
        prospect_name="Example Dry Roofing",
        sender_name="Curtis",
        company="FlowAudit",
        landing_url="https://audit.example/token",
    )
    assert sequence.external_delivery is False
    assert sequence.messages[0].channel == "email"
    assert "want me to send it" in sequence.messages[0].body.lower()
    assert "https://audit.example" not in sequence.messages[0].body
    assert sequence.messages[1].channel == "sms"
    assert "Curtis from FlowAudit" in sequence.messages[1].body
    assert "STOP" in sequence.messages[1].body
    assert sequence.max_sms_followups == 1


def test_pending_delivery_manifest_is_created_without_authorizing_publication():
    pending = build_pending_delivery_manifest(
        entity_id="lead-1",
        input_content_hash="abc",
        qa_verdict="blocked",
        video_path="final.mp4",
        poster_path="poster.jpg",
    )
    assert pending.publication_status == "pending_human_approval"
    assert pending.human_approved is False
    assert pending.external_delivery is False
    assert pending.landing_token == ""
