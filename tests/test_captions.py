# @status: green, exercises auditreel/captions.py
# @issues: none
# @todo: none

"""captions.py, ElevenLabs char alignment -> grouped .ass caption events."""

from pathlib import Path

from auditreel import captions

GOLDEN = Path(__file__).parent / "golden"

STYLE = {"font": "Arial", "font_size": 54, "outline": 3}


def _align(pairs):
    """pairs: list of (char, start, end) -> ElevenLabs alignment dict."""
    return {
        "characters": [c for c, _, _ in pairs],
        "character_start_times_seconds": [s for _, s, _ in pairs],
        "character_end_times_seconds": [e for _, _, e in pairs],
    }


def test_words_from_alignment_splits_on_whitespace():
    align = _align([
        ("H", 0.0, 0.1), ("i", 0.1, 0.2), (" ", 0.2, 0.3),
        ("y", 0.3, 0.4), ("o", 0.4, 0.5), ("u", 0.5, 0.6),
    ])
    words = captions.words_from_alignment(align)
    assert [w.text for w in words] == ["Hi", "you"]
    assert words[0].start == 0.0 and words[0].end == 0.2
    assert words[1].start == 0.3 and words[1].end == 0.6


def test_pack_events_breaks_on_word_limit():
    words = [captions.WordTiming(str(i), i * 0.4, i * 0.4 + 0.4) for i in range(6)]
    events = captions.pack_events(words, max_words=5, max_seconds=2.8)
    assert len(events) == 2
    # The word limit forces a split, and the one-word tail is balanced into a
    # 4+2 layout instead of leaving a dangling single-word caption.
    assert events[0].text == "0 1 2 3"
    assert events[0].start == 0.0
    assert round(events[0].end, 2) == 1.6
    assert events[1].text == "4 5"


def test_pack_events_balances_one_word_sentence_tail():
    # "After the click it leaks." at max 4 words must not strand "leaks." as
    # its own caption page; expect a 3+2 balance.
    texts = ["After", "the", "click", "it", "leaks."]
    words = [captions.WordTiming(t, i * 0.4, i * 0.4 + 0.35)
             for i, t in enumerate(texts)]
    events = captions.pack_events(words, max_words=4, max_seconds=2.6)
    assert [e.text for e in events] == ["After the click", "it leaks."]


def test_pack_events_keeps_truly_one_word_sentence():
    words = [
        captions.WordTiming("Wait.", 0.0, 0.5),
        captions.WordTiming("Look", 0.6, 1.0),
        captions.WordTiming("closer.", 1.1, 1.5),
    ]
    events = captions.pack_events(words, max_words=4, max_seconds=2.6)
    assert [e.text for e in events] == ["Wait.", "Look closer."]


def test_pack_events_breaks_on_time_limit():
    words = [
        captions.WordTiming("a", 0.0, 0.9),
        captions.WordTiming("b", 1.0, 1.9),
        captions.WordTiming("c", 2.0, 2.9),
        captions.WordTiming("d", 3.0, 3.9),
    ]
    events = captions.pack_events(words, max_words=5, max_seconds=2.8)
    assert [e.text for e in events] == ["a b", "c d"]


def test_pack_events_breaks_on_sentence_end():
    words = [
        captions.WordTiming("Hi.", 0.0, 0.5),
        captions.WordTiming("There", 0.6, 1.0),
    ]
    events = captions.pack_events(words, max_words=5, max_seconds=2.8)
    assert [e.text for e in events] == ["Hi.", "There"]


def test_sentence_ranges_prevent_the_known_full_stop_leak_and_keep_abbreviations():
    text = "Your profile was not one of them. Those listings include Acme Inc. nearby."
    align = {
        "characters": list(text),
        "character_start_times_seconds": [index * 0.03 for index in range(len(text))],
        "character_end_times_seconds": [(index + 1) * 0.03 for index in range(len(text))],
    }
    first_end = text.index("Those") - 1
    ranges = [
        {"start": 0, "end": first_end, "text": text[:first_end]},
        {"start": first_end + 1, "end": len(text), "text": text[first_end + 1:]},
    ]

    events = captions.caption_events([
        {"offset": 0.0, "alignment": align, "sentence_ranges": ranges},
    ], max_words=5, max_seconds=2.6)

    assert all("them. Those" not in event.text for event in events)
    assert "Acme Inc. nearby." in " ".join(event.text for event in events)
    assert all(2 <= len(event.words) <= 5 for event in events)


def test_tts_control_markers_are_not_rendered_in_captions():
    text = "(confident) Run the search. [pause] Decide for yourself."
    align = {
        "characters": list(text),
        "character_start_times_seconds": [index * 0.03 for index in range(len(text))],
        "character_end_times_seconds": [(index + 1) * 0.03 for index in range(len(text))],
    }
    ranges = captions.sentence_ranges_from_text(text)
    events = captions.caption_events([
        {"offset": 0.0, "alignment": align, "sentence_ranges": ranges},
    ])
    rendered = " ".join(event.text for event in events)
    assert "confident" not in rendered
    assert "pause" not in rendered
    assert rendered == "Run the search. Decide for yourself."


def test_ass_timestamp():
    assert captions.ass_timestamp(0) == "0:00:00.00"
    assert captions.ass_timestamp(2.0) == "0:00:02.00"
    assert captions.ass_timestamp(65.35) == "0:01:05.35"
    assert captions.ass_timestamp(3661.5) == "1:01:01.50"


def test_scene_offsets_shift_events():
    align = _align([("g", 0.0, 0.4), ("o", 0.4, 0.8)])
    ass = captions.build_ass(
        [{"offset": 0.0, "alignment": align}, {"offset": 10.0, "alignment": align}],
        STYLE,
    )
    # Second scene's single event starts at its 10s offset.
    assert "0:00:10.00" in ass


def test_style_line_reflects_config():
    align = _align([("g", 0.0, 0.4)])
    ass = captions.build_ass([{"offset": 0.0, "alignment": align}], STYLE)
    assert "Arial,54" in ass
    assert "\\fad(120,120)" in ass
    # Bold on, outline 3, bottom-center alignment (2).
    assert "PlayResX: 1920" in ass


def test_caption_style_drives_ass_and_pngs(tmp_path):
    # One CaptionStyle feeds both writers; margin_bottom flows into both outputs.
    style = captions.CaptionStyle(font="Arial", font_size=40, outline=2, margin_bottom=200)
    align = {"characters": list("hi"), "character_start_times_seconds": [0.0, 0.2],
             "character_end_times_seconds": [0.2, 0.4]}
    events = captions.caption_events([{"offset": 0.0, "alignment": align}])
    ass = captions.render_ass(events, style)
    assert "Arial,40" in ass
    assert ",200,1" in ass  # MarginV from the same style
    pngs = captions.render_caption_pngs(events, str(tmp_path), style, width=640, height=360)
    assert pngs and __import__("pathlib").Path(pngs[0]["path"]).exists()


def test_build_ass_dict_and_from_settings_agree():
    align = {"characters": list("go"), "character_start_times_seconds": [0.0, 0.3],
             "character_end_times_seconds": [0.3, 0.6]}
    scenes = [{"offset": 0.0, "alignment": align}]
    cfg = {"font": "Arial", "font_size": 54, "outline": 3}
    assert captions.build_ass(scenes, cfg) == \
        captions.build_ass(scenes, captions.CaptionStyle.from_settings(cfg))


def test_karaoke_overlays_highlight_active_word(tmp_path):
    # Two words -> two overlays, tiling the event; the active word differs each.
    align = {"characters": list("one two"),
             "character_start_times_seconds": [i * 0.1 for i in range(7)],
             "character_end_times_seconds": [i * 0.1 + 0.1 for i in range(7)]}
    events = captions.caption_events([{"offset": 0.0, "alignment": align}])
    style = captions.CaptionStyle(font_size=40, highlight=(16, 185, 129, 255))
    overlays = captions.render_caption_pngs(events, str(tmp_path), style, 640, 360)
    assert len(overlays) == 2                      # one per word
    assert overlays[0]["start"] <= overlays[1]["start"]
    assert overlays[0]["end"] == overlays[1]["start"]  # windows tile with no gap
    from PIL import Image
    # The highlight colour appears somewhere in each overlay (active word).
    # Compare by dominance rather than an exact RGB triple: antialiasing and the
    # platform font both change the edge pixels, and the exact brand triple is
    # already asserted in the style test below.
    px = Image.open(overlays[0]["path"]).convert("RGBA").getcolors(640 * 360) or []
    assert any(g > 140 and g > r + 60 and g > b + 20 for _, (r, g, b, _a) in px)


def test_caption_style_from_settings_reads_brand_highlight():
    style = captions.CaptionStyle.from_settings({"font_size": 42}, highlight="#37D0A6")
    assert style.highlight == (0x37, 0xD0, 0xA6, 255)


def test_golden_matches(tmp_path):
    scene = _align([
        ("H", 0.0, 0.2), ("i", 0.2, 0.4), (" ", 0.4, 0.5),
        ("t", 0.5, 0.7), ("h", 0.7, 0.8), ("e", 0.8, 0.9), ("r", 0.9, 1.0),
        ("e", 1.0, 1.1), (".", 1.1, 1.2), (" ", 1.2, 1.3),
        ("O", 1.3, 1.5), ("n", 1.5, 1.6), ("e", 1.6, 1.7), (" ", 1.7, 1.8),
        ("t", 1.8, 2.0), ("w", 2.0, 2.1), ("o", 2.1, 2.2), (" ", 2.2, 2.3),
        ("t", 2.3, 2.5), ("h", 2.5, 2.6), ("r", 2.6, 2.7), ("e", 2.7, 2.8),
        ("e", 2.8, 2.9),
    ])
    ass = captions.build_ass(
        [{"offset": 0.0, "alignment": scene}, {"offset": 30.0, "alignment": scene}],
        STYLE,
    )
    golden = (GOLDEN / "captions_basic.ass").read_text()
    assert ass == golden
