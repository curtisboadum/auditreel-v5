"""QA-gated delivery handoff contract for FlowAudit hosting."""

from __future__ import annotations

import dataclasses
import hashlib
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class DeliveryManifest:
    entity_id: str
    input_content_hash: str
    qa_verdict: str
    video_path: str
    poster_path: str
    landing_token: str
    expires_at: str
    publication_status: str
    publication_id: str
    human_approved: bool = False
    external_delivery: bool = False
    schema: str = "auditreel.delivery-manifest/v2"

    def to_dict(self):
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class ConsentRecord:
    channel: str
    recipient: str
    consent_source: str
    consent_text: str
    consented_at: str
    status: str
    message_id: str | None = None
    opted_out_at: str | None = None

    def to_dict(self):
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class SmsDeliveryDecision:
    allowed: bool
    reason: str
    requires_stop_language: bool


@dataclass(frozen=True)
class OutreachMessage:
    channel: str
    stage: str
    subject: str | None
    body: str
    requires_consent: bool


@dataclass(frozen=True)
class OutreachSequence:
    prospect_name: str
    messages: tuple[OutreachMessage, ...]
    max_sms_followups: int = 1
    external_delivery: bool = False
    requires_email_footer: bool = True

    def to_dict(self):
        return dataclasses.asdict(self)


def build_outreach_sequence(*, prospect_name: str, sender_name: str,
                            company: str, landing_url: str) -> OutreachSequence:
    messages = (
        OutreachMessage(
            channel="email",
            stage="permission_request",
            subject=f"A 72-second customer-view audit for {prospect_name}",
            body=(
                f"Hi — I recorded a short audit showing one thing a customer sees "
                f"when comparing {prospect_name}. Want me to send it? If this is not "
                f"relevant, reply no and I will not follow up. — {sender_name}, {company}"
            ),
            requires_consent=False,
        ),
        OutreachMessage(
            channel="sms",
            stage="consented_delivery",
            subject=None,
            body=(
                f"{sender_name} from {company}: here is the audit you asked me to text: "
                f"{landing_url} Reply with any question. Reply STOP to opt out."
            ),
            requires_consent=True,
        ),
        OutreachMessage(
            channel="sms",
            stage="single_follow_up",
            subject=None,
            body=(
                f"{sender_name} from {company}: did the customer-view gap in the audit "
                "match what you see? No need to book anything—reply show me if you want "
                "the first fix. Reply STOP to opt out."
            ),
            requires_consent=True,
        ),
    )
    return OutreachSequence(prospect_name=prospect_name, messages=messages)


def sms_delivery_decision(consent: ConsentRecord | None, *, follow_up_count: int,
                          suppressed: bool) -> SmsDeliveryDecision:
    if suppressed:
        return SmsDeliveryDecision(False, "recipient_suppressed", False)
    if consent is None or consent.channel != "sms" or consent.status != "granted":
        return SmsDeliveryDecision(False, "explicit_sms_consent_missing", False)
    if follow_up_count > 1:
        return SmsDeliveryDecision(False, "follow_up_limit_reached", False)
    return SmsDeliveryDecision(True, "consent_verified", follow_up_count == 0)


def classify_reply(text: str) -> str:
    normalized = " ".join(str(text or "").casefold().split())
    if re.search(r"\b(stop|unsubscribe|cancel|end|quit)\b", normalized):
        return "opt_out"
    if re.search(r"\b(wrong (?:person|number)|not me)\b", normalized):
        return "wrong_person"
    if re.search(r"\b(not interested|no thanks|do not contact)\b", normalized):
        return "not_interested"
    if re.search(r"\b(later|not now|after the|next (?:month|quarter|season))\b", normalized):
        return "not_now"
    if re.search(r"\b(show me|interested|send it|yes|sure)\b", normalized):
        return "interested"
    if "?" in normalized or re.search(r"\b(what|why|how|explain|which|when)\b", normalized):
        return "question"
    return "human_review"


def build_delivery_manifest(entity_id, input_content_hash, qa_verdict,
                            video_path, poster_path, landing_token, expires_at):
    if qa_verdict != "pass":
        raise ValueError("delivery requires a passing QA verdict")
    if not video_path or not poster_path:
        raise ValueError("delivery requires video and poster artifacts")
    publication_id = hashlib.sha256(
        f"{entity_id}\0{input_content_hash}".encode()
    ).hexdigest()
    return DeliveryManifest(
        entity_id=entity_id, input_content_hash=input_content_hash,
        qa_verdict=qa_verdict, video_path=video_path, poster_path=poster_path,
        landing_token=landing_token, expires_at=expires_at,
        publication_status="ready", publication_id=publication_id,
    )


def build_pending_delivery_manifest(*, entity_id: str, input_content_hash: str,
                                    qa_verdict: str, video_path: str,
                                    poster_path: str) -> DeliveryManifest:
    if not video_path or not poster_path:
        raise ValueError("pending delivery requires review artifacts")
    publication_id = hashlib.sha256(
        f"{entity_id}\0{input_content_hash}".encode()
    ).hexdigest()
    return DeliveryManifest(
        entity_id=entity_id,
        input_content_hash=input_content_hash,
        qa_verdict=qa_verdict,
        video_path=video_path,
        poster_path=poster_path,
        landing_token="",
        expires_at="",
        publication_status="pending_human_approval",
        publication_id=publication_id,
        human_approved=False,
        external_delivery=False,
    )
