# @status: green, covered by tests/test_captions.py (+ golden file)
# @issues: none
# @todo: none

"""Turn per-scene ElevenLabs character alignment into caption events, a .ass
subtitle file, and burn-ready PNG overlays.

The core (``words_from_alignment`` / ``pack_events`` / ``build_ass``) is pure and
deterministic: character timings fold into words, words pack into short events
(at most 5 words and 2.8 seconds each, never spanning a sentence break), and each
scene shifts by its offset in the concatenated timeline. Style is bold white with
a 3px black outline in the lower third.

The ``.ass`` is the canonical caption artifact (and the golden-tested output).
Because the local ffmpeg is a minimal build with neither libass nor drawtext,
``render_caption_pngs`` also rasterizes each event to a transparent overlay PNG so
compose can burn captions with the ``overlay`` filter it does have.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

_SENTENCE_END = (".", "!", "?")
_CONTROL_MARKER = re.compile(r"^(?:\([^)]{1,40}\)|\[[^]]{1,40}\])$")
_ABBREVIATIONS = {"inc.", "llc.", "ltd.", "co.", "dr.", "mr.", "mrs.", "st.", "vs.", "u.s."}


def _hex_rgba(value, default):
    """'#10b981' or (r,g,b,a) -> (r,g,b,a)."""
    if isinstance(value, (tuple, list)):
        return tuple(value)
    if isinstance(value, str) and value.startswith("#") and len(value) >= 7:
        r, g, b = (int(value[i:i + 2], 16) for i in (1, 3, 5))
        return (r, g, b, 255)
    return default


@dataclass(frozen=True)
class CaptionStyle:
    """Single source of caption styling, consumed by BOTH the .ass writer and
    the PNG overlay renderer so the two never drift.

    The PNG path is the real deliverable: a modern sans on a rounded semi-
    transparent dark pill, sentence case, with the currently-spoken word
    highlighted (word-level karaoke off the real char timestamps)."""
    font: str = "SF Pro"
    font_size: int = 42
    outline: int = 2               # .ass outline only; the PNG uses the pill
    margin_bottom: int = 96        # px from the bottom, inside the safe area
    wrap_frac: float = 0.9
    fade_ms: int = 120
    bold: bool = True
    fill: tuple = (255, 255, 255, 255)      # RGBA text
    outline_fill: tuple = (0, 0, 0, 255)    # RGBA .ass outline
    font_path: str | None = None
    max_words: int = 4
    max_seconds: float = 2.6
    # Pill + karaoke (PNG path).
    pill_color: tuple = (0, 0, 0, 140)      # rgba(0,0,0,0.55)
    pill_radius: int = 16
    pill_pad_x: int = 30
    pill_pad_y: int = 14
    word_gap: int = 14
    highlight: tuple = (16, 185, 129, 255)  # #10b981 brand green

    @classmethod
    def from_settings(cls, cfg, highlight=None):
        cfg = cfg or {}
        return cls(
            font=cfg.get("font", "SF Pro"),
            font_size=cfg.get("font_size", 42),
            outline=cfg.get("outline", 2),
            margin_bottom=cfg.get("margin_v", 96),
            max_words=cfg.get("max_words", 4),
            max_seconds=cfg.get("max_seconds", 2.6),
            highlight=_hex_rgba(highlight, (16, 185, 129, 255)),
        )


def _as_style(style) -> CaptionStyle:
    return style if isinstance(style, CaptionStyle) else CaptionStyle.from_settings(style)


def _ass_colour(rgba) -> str:
    """PIL RGBA -> ASS &HAABBGGRR (ASS alpha is inverted: 00 = opaque)."""
    r, g, b, a = rgba
    return f"&H{255 - a:02X}{b:02X}{g:02X}{r:02X}"


@dataclass(frozen=True)
class WordTiming:
    text: str
    start: float
    end: float


@dataclass(frozen=True)
class CaptionEvent:
    text: str
    start: float
    end: float
    words: tuple = ()   # the constituent WordTimings, for word-level karaoke


def words_from_alignment(alignment) -> list[WordTiming]:
    """Fold character-level timings into whitespace-delimited words."""
    chars = alignment["characters"]
    starts = alignment["character_start_times_seconds"]
    ends = alignment["character_end_times_seconds"]

    words: list[WordTiming] = []
    buf: list[str] = []
    w_start = None
    w_end = None
    for ch, cs, ce in zip(chars, starts, ends):
        if ch.isspace():
            if buf:
                words.append(WordTiming("".join(buf), w_start, w_end))
                buf, w_start, w_end = [], None, None
            continue
        if not buf:
            w_start = cs
        buf.append(ch)
        w_end = ce
    if buf:
        words.append(WordTiming("".join(buf), w_start, w_end))
    return words


def sentence_ranges_from_text(text: str) -> list[dict]:
    """Return explicit, end-exclusive sentence ranges for fallback callers.

    Campaign manifests pass model-authored ranges directly. This conservative
    parser exists for legacy scenes and deliberately keeps common business
    abbreviations inside their sentence.
    """
    ranges: list[dict] = []
    start = 0
    for match in re.finditer(r"[.!?](?=\s|$)", text):
        token_start = text.rfind(" ", start, match.end()) + 1
        token = text[token_start:match.end()].casefold()
        if token in _ABBREVIATIONS:
            continue
        end = match.end()
        if text[start:end].strip():
            ranges.append({"start": start, "end": end, "text": text[start:end].strip()})
        start = end
        while start < len(text) and text[start].isspace():
            start += 1
    if text[start:].strip():
        ranges.append({"start": start, "end": len(text), "text": text[start:].strip()})
    return ranges


def _alignment_slice(alignment: dict, start: int, end: int) -> dict:
    return {
        "characters": list(alignment["characters"])[start:end],
        "character_start_times_seconds": list(alignment["character_start_times_seconds"])[start:end],
        "character_end_times_seconds": list(alignment["character_end_times_seconds"])[start:end],
    }


def _without_control_markers(words: list[WordTiming]) -> list[WordTiming]:
    return [word for word in words if not _CONTROL_MARKER.fullmatch(word.text)]


def _pack_one_sentence(words: list[WordTiming], max_words: int,
                       max_seconds: float) -> list[CaptionEvent]:
    if not words:
        return []
    groups: list[list[WordTiming]] = []
    current: list[WordTiming] = []
    for word in words:
        if current and (
            len(current) >= max_words
            or word.end - current[0].start > max_seconds
        ):
            groups.append(current)
            current = []
        current.append(word)
    if current:
        groups.append(current)
    # Avoid a one-word tail by balancing it with the preceding caption. A truly
    # one-word sentence is the only permitted orphan.
    if len(groups) > 1 and len(groups[-1]) == 1 and len(groups[-2]) > 2:
        groups[-1].insert(0, groups[-2].pop())
    return [CaptionEvent(
        " ".join(word.text for word in group),
        group[0].start,
        group[-1].end,
        tuple(group),
    ) for group in groups]


def pack_events(words, max_words=4, max_seconds=2.6) -> list[CaptionEvent]:
    """Greedily pack words into caption events under the word/time limits,
    flushing at sentence boundaries so a caption never straddles a full stop.
    One-word tails are balanced into the preceding caption; a truly one-word
    sentence is the only permitted orphan. Each event keeps its constituent
    words for word-level karaoke."""
    events: list[CaptionEvent] = []
    sentence: list[WordTiming] = []
    for word in words:
        sentence.append(word)
        if word.text.endswith(_SENTENCE_END):
            events.extend(_pack_one_sentence(sentence, max_words, max_seconds))
            sentence = []
    events.extend(_pack_one_sentence(sentence, max_words, max_seconds))
    return events


def ass_timestamp(seconds) -> str:
    """Seconds -> ASS ``H:MM:SS.cs`` (centisecond precision)."""
    total_cs = int(round(seconds * 100))
    cs = total_cs % 100
    total_s = total_cs // 100
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _header(style: CaptionStyle) -> str:
    primary = _ass_colour(style.fill)
    outline_c = _ass_colour(style.outline_fill)
    bold = -1 if style.bold else 0
    return "\n".join([
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        # Bottom-center (Alignment 2); MarginV lifts it into the lower third.
        f"Style: Caption,{style.font},{style.font_size},{primary},{primary},"
        f"{outline_c},&H64000000,{bold},0,0,0,100,100,0,0,1,{style.outline},0,2,"
        f"120,120,{style.margin_bottom},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text",
    ])


def _escape(text) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def render_ass(events, style) -> str:
    """Render already-offset events to a full .ass document."""
    style = _as_style(style)
    fade = f"{{\\fad({style.fade_ms},{style.fade_ms})}}"
    lines = [_header(style)]
    for ev in events:
        lines.append(
            f"Dialogue: 0,{ass_timestamp(ev.start)},{ass_timestamp(ev.end)},"
            f"Caption,,0,0,0,,{fade}{_escape(ev.text)}"
        )
    return "\n".join(lines) + "\n"


def caption_events(scenes, max_words=4, max_seconds=2.6,
                   sentence_gap_seconds: float = 0.0) -> list[CaptionEvent]:
    """Per-scene alignments -> globally-offset caption events.

    ``scenes`` is a list of ``{"offset": float, "alignment": {...}}``; events are
    packed per scene (never across a scene boundary) then shifted by the offset,
    words included so karaoke timing stays aligned.
    """
    all_events: list[CaptionEvent] = []
    for scene in scenes:
        offset = scene["offset"]
        alignment = scene["alignment"]
        ranges = scene.get("sentence_ranges")
        if ranges:
            sentence_events: list[list[CaptionEvent]] = []
            for sentence in ranges:
                words = _without_control_markers(words_from_alignment(
                    _alignment_slice(alignment, int(sentence["start"]), int(sentence["end"]))
                ))
                sentence_events.append(_pack_one_sentence(words, max_words, max_seconds))
            if sentence_gap_seconds > 0:
                for current, following in zip(sentence_events, sentence_events[1:]):
                    if not current or not following:
                        continue
                    latest_end = following[0].start - sentence_gap_seconds
                    terminal = current[-1]
                    if terminal.end > latest_end and latest_end > terminal.start:
                        words = list(terminal.words)
                        if words:
                            words[-1] = WordTiming(
                                words[-1].text, words[-1].start,
                                max(words[-1].start + .01, latest_end),
                            )
                        current[-1] = CaptionEvent(
                            terminal.text, terminal.start, latest_end, tuple(words)
                        )
            local_events = [event for group in sentence_events for event in group]
        else:
            words = _without_control_markers(words_from_alignment(alignment))
            local_events = pack_events(words, max_words, max_seconds)
        for ev in local_events:
            shifted = tuple(WordTiming(w.text, w.start + offset, w.end + offset)
                            for w in ev.words)
            all_events.append(CaptionEvent(
                ev.text, ev.start + offset, ev.end + offset, shifted))
    return all_events


def build_ass(scenes, style, max_words=4, max_seconds=2.6) -> str:
    """Build the full .ass from per-scene alignments."""
    return render_ass(caption_events(scenes, max_words, max_seconds), style)


_FONT_CANDIDATES = (
    "/System/Library/Fonts/SFNS.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    # Linux/CI fallbacks. A real outline font keeps karaoke text legible and
    # testable; the built-in bitmap fallback has no solid glyph interiors.
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
)


def _load_font(font_path, size):
    from PIL import ImageFont

    for candidate in [font_path, *_FONT_CANDIDATES]:
        if candidate and os.path.exists(candidate):
            try:
                font = ImageFont.truetype(candidate, size)
            except OSError:
                continue
            try:  # prefer a semibold instance of a variable font (SF Pro)
                for name in (b"Semibold", b"Bold", b"Medium"):
                    if name in font.get_variation_names():
                        font.set_variation_by_name(name)
                        break
            except (OSError, AttributeError, ValueError):
                pass
            return font
    return ImageFont.load_default()


def _karaoke_windows(ev):
    """Per-word [start, end) windows that tile the event with no gaps (each word
    holds until the next begins; the last holds to the event end)."""
    words = list(ev.words) or [WordTiming(ev.text, ev.start, ev.end)]
    windows = []
    for i, w in enumerate(words):
        start = w.start if i > 0 else ev.start
        end = words[i + 1].start if i + 1 < len(words) else ev.end
        windows.append((w, max(start, ev.start), max(end, start + 0.01)))
    return windows


def render_caption_pngs(events, out_dir, style=None, width=1920, height=1080):
    """Render word-level karaoke caption overlays: a rounded semi-transparent
    pill, sentence-case text, with the active word in the brand highlight colour.

    One PNG per (event, active-word) tiled by ``_karaoke_windows``; returns
    ``[{path, start, end}, ...]`` for compose's timed overlays.
    """
    from PIL import Image, ImageDraw

    style = _as_style(style) if style is not None else CaptionStyle()
    os.makedirs(out_dir, exist_ok=True)
    font = _load_font(style.font_path, style.font_size)
    ascent, descent = font.getmetrics()
    text_h = ascent + descent
    out = []

    for ei, ev in enumerate(events):
        tokens = [w.text for w in ev.words] or ev.text.split()
        # Measure each token and lay them out on one centered line.
        probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        widths = [probe.textlength(tok, font=font) for tok in tokens]
        text_w = sum(widths) + style.word_gap * (len(tokens) - 1)
        pill_w = int(text_w + 2 * style.pill_pad_x)
        pill_h = int(text_h + 2 * style.pill_pad_y)
        pill_x = (width - pill_w) // 2
        pill_y = height - style.margin_bottom - pill_h
        text_x0 = pill_x + style.pill_pad_x
        text_y = pill_y + style.pill_pad_y

        for wi, (word, w_start, w_end) in enumerate(_karaoke_windows(ev)):
            img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle(
                [pill_x, pill_y, pill_x + pill_w, pill_y + pill_h],
                radius=style.pill_radius, fill=style.pill_color)
            x = text_x0
            for ti, tok in enumerate(tokens):
                colour = style.highlight if ti == wi else style.fill
                draw.text((x, text_y), tok, font=font, fill=colour)
                x += widths[ti] + style.word_gap
            path = os.path.join(out_dir, f"cap_{ei:03d}_{wi:02d}.png")
            img.save(path)
            out.append({"path": path, "start": w_start, "end": w_end})
    return out
