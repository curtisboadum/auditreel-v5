from auditreel.shadow_preview import narration_beats, prominent_cta_labels


def test_shadow_script_is_campaign_length_and_keeps_contrarian_cta():
    beats = narration_beats("Example Air and Heat", "HVAC Orlando FL")
    text = " ".join(beat.spoken_text for beat in beats)

    assert 145 <= len(text.split()) <= 165
    assert "profile is already on the first screen" in text
    assert "reply \"show me\"" in text
    assert "take my word for it" in text
    assert "exact search on your phone" in text


def test_prominent_cta_labels_require_all_six_visible_actions():
    page_text = """
    CONTACT US NOW! APPLY FOR FINANCING! REVIEWS
    $50 Off Repair For New Customers SIGN UP FOR EMAIL PROMOTIONS Text us
    """

    assert prominent_cta_labels(page_text) == [
        "Contact Us", "Financing", "Reviews", "Promotion", "Email signup", "Text us"
    ]
    assert prominent_cta_labels("Contact Us and Reviews") == ["Contact Us", "Reviews"]
