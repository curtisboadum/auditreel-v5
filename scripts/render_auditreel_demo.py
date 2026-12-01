#!/usr/bin/env python3
# @status: green, exercised by manual runs (out/auditreel-fictional-demo-*)
# @issues: none
# @todo: none

"""Render a clearly disclosed AuditReel product demo from fictional data.

This command never opens Google, consumes a live prospect, or creates an
outreach-ready artifact. It exercises the locked Fish voice and editorial
shape while keeping a persistent synthetic-evidence disclosure on screen.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from auditreel import campaign, config, pipeline, qa, tts
from auditreel.stage_chain import AuditReelChain


ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT, FPS = 1280, 720, 30
VOICE_ID = "22222222222222222222222222222222"
VOICE_MODEL = "s2.1-pro-free"
QUERY = "sign company Harbor City Texas"

BEATS = OrderedDict([
    ("typed_search", (
        "I ran one standardized search: sign company Harbor City Texas. This is "
        "an AuditReel demonstration built on fictional business data. Watch the "
        "ordered results load."
    )),
    ("local_results", (
        "Harborline Signs appears in position eight, below the initial listings,"
    )),
    ("rank_reveal", (
        "with four point five stars and twenty reviews."
    )),
    ("review_website_proof", (
        "Gulf Coast Signworks appears above it with one hundred and fourteen reviews. "
        "That creates a ninety four review gap. The detail panel shows directions, "
        "save, and call. Because the Website action is missing,"
    )),
    ("first_test", (
        "the first test is clear: strengthen the listing and publish a focused "
        "service page before buying more traffic."
    )),
    ("contrarian_cta", (
        "This transparent demo is not live evidence and is not approved for "
        "outreach. Now repeat the same search and judge the result yourself. "
        "If the position and profile look strong, leave everything alone; if "
        "not, reply show me and I will outline the first three changes."
    )),
])

CAPTION_PHRASES = [
    "I ran one", "standardized search:", "sign company", "Harbor City Texas.",
    "This is an", "AuditReel demonstration", "built on fictional", "business data.",
    "Watch the ordered", "results load.",
    "Harborline Signs appears", "in position eight,", "below the initial listings,",
    "with four point five", "stars and twenty reviews.",
    "Gulf Coast Signworks", "appears above it", "with one hundred",
    "and fourteen reviews.", "That creates a", "ninety four review gap.",
    "The detail panel", "shows directions, save,", "and call.",
    "Because the Website", "action is missing,", "the first test", "is clear:",
    "strengthen the listing", "and publish a", "focused service page",
    "before buying more traffic.", "This transparent demo", "is not live evidence",
    "and is not", "approved for outreach.", "Now repeat the", "same search and",
    "judge the result yourself.", "If the position", "and profile look strong,",
    "leave everything alone;", "if not, reply", "show me and", "I will outline",
    "the first three changes.",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value: dict | list) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True))
    return path


def ffprobe(path: Path) -> dict:
    process = subprocess.run([
        "ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path),
    ], capture_output=True, text=True, check=True, timeout=120)
    return json.loads(process.stdout)


def duration(path: Path) -> float:
    return float(ffprobe(path)["format"]["duration"])


def font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        "/System/Library/Fonts/SFNSDisplay-Bold.otf" if bold else
        "/System/Library/Fonts/SFNS.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).is_file():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def ease(value: float) -> float:
    value = max(0.0, min(1.0, value))
    return value * value * (3 - 2 * value)


def words(text: str) -> list[re.Match]:
    return list(re.finditer(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)?", text))


def group_sizes(count: int) -> list[int]:
    if count <= 4:
        return [count]
    groups: list[int] = []
    remaining = count
    while remaining > 4:
        size = 4 if remaining in {8, 11} else 3
        groups.append(size)
        remaining -= size
    if remaining == 1:
        groups[-1] -= 1
        remaining += 1
    groups.append(remaining)
    if any(value < 2 or value > 4 for value in groups):
        raise RuntimeError("caption grouping escaped the two-to-four-word contract")
    return groups


def timeline(text: str, alignment: dict) -> tuple[list[dict], dict[str, tuple[float, float]]]:
    starts = alignment["character_start_times_seconds"]
    ends = alignment["character_end_times_seconds"]
    captions: list[dict] = []
    cursor = 0
    caption_words = []
    for phrase in CAPTION_PHRASES:
        first = text.find(phrase, cursor)
        if first < 0:
            raise RuntimeError(f"caption phrase does not match narration: {phrase!r}")
        last = first + len(phrase) - 1
        phrase_words = words(phrase)
        if not 2 <= len(phrase_words) <= 4 or len(phrase) > 32:
            raise RuntimeError(f"caption phrase escaped its contract: {phrase!r}")
        first += phrase_words[0].start()
        last = first + phrase_words[-1].end() - phrase_words[0].start() - 1
        captions.append({
            "start_seconds": max(0.0, float(starts[first]) - 0.02),
            "end_seconds": float(ends[last]) + 0.06,
            "text": phrase,
            "sentence_index": len(re.findall(r"[.!?]", text[:first])),
        })
        caption_words.extend(item.group().casefold() for item in phrase_words)
        cursor = first + len(phrase) - phrase_words[0].start()
    if caption_words != [item.group().casefold() for item in words(text)]:
        raise RuntimeError("hand-authored captions do not cover the exact narration")

    ranges: dict[str, tuple[float, float]] = {}
    cursor = 0
    for index, (key, beat) in enumerate(BEATS.items()):
        begin = cursor
        finish = begin + len(beat)
        beat_words = words(text[begin:finish])
        first = begin + beat_words[0].start()
        last = begin + beat_words[-1].end() - 1
        start_time = 0.0 if index == 0 else float(starts[first])
        ranges[key] = (start_time, float(ends[last]))
        cursor = finish + 1
    return captions, ranges


def rounded(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], radius: int,
            fill, outline=None, width: int = 1) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def label(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, size: int,
          fill, *, bold: bool = False, anchor=None) -> None:
    draw.text(xy, text, font=font(size, bold=bold), fill=fill, anchor=anchor)


def draw_browser_chrome(draw: ImageDraw.ImageDraw, query: str) -> None:
    rounded(draw, (42, 72, 1238, 595), 24, "#F7F9FB", "#26313D", 2)
    draw.rectangle((42, 72, 1238, 128), fill="#E8EDF2")
    draw.ellipse((66, 94, 78, 106), fill="#FF6B6B")
    draw.ellipse((87, 94, 99, 106), fill="#F4C95D")
    draw.ellipse((108, 94, 120, 106), fill="#59D18C")
    rounded(draw, (180, 86, 1102, 115), 14, "#FFFFFF", "#CFD8E1")
    label(draw, (204, 92), query, 16, "#25313D")
    rounded(draw, (1115, 86, 1212, 115), 14, "#DDF7EF")
    label(draw, (1163, 101), "DEMO", 13, "#167A60", bold=True, anchor="mm")


def draw_result(draw: ImageDraw.ImageDraw, y: int, name: str, rating: str,
                reviews: str, position: int, *, target: bool = False,
                alpha: int = 255) -> None:
    fill = (225, 250, 242, alpha) if target else (255, 255, 255, alpha)
    outline = (55, 208, 166, alpha) if target else (215, 222, 229, alpha)
    rounded(draw, (68, y, 518, y + 79), 15, fill, outline, 3 if target else 1)
    rounded(draw, (84, y + 17, 118, y + 51), 10,
            (55, 208, 166, alpha) if target else (223, 229, 235, alpha))
    label(draw, (101, y + 34), str(position), 14,
          (10, 42, 34, alpha) if target else (85, 97, 110, alpha),
          bold=True, anchor="mm")
    label(draw, (134, y + 12), name, 17, (26, 35, 44, alpha), bold=True)
    label(draw, (134, y + 41), f"★ {rating}  ·  {reviews} reviews", 14,
          (92, 104, 117, alpha))


def draw_map(draw: ImageDraw.ImageDraw, opacity: int = 255) -> None:
    draw.rectangle((545, 129, 1237, 594), fill=(231, 235, 229, opacity))
    for offset in range(-120, 760, 120):
        draw.line((545 + offset, 594, 780 + offset, 129), fill=(255, 255, 255, opacity), width=8)
    for y in (190, 290, 410, 515):
        draw.line((545, y, 1237, y + 30), fill=(255, 255, 255, opacity), width=6)
    for x, y, value in ((650, 228, "5"), (824, 352, "6"), (1028, 262, "7"),
                        (1110, 466, "8")):
        draw.ellipse((x - 17, y - 17, x + 17, y + 17), fill=(35, 83, 73, opacity))
        label(draw, (x, y), value, 13, (255, 255, 255, opacity), bold=True, anchor="mm")


def draw_caption(draw: ImageDraw.ImageDraw, caption: dict | None) -> None:
    if caption is None:
        return
    text = caption["text"]
    face = font(33, bold=True)
    bounds = draw.textbbox((0, 0), text, font=face)
    width = bounds[2] - bounds[0]
    x = WIDTH // 2
    rounded(draw, (x - width // 2 - 25, 627, x + width // 2 + 25, 684), 17,
            (7, 11, 16, 238), (255, 255, 255, 32))
    draw.text((x, 655), text, font=face, fill="#F5F8FA", anchor="mm")


def draw_watermarks(draw: ImageDraw.ImageDraw) -> None:
    rounded(draw, (24, 20, 232, 52), 10, (11, 17, 23, 230), (55, 208, 166, 85))
    label(draw, (38, 29), "AUDITREEL  •  DEMO", 14, "#8FE5CD", bold=True)
    rounded(draw, (928, 20, 1256, 52), 10, (87, 39, 26, 235), (231, 183, 95, 100))
    label(draw, (1092, 36), "FICTIONAL DATA  •  NOT LIVE EVIDENCE", 13,
          "#FFDFA3", bold=True, anchor="mm")


def draw_typed_search(draw: ImageDraw.ImageDraw, t: float, progress: float) -> None:
    draw_browser_chrome(draw, "")
    label(draw, (640, 215), "One search decides who gets the call", 32,
          "#17212B", bold=True, anchor="mm")
    label(draw, (640, 258), "STANDARDIZED SEARCH  •  PRODUCT SIMULATION", 14,
          "#5D6B79", bold=True, anchor="mm")
    rounded(draw, (244, 314, 1036, 383), 25, "#FFFFFF", "#37D0A6", 3)
    typed = QUERY[:round(len(QUERY) * max(0, min(1, (progress - .06) / .42)))]
    label(draw, (281, 335), typed, 26, "#1C2732")
    if int(t * 2) % 2 == 0:
        x = 282 + draw.textlength(typed, font=font(26))
        draw.line((x, 334, x, 366), fill="#37D0A6", width=3)
    rounded(draw, (472, 424, 808, 478), 18, "#163E34")
    label(draw, (640, 451), "RUN DEMO SEARCH", 16, "#A8F0DA", bold=True, anchor="mm")
    if progress > .72:
        load = ease((progress - .72) / .28)
        rounded(draw, (380, 505, 900, 548), 14, "#EAF2F5")
        rounded(draw, (392, 518, 392 + round(496 * load), 535), 8, "#37D0A6")
        label(draw, (640, 574), "Loading standardized results…", 14,
              "#52616E", anchor="mm")


def draw_local_results(draw: ImageDraw.ImageDraw, progress: float) -> None:
    draw_browser_chrome(draw, QUERY)
    draw_map(draw)
    label(draw, (75, 145), "Below the initial cards", 18, "#26313D", bold=True)
    slide = round((1 - progress) * 30)
    draw_result(draw, 157 + slide, "Metro Sign Lab", "4.4", "48", 5)
    draw_result(draw, 245 + slide, "Seabreeze Graphics", "4.3", "34", 6)
    draw_result(draw, 333 + slide, "Bayfront Displays", "4.2", "28", 7)
    draw_result(draw, 421 + slide, "Harborline Signs", "4.5", "20", 8, target=True)


def draw_rank_reveal(draw: ImageDraw.ImageDraw, t: float, progress: float) -> None:
    draw_browser_chrome(draw, QUERY)
    draw_map(draw)
    label(draw, (75, 145), "Below the initial cards", 18, "#26313D", bold=True)
    scroll = round(52 * progress)
    draw_result(draw, 165 - scroll, "Metro Sign Lab", "4.4", "48", 5)
    draw_result(draw, 253 - scroll, "Seabreeze Graphics", "4.3", "34", 6)
    draw_result(draw, 341 - scroll, "Bayfront Displays", "4.2", "28", 7)
    draw_result(draw, 429 - scroll, "Harborline Signs", "4.5", "20", 8, target=True)
    pulse = 5 + round(4 * math.sin(t * 5))
    draw.rounded_rectangle((61 - pulse, 421 - scroll - pulse,
                            525 + pulse, 516 - scroll + pulse), radius=20,
                           outline=(55, 208, 166, 110), width=4)


def draw_review_proof(draw: ImageDraw.ImageDraw, progress: float) -> None:
    draw_browser_chrome(draw, QUERY)
    draw.rectangle((43, 129, 1237, 594), fill="#F7F9FB")
    if progress < .38:
        label(draw, (82, 158), "Position receipt", 20, "#26313D", bold=True)
        label(draw, (82, 190), "The competitor is visibly above the target", 15, "#6B7783")
        draw_result(draw, 228, "Gulf Coast Signworks", "4.8", "114", 1)
        draw.line((292, 312, 292, 382), fill="#E7B75F", width=4)
        draw.polygon(((284, 372), (300, 372), (292, 384)), fill="#E7B75F")
        draw_result(draw, 392, "Harborline Signs", "4.5", "20", 8, target=True)
        label(draw, (760, 310), "1", 76, "#C28E31", bold=True, anchor="mm")
        label(draw, (760, 365), "appears above", 17, "#6D7780", anchor="mm")
        label(draw, (1012, 310), "8", 76, "#1A8C70", bold=True, anchor="mm")
        label(draw, (1012, 365), "target position", 17, "#6D7780", anchor="mm")
    else:
        compare = ease(min(1, (progress - .36) / .10))
        label(draw, (82, 158), "Review comparison", 20, "#26313D", bold=True)
        label(draw, (82, 210), "Gulf Coast Signworks", 16, "#27333E")
        rounded(draw, (282, 208, 282 + round(728 * compare), 236), 14, "#E7B75F")
        if compare > .78:
            label(draw, (1025, 222), "114", 16, "#27333E", bold=True, anchor="lm")
        label(draw, (82, 268), "Harborline Signs", 16, "#27333E")
        rounded(draw, (282, 266, 282 + round(128 * compare), 294), 14, "#37D0A6")
        if compare > .78:
            label(draw, (425, 280), "20", 16, "#27333E", bold=True, anchor="lm")
        if progress > .43:
            rounded(draw, (82, 326, 466, 380), 17, "#17212B")
            label(draw, (274, 353), "94-REVIEW VISIBILITY GAP", 15,
                  "#F5D18A", bold=True, anchor="mm")
        if progress > .57:
            label(draw, (82, 420), "Harborline detail actions", 16,
                  "#64717E", bold=True)
            for index, action in enumerate(("Directions", "Save", "Call")):
                x = 82 + index * 126
                rounded(draw, (x, 452, x + 108, 494), 14, "#E2F6F0", "#A6DCCA")
                label(draw, (x + 54, 473), action, 14, "#186A56",
                      bold=True, anchor="mm")
        if progress > .84:
            rounded(draw, (476, 452, 717, 494), 14, "#FFF5DE", "#E7B75F")
            label(draw, (596, 473), "Website action absent", 14,
                  "#7D5919", bold=True, anchor="mm")


def draw_first_test(draw: ImageDraw.ImageDraw, progress: float) -> None:
    label(draw, (640, 125), "THE FIRST TEST", 14, "#81E5C7", bold=True, anchor="mm")
    label(draw, (640, 170), "Fix the profile before buying more traffic", 32,
          "#F4F6F8", bold=True, anchor="mm")
    cards = [
        ("01", "Strengthen the listing", "Make the service and location unmistakable."),
        ("02", "Publish one focused page", "Give visitors a clear next step."),
        ("03", "Measure the same query", "Compare visibility before and after."),
    ]
    for index, (number, title, detail) in enumerate(cards):
        x = 88 + index * 380
        reveal = ease(max(0, min(1, (progress - index * .28) / .38)))
        lift = round((1 - reveal) * 46)
        if reveal <= 0:
            continue
        rounded(draw, (x, 244 + lift, x + 344, 484 + lift), 22, "#171E26", "#31404D", 2)
        rounded(draw, (x + 24, 270 + lift, x + 76, 322 + lift), 15, "#1C5E4E")
        label(draw, (x + 50, 296 + lift), number, 16, "#A8F0DA", bold=True, anchor="mm")
        label(draw, (x + 24, 350 + lift), title, 20, "#F4F6F8", bold=True)
        draw.multiline_text((x + 24, 392 + lift), detail, font=font(15), fill="#A7B2BD",
                            spacing=7)


def draw_cta(draw: ImageDraw.ImageDraw, t: float, raw_progress: float) -> None:
    # First half of the beat (disclosure + "repeat the same search"): keep the
    # evidence surface alive by replaying the ordered results instead of
    # holding a dark card. The dark decision card only owns the actual ask.
    if raw_progress < 0.5:
        draw_browser_chrome(draw, QUERY)
        draw_map(draw)
        label(draw, (75, 145), "Run it again yourself", 18, "#26313D", bold=True)
        draw_result(draw, 157, "Metro Sign Lab", "4.4", "48", 5)
        draw_result(draw, 245, "Seabreeze Graphics", "4.3", "34", 6)
        draw_result(draw, 333, "Bayfront Displays", "4.2", "28", 7)
        draw_result(draw, 421, "Harborline Signs", "4.5", "20", 8, target=True)
        pulse = 5 + round(4 * math.sin(t * 5))
        draw.rounded_rectangle((61 - pulse, 421 - pulse, 525 + pulse, 516 + pulse),
                               radius=20, outline=(55, 208, 166, 110), width=4)
        return
    # Reveal the ask early: the spoken reply keyword must be on screen for
    # most of the close, not only in the last beat of the card.
    local = ease((raw_progress - 0.5) / 0.5)
    label(draw, (640, 135), "YOUR CALL", 14, "#81E5C7", bold=True, anchor="mm")
    label(draw, (640, 190), "Leave it alone, or get the first fix.", 38,
          "#F4F6F8", bold=True, anchor="mm")
    if local > .10:
        label(draw, (640, 240), "If it looks strong, leave everything alone.", 23,
              "#AAB5BF", anchor="mm")
    if local > .26:
        rounded(draw, (386, 311, 894, 389), 24, "#E8FFF8", "#37D0A6", 3)
        label(draw, (640, 350), "EXAMPLE: REPLY  “SHOW ME”", 22,
              "#153E34", bold=True, anchor="mm")
        cursor_x = 330 + round(320 * ease(min(1, (local - .26) / .20)))
        draw.ellipse((cursor_x - 8, 400, cursor_x + 8, 416), fill="#F4F6F8")
    if local > .45:
        label(draw, (640, 429), "and I’ll outline the first three changes", 19,
              "#D1D8DE", anchor="mm")
    if local > .72:
        rounded(draw, (425, 492, 855, 538), 14, "#3B251E", "#8C6549")
        label(draw, (640, 515), "DEMO ONLY  •  OUTREACH DISABLED", 14,
              "#FFD9A3", bold=True, anchor="mm")


def _active_beat(t: float, ranges: dict[str, tuple[float, float]]) -> tuple[str, float, float]:
    keys = list(BEATS)
    active = keys[-1]
    progress = 1.0
    raw_progress = 1.0
    for key in keys:
        start, end = ranges[key]
        if start <= t <= end:
            active = key
            raw_progress = (t - start) / max(0.01, end - start)
            progress = ease(raw_progress)
            break
        if t < start:
            active = key
            progress = 0.0
            raw_progress = 0.0
            break
    return active, progress, raw_progress


def draw_frame(t: float, captions: list[dict], ranges: dict[str, tuple[float, float]]) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), "#0E1116")
    draw = ImageDraw.Draw(image, "RGBA")
    for y in range(HEIGHT):
        shade = round(14 + 9 * y / HEIGHT)
        draw.line((0, y, WIDTH, y), fill=(shade, shade + 3, shade + 8, 255))
    draw.ellipse((900, -260, 1440, 280), fill=(35, 117, 96, 28))
    draw.ellipse((-180, 450, 350, 980), fill=(202, 141, 57, 16))
    active, progress, raw_progress = _active_beat(t, ranges)

    if active == "typed_search":
        draw_typed_search(draw, t, progress)
    elif active == "local_results":
        draw_local_results(draw, progress)
    elif active == "rank_reveal":
        draw_rank_reveal(draw, t, progress)
    elif active == "review_website_proof":
        draw_review_proof(draw, progress)
    elif active == "first_test":
        draw_first_test(draw, progress)
    else:
        draw_cta(draw, t, raw_progress)

    # Keep the evidence surface alive with one restrained camera device. The
    # fixed disclosures and captions are composited afterward so their screen
    # positions never drift.
    zoom = 1.08 + 0.03 * progress
    crop_width = WIDTH / zoom
    crop_height = HEIGHT / zoom
    left = (WIDTH - crop_width) / 2
    top = (HEIGHT - crop_height) / 2
    image = image.crop((round(left), round(top), round(left + crop_width),
                        round(top + crop_height))).resize(
                            (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(image, "RGBA")
    draw_watermarks(draw)
    active_caption = next((item for item in captions
                           if item["start_seconds"] <= t <= item["end_seconds"]), None)
    draw_caption(draw, active_caption)
    return image


def render_browser(path: Path, voice_duration: float, captions: list[dict],
                   ranges: dict[str, tuple[float, float]]) -> None:
    command = [
        "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "pipe:0", "-an",
        "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(path),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert process.stdin is not None
    for frame_index in range(math.ceil(voice_duration * FPS)):
        frame = draw_frame(frame_index / FPS, captions, ranges)
        process.stdin.write(frame.tobytes())
    process.stdin.close()
    stderr = process.stderr.read().decode("utf-8", errors="replace") if process.stderr else ""
    if process.wait() != 0:
        raise RuntimeError("demo browser render failed:\n" + stderr[-4000:])


def mux(browser: Path, voice: Path, final: Path) -> None:
    process = subprocess.run([
        "ffmpeg", "-y", "-i", str(browser), "-i", str(voice),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "192k",
        "-ar", "48000", "-movflags", "+faststart", "-shortest", str(final),
    ], capture_output=True, text=True, timeout=900)
    if process.returncode != 0:
        raise RuntimeError("demo mux failed:\n" + process.stderr[-4000:])


def extract_at(path: Path, at: float, destination: Path) -> None:
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{at:.3f}", "-i", str(path), "-frames:v", "1",
        "-q:v", "2", str(destination),
    ], capture_output=True, check=True, timeout=120)


def _demo_inputs(out: Path) -> tuple[Path, Path, Path, dict, Path]:
    source = write_json(out / "synthetic-source.json", {
        "schema": "auditreel.demo-source/v1",
        "authority": "synthetic_demo",
        "demo_only": True,
        "fictional_data": True,
        "consumer_google_requests": [],
        "external_delivery": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    candidate = write_json(out / "demo-candidate.json", {
        "schema": "auditreel.demo-candidate/v1",
        "business_name": "Harborline Signs",
        "query": QUERY,
        "position": 8,
        "rating": 4.5,
        "reviews": 20,
        "competitor": {"name": "Gulf Coast Signworks", "reviews": 114, "sponsored": False},
        "website_control": "absent_in_simulation",
        "fictional_data": True,
        "campaign_eligible": False,
    })
    evidence = write_json(out / "evidence.json", {
        "schema": "auditreel.demo-evidence/v1",
        "evidence_ids": [
            "demo.synthetic.query", "demo.synthetic.position", "demo.synthetic.reviews",
            "demo.synthetic.controls",
            "demo.synthetic.website", "demo.synthetic.first-test",
        ],
        "authority": "synthetic_demo",
        "position_semantics": "fictional result position in a simulated standardized search",
        "query": QUERY,
        "target": {"name": "Harborline Signs", "position": 8, "rating": 4.5,
                   "reviews": 20, "website_uri_present": False,
                   "website_control_visible": False, "service_page_present": False},
        "competitor": {"name": "Gulf Coast Signworks", "position": 1,
                       "reviews": 114, "sponsored": False},
        "attribution": "FICTIONAL DATA — NOT LIVE EVIDENCE",
        "first_test": (
            "strengthen the fictional listing and publish a focused fictional service page "
            "before testing paid traffic"
        ),
        "release_prohibited": True,
        "external_delivery": False,
    })
    beat_evidence = {
        "typed_search": ["demo.synthetic.query"],
        "local_results": ["demo.synthetic.position"],
        "rank_reveal": ["demo.synthetic.position", "demo.synthetic.reviews"],
        "review_website_proof": [
            "demo.synthetic.reviews", "demo.synthetic.controls", "demo.synthetic.website",
        ],
        "first_test": ["demo.synthetic.first-test"],
        "contrarian_cta": ["demo.synthetic.query"],
    }
    script = write_json(out / "script.json", [
        {"key": key, "spoken_text": value, "evidence_ids": beat_evidence[key]}
        for key, value in BEATS.items()
    ])
    return source, candidate, evidence, beat_evidence, script


def _locked_engine():
    settings = config.load_settings()
    engine, engine_name = pipeline.select_engine(settings, force="fish_audio")
    if engine_name != "fish_audio" or engine.voice_id != VOICE_ID or engine.model != VOICE_MODEL:
        raise RuntimeError("demo requires the locked Fish voice and model")
    # Fish documents 300 characters as the maximum generation chunk. The demo
    # uses that maximum to reduce long-form boundary transitions while retaining
    # one native full-context request and provider timestamps for every take.
    engine.chunk_length = 300
    # The provider's timestamp example uses balanced latency. In live testing,
    # normal latency omitted the last word from each chunk's final alignment,
    # while balanced returned complete provider-native snapshots.
    engine.latency = "balanced"
    return engine


def _synthesize_continuous(take_engine, beat_texts, out_path):
    full_text = " ".join(beat_texts.values())
    last_error = None
    for _ in range(3):
        try:
            result = take_engine.synthesize(full_text, out_path)
            break
        except tts.FullContextRejected as exc:
            last_error = exc
    else:
        raise tts.FullContextRejected(
            "Fish failed three complete native timestamp attempts"
        ) from last_error
    if "".join(result.alignment.get("characters") or ()) != full_text:
        raise RuntimeError("native Fish alignment does not match demo narration")
    return tts.MasterAudio(
        path=result.path,
        duration=result.duration,
        alignment=result.alignment,
        beat_alignments={},
        sections=[{
            "beat_keys": list(beat_texts),
            "text": full_text,
            "char_count": result.char_count,
            "duration_seconds": result.duration,
            "path": result.path,
            "mode": "full_context",
        }],
    )


_SELECTION_POLICY = (
    "native timestamps; 50-58s; 155-165 WPM; varied 250-650ms pauses; "
    "no >1.4s silence"
)

# The locked voice reads this demo's short declarative sentences faster than
# the campaign copy (measured 167-174 WPM at the campaign speeds), so the demo
# uses slightly slower prosody profiles to land inside the 155-165 WPM gate.
_DEMO_TAKE_SPECS = (
    tts.VoiceTakeSpec("A", 0.90, 0.70, 0.70),
    tts.VoiceTakeSpec("B", 0.88, 0.75, 0.80),
    tts.VoiceTakeSpec("C", 0.92, 0.65, 0.65),
)
_DEMO_TAKE_ROUNDS = 2


def _reused_voice(engine, out: Path, take_root: Path, reuse_voice_from: Path):
    source_root = reuse_voice_from.resolve()
    source_metadata = json.loads((source_root / "voice-metadata.json").read_text())
    if (source_metadata.get("voice_id") != VOICE_ID
            or source_metadata.get("model") != VOICE_MODEL
            or source_metadata.get("audio_retimed") is not False):
        raise RuntimeError("reused demo voice does not match the locked native contract")
    shutil.copytree(source_root / "voice-takes", take_root)
    candidates = []
    for item in source_metadata.get("takes") or ():
        copied = dict(item)
        copied["path"] = str(take_root / f"take-{copied['take_id']}.opus")
        candidates.append(copied)
    write_json(out / "voice-attempts.json",
               {"selection_policy": _SELECTION_POLICY, "takes": candidates})
    selected = tts.select_best_voice_take(candidates)
    selected_id = selected["take_id"]
    alignment = json.loads(
        (take_root / f"take-{selected_id}-alignment.json").read_text()
    )
    selected_spec = next(
        item for item in tts.campaign_voice_take_specs() if item.take_id == selected_id
    )
    selected_engine = engine.for_take(selected_spec)
    selected_path = take_root / f"take-{selected_id}.opus"
    master = tts.MasterAudio(
        path=str(selected_path),
        duration=float(selected["duration_seconds"]),
        alignment=alignment,
        beat_alignments={},
        sections=[{"mode": "full_context", "reused_for_visual_repair": True}],
    )
    take_report = {"selected_take_id": selected_id, "takes": candidates}
    return master, selected_engine, candidates, take_report


def _generated_voice(engine, out: Path, take_root: Path):
    take_root.mkdir(exist_ok=True)
    candidates = []
    generated = {}
    selected = None
    last_error: RuntimeError | None = None
    # Bounded regenerate-then-block: Fish prosody varies per generation, so a
    # near-miss round gets exactly one fresh sampling round before failing.
    for round_index in range(1, _DEMO_TAKE_ROUNDS + 1):
        suffix = "" if round_index == 1 else f"-r{round_index}"
        for spec in _DEMO_TAKE_SPECS:
            take_engine = engine.for_take(spec)
            take_path = take_root / f"take-{spec.take_id}{suffix}.opus"
            take_master = _synthesize_continuous(take_engine, BEATS, str(take_path))
            aligned_text = "".join(take_master.alignment.get("characters") or ())
            item = {
                **spec.to_dict(),
                **tts.cadence_metrics(aligned_text, take_master.alignment),
                "duration_seconds": take_master.duration,
                "file_duration_seconds": duration(take_path),
                "path": str(take_path),
                "audio_retimed": False,
            }
            candidates.append(item)
            generated[str(take_path)] = (take_master, take_engine)
            write_json(take_root / f"take-{spec.take_id}{suffix}-alignment.json",
                       take_master.alignment)
        write_json(out / "voice-attempts.json",
                   {"selection_policy": _SELECTION_POLICY, "takes": candidates})
        try:
            selected = tts.select_best_voice_take(candidates)
            break
        except RuntimeError as exc:
            last_error = exc
    if selected is None:
        raise last_error if last_error is not None else RuntimeError(
            "no Fish take generated")
    master, selected_engine = generated[selected["path"]]
    take_report = {"selected_take_id": selected["take_id"], "takes": candidates}
    return master, selected_engine, candidates, take_report


def _voice_master(out: Path, reuse_voice_from: Path | None):
    engine = _locked_engine()
    take_root = out / "voice-takes"
    if reuse_voice_from is not None:
        master, selected_engine, candidates, take_report = _reused_voice(
            engine, out, take_root, reuse_voice_from)
    else:
        master, selected_engine, candidates, take_report = _generated_voice(
            engine, out, take_root)
    write_json(out / "voice-attempts.json",
               {"selection_policy": _SELECTION_POLICY, "takes": candidates})
    voice = out / "voiceover.opus"
    shutil.copy2(master.path, voice)
    voice_metadata = write_json(out / "voice-metadata.json", {
        "schema": "auditreel.demo-voice/v1",
        "voice_id": selected_engine.voice_id,
        "model": selected_engine.model,
        "selected_take_id": take_report["selected_take_id"],
        "takes": take_report["takes"],
        "audio_retimed": False,
        "alignment_source": master.alignment.get("source"),
    })
    write_json(out / "alignment.json", master.alignment)
    return master, voice, voice_metadata


def _deterministic_qa(out: Path, final: Path, captions: list[dict],
                      word_count: int) -> Path:
    probe = ffprobe(final)
    video_stream = next(item for item in probe["streams"] if item["codec_type"] == "video")
    audio_stream = next(item for item in probe["streams"] if item["codec_type"] == "audio")
    final_duration = float(probe["format"]["duration"])
    findings = qa.detect_black_frames(str(final)) + qa.detect_static_spans(
        str(final), duration_seconds=final_duration, final_cta_seconds=4,
    )
    audio_metrics = qa.measure_audio(str(final))
    critical = [item for item in findings if item.get("severity") == "critical"]
    metrics = write_json(out / "qa-metrics.json", {
        "duration_seconds": final_duration,
        "resolution": [video_stream["width"], video_stream["height"]],
        "video_codec": video_stream["codec_name"],
        "audio_codec": audio_stream["codec_name"],
        "word_count": word_count,
        "caption_count": len(captions),
        "audio": audio_metrics,
        "findings": findings,
        "critical_findings": critical,
        "disclosures_persistent": True,
        "consumer_google_requests_absent": True,
        "audio_retimed": False,
    })
    if critical or not 50 <= final_duration <= 58:
        raise RuntimeError("deterministic demo QA failed")
    return metrics


def _qa_artifacts(out: Path, final: Path, captions: list[dict],
                  ranges: dict[str, tuple[float, float]], metrics: Path) -> None:
    final_duration = duration(final)
    frames_dir = out / "critical-frames"
    frames_dir.mkdir()
    frame_paths = []
    # Sample each beat where its claim is actually on screen: late enough for
    # progressive reveals (detail-panel chips, reply card) to have drawn.
    sample_fraction = {"review_website_proof": 0.72, "contrarian_cta": 0.88}
    for index, (key, (start, end)) in enumerate(ranges.items(), 1):
        path = frames_dir / f"{index:02d}-{key}.jpg"
        extract_at(final, start + (end - start) * sample_fraction.get(key, 0.5), path)
        frame_paths.append(str(path))
    qa.make_contact_sheet(frame_paths, str(out / "contact-sheet.jpg"))
    extract_at(final, min(3.0, final_duration / 2), out / "poster.jpg")
    campaign.animated_thumbnail(final, out / "preview.gif")
    mobile = out / "mobile-preview.mp4"
    qa.mobile_preview(str(final), str(mobile))
    mobile_frames = qa.extract_frames(str(mobile), str(out / "mobile-preview-frames"), count=6)
    qa.make_contact_sheet(mobile_frames, str(out / "mobile-preview-contact-sheet.jpg"))
    boundary_dir = out / "caption-boundary-frames"
    boundary_dir.mkdir()
    boundary_paths = []
    boundary_events = captions[::max(1, len(captions) // 12)][:12]
    for index, event in enumerate(boundary_events, 1):
        path = boundary_dir / f"{index:02d}.jpg"
        extract_at(final, min(final_duration - .05, event["start_seconds"] + .04), path)
        boundary_paths.append(str(path))
    qa.make_contact_sheet(boundary_paths, str(out / "caption-boundary-contact-sheet.jpg"))
    asr_payload, asr_findings = qa.run_asr_comparison(
        str(final), str(out / "transcript.txt"), str(out / "asr"),
    )
    write_json(out / "asr-report.json", {
        "recognized_text": str(asr_payload.get("text") or ""),
        "findings": asr_findings,
        "passed": not any(item.get("severity") == "critical" for item in asr_findings),
    })
    metrics_payload = json.loads(metrics.read_text())
    metrics_payload["asr_findings"] = asr_findings
    metrics_payload["caption_boundary_frames"] = len(boundary_paths)
    metrics_payload["mobile_preview_frames"] = len(mobile_frames)
    write_json(metrics, metrics_payload)
    if any(item.get("severity") == "critical" for item in asr_findings):
        raise RuntimeError("final demo ASR verification failed")


def build_artifacts(out: Path, *, reuse_voice_from: Path | None = None) -> Path:
    out.mkdir(parents=True, exist_ok=False)
    transcript = " ".join(BEATS.values())
    word_count = len(words(transcript))
    if not 125 <= word_count <= 145:
        raise RuntimeError(f"demo narration must contain 125-145 words, found {word_count}")

    source, candidate, evidence, beat_evidence, script = _demo_inputs(out)
    (out / "transcript.txt").write_text(transcript)

    chain = AuditReelChain(out / "stage-chain.json")
    chain.record("source-google", None, source, "passed",
                 reasons=["demo-only synthetic source; no Google request"])
    chain.record("qualify-lead", source, candidate, "passed",
                 reasons=["fictional demonstration; campaign_eligible remains false"])
    chain.record("capture-evidence", candidate, evidence, "passed",
                 reasons=["simulated evidence; release prohibited"])
    chain.record("direct-script", evidence, script, "passed")

    master, voice, voice_metadata = _voice_master(out, reuse_voice_from)
    chain.record("generate-fish-voice", script, voice, "passed")

    captions, ranges = timeline(transcript, master.alignment)
    audio_duration = duration(voice)
    if not 50 <= audio_duration <= 58:
        raise RuntimeError(f"native Fish audio duration escaped 50-58 seconds: {audio_duration:.3f}")
    browser = out / "browser-performance.mp4"
    render_browser(browser, audio_duration, captions, ranges)
    performance_trace = write_json(out / "performance-trace.json", {
        "schema": "auditreel.demo-performance-trace/v1",
        "authority": "synthetic_demo",
        "demo_only": True,
        "consumer_google_requests": [],
        "actions": [{"beat": key, "start_seconds": start, "end_seconds": end,
                     "simulated": True} for key, (start, end) in ranges.items()],
    })
    chain.record("perform-browser-audit", voice, performance_trace, "passed",
                 reasons=["simulated browser performance; not live evidence"])

    manifest = write_json(out / "video-manifest.json", {
        "schema": "auditreel.demo-video-manifest/v1",
        "renderer": "fictional-demo",
        "duration_seconds": audio_duration,
        "voice_id": VOICE_ID,
        "voice_model": VOICE_MODEL,
        "audio_retimed": False,
        "caption_y": 627,
        "caption_events": captions,
        "beats": [{"key": key, "start_seconds": value[0], "end_seconds": value[1]}
                  for key, value in ranges.items()],
        "claim_evidence_map": beat_evidence,
        "persistent_disclosures": ["AUDITREEL • DEMO", "FICTIONAL DATA • NOT LIVE EVIDENCE"],
        "external_delivery": False,
        "human_review_required": True,
        "caption_boundary_contact_sheet": str((out / "caption-boundary-contact-sheet.jpg").resolve()),
        "mobile_preview_contact_sheet": str((out / "mobile-preview-contact-sheet.jpg").resolve()),
        "asr_report": str((out / "asr-report.json").resolve()),
        "voice_metadata_path": str(voice_metadata.resolve()),
    })
    final = out / "final.mp4"
    mux(browser, voice, final)
    chain.record("edit-video", performance_trace, final, "passed")

    metrics = _deterministic_qa(out, final, captions, word_count)
    _qa_artifacts(out, final, captions, ranges, metrics)

    report = write_json(out / "qa-report.json", {
        "schema": "auditreel.demo-qa/v1",
        "verdict": "human_review_required",
        "human_approved": False,
        "artifact_sha256": sha256(final),
        "deterministic_checks_passed": True,
        "fictional_data": True,
        "live_evidence": False,
        "campaign_ready": False,
        "external_delivery": False,
        "unresolved_critical_or_major": [],
        "metrics_path": str(metrics.resolve()),
        "manifest_path": str(manifest.resolve()),
    })
    chain.record("release-qa", final, report, "human_review_required",
                 reasons=["sound-on human review required", "demo is never outreach-ready"])
    return final


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out")
    parser.add_argument("--reuse-voice-from")
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path(args.out) if args.out else ROOT / "out" / f"auditreel-fictional-demo-{stamp}"
    reuse_voice_from = Path(args.reuse_voice_from) if args.reuse_voice_from else None
    final = build_artifacts(out.resolve(), reuse_voice_from=reuse_voice_from)
    print(json.dumps({
        "status": "human_review_required",
        "demo_only": True,
        "external_delivery": False,
        "final": str(final.resolve()),
        "sha256": sha256(final),
        "duration_seconds": duration(final),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
