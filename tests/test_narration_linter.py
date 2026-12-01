# @status: green — narration language gate tests
# @issues: none
# @todo: none
#
# Two halves, and both matter. The banned shapes must be caught even when reworded,
# and the blunt-but-supported lines the campaign actually depends on must survive —
# a linter that rejects honest pressure would quietly turn the reel into mush.

"""Every banned shape is rejected; every supported line passes."""

from __future__ import annotations

import pytest

from auditreel.narration.linter import (
    NarrationRejected,
    assert_clean,
    blockers,
    lint_sentences,
    lint_text,
)

BANNED = [
    ("this is why you rank lower than them", "causation/ranking"),
    ("that's why they're ranking above you", "causation/ranking"),
    ("they rank higher because they have more reviews", "causation/because"),
    ("Google penalized you for this", "causation/google-intent"),
    ("Google does not trust your profile", "causation/google-intent"),
    ("Google is hiding your business", "causation/google-intent"),
    ("we guarantee you first place", "guarantee"),
    ("guaranteed rankings within 90 days", "guarantee"),
    ("a website will move you to number one", "guarantee"),
    ("this is costing you thousands every month", "financial-loss"),
    ("you are losing thousands", "financial-loss"),
    ("your competitors are stealing your customers", "stolen-customers"),
    ("nobody can find you", "absolute/nobody-finds-you"),
    ("you never respond to your reviews", "absolute/never-always"),
    ("customers do not trust you", "absolute/never-always"),
    ("your social media is probably terrible", "social/unverified"),
    ("you don't have a website", "website/absolute-absence"),
    ("reviews guarantee better rankings", "guarantee"),
    ("you are buried on Google", "buried"),
    ("FlowAudit will fix your ranking", "vendor-promise"),
]


@pytest.mark.parametrize("text,rule", BANNED)
def test_banned_language_is_caught(text, rule):
    found = lint_text(text)
    assert any(f.rule == rule for f in found), (
        f"{text!r} should trip {rule}, got {[f.rule for f in found]}"
    )


# The lines the campaign actually leans on. If the linter ever starts rejecting these,
# it has stopped protecting accuracy and started censoring the argument.
SUPPORTED = [
    "I went through sixty results and yours is not in them.",
    "These are the businesses Google showed me first.",
    "You appear eighth in this search, after seven other local businesses.",
    "There is no website linked on your Google profile.",
    "The website button currently sends customers to a page that does not load correctly.",
    "Your profile shows thirty-two reviews, compared with five hundred and fifty-four "
    "on the business customers saw first.",
    "In the three recent reviews I sampled, I did not find a visible owner response.",
    "This company's profile has a website button and a booking link.",
    "A customer who wants more information has to go and find it themselves.",
    "I am not going to tell you why Google ordered it this way, because I do not know.",
    "Run the search yourself, and if you are comfortable with what you see, ignore this.",
    "Where else would a customer have looked before deciding?",
]


@pytest.mark.parametrize("text", SUPPORTED)
def test_supported_language_passes(text):
    found = blockers(lint_text(text))
    assert not found, f"{text!r} should pass, tripped {[(f.rule, f.matched) for f in found]}"


def test_sentence_without_evidence_is_a_blocker():
    found = lint_sentences([{"id": "s01", "text": "Fine sentence.", "evidence_ids": []}])
    assert any(f.rule == "provenance/no-evidence" for f in found)


def test_interpretation_labelled_as_observation_is_caught():
    """SOP Step 23: interpretation must not be presented as an observation."""
    found = lint_sentences(
        [
            {
                "id": "s02",
                "text": "You appear eighth, which is why customers call someone else.",
                "evidence_ids": ["ev-1"],
                "claim_type": "direct_observation",
            }
        ]
    )
    assert any(f.rule in {"claim-type/mislabelled", "causation/ranking"} for f in found)


def test_the_same_thought_passes_when_labelled_as_interpretation():
    found = blockers(
        lint_sentences(
            [
                {
                    "id": "s02",
                    "text": "That means a customer sees seven alternatives before reaching you.",
                    "evidence_ids": ["ev-1"],
                    "claim_type": "customer_friction_interpretation",
                }
            ]
        )
    )
    assert not found, [(f.rule, f.matched) for f in found]


def test_assert_clean_raises_and_names_every_reason():
    with pytest.raises(NarrationRejected) as exc:
        assert_clean(
            [
                {
                    "id": "s01",
                    "text": "Nobody can find you and this is costing you thousands.",
                    "evidence_ids": ["ev-1"],
                    "claim_type": "direct_observation",
                }
            ]
        )
    assert "financial-loss" in str(exc.value)
    assert "absolute/nobody-finds-you" in str(exc.value)


def test_fixture_narration_is_clean():
    from tests.fixtures.build_fixture import build

    found = blockers(lint_sentences(build()["narration"]["sentences"]))
    assert not found, [(f.rule, f.sentence_id, f.matched) for f in found]
