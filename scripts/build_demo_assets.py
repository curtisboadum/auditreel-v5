#!/usr/bin/env python3
"""Build the AuditReel V5 demo asset set from the pilot master.

Outputs (all in --out):
    demo.gif                  720x405, ~12 fps, 160-colour palette, loops forever
    poster.jpg                1920x1080 editorial poster
    social-preview.png        1280x640 social card
    auditreel-v5-demo.mp4     1080p H.264 + AAC
    auditreel-v5-demo-720p.mp4 720p H.264 + AAC

Usage:
    uv run python scripts/build_demo_assets.py \
        --source /path/to/Auditreel.demo.MP4 \
        --out docs/assets \
        [--logo docs/assets/flowaudit-logo.png]

Pillow is part of the project's dependencies; `uv run` installs it.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError as exc:  # pragma: no cover - environment guard
    raise SystemExit(
        "Pillow is required. Run this through `uv run` so the project's "
        "dependencies are installed:\n"
        "  uv run python scripts/build_demo_assets.py ..."
    ) from exc

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

BG = (14, 17, 22)          # #0E1116
BG_ALT = (21, 26, 33)      # #151A21
INK = (244, 246, 248)      # #F4F6F8
INK_DIM = (154, 167, 180)  # #9AA7B4
ACCENT = (55, 208, 166)    # #37D0A6
ACCENT_WARM = (231, 183, 95)  # #E7B75F
HAIR = (32, 38, 46)

TITLE = "AuditReel"
SUBTITLE = "Evidence-led video audits for local businesses"
META = "V5 PILOT  ·  103.6S  ·  27/28 QA CHECKS"

# Hard-cut windows: (start, end, label)
SEGMENTS = [
    (0.0, 2.2, "Google search"),
    (43.8, 46.9, "competitor website highlight"),
    (56.6, 59.5, "prospect 'no website' highlight"),
    (74.9, 80.2, "comparison card"),
    (86.7, 89.8, "CTA"),
]
GIF_WIDTH = 720
GIF_FPS = 12
GIF_COLORS = 160
GIF_DITHER = "bayer:bayer_scale=4"
GIF_DIFF_MODE = "rectangle"
TITLE_SECONDS = 0.88

CROP_TIME = 79.5
# Crop box is expressed on a 960x540 frame and scaled to the real frame size.
CROP_BOX_960 = (45, 120, 915, 420)

# Public-demo redactions. The owner approved the business names; the phone numbers
# and street addresses in the profile panels are still private contact data. Each
# box is (x, y, width, height, start, end) on the 1920x1080 master. The website
# link and the "Add website" row stay outside these boxes because they are the
# evidence the reel is about.
REDACTIONS = (
    (140, 420, 420, 60, 38.75, 55.26),   # Schick: street address
    (140, 585, 390, 95, 38.75, 55.26),   # Schick: phone + plus code
    (140, 465, 420, 55, 55.26, 74.92),   # Garcia: street address
    (140, 555, 390, 100, 55.26, 74.92),  # Garcia: phone + plus code
)


def redaction_filter() -> str:
    """A chain of solid boxes, active only over the profile beats."""
    return ",".join(
        f"drawbox=x={x}:y={y}:w={w}:h={h}:color=0x0E1116@1:t=fill:"
        f"enable='between(t,{start:g},{end:g})'"
        for x, y, w, h, start, end in REDACTIONS
    )


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def run(cmd: list[str], label: str = "") -> None:
    if label:
        print(f"\n▶ {label}")
    print("  " + " ".join(_quote(c) for c in cmd))
    subprocess.run(cmd, check=True)


def _quote(s: str) -> str:
    return f'"{s}"' if " " in s else s


def ffprobe(path: Path) -> dict:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(path),
        ],
        check=True, capture_output=True, text=True,
    ).stdout
    return json.loads(out)


def probe_summary(path: Path) -> str:
    data = ffprobe(path)
    fmt = data["format"]
    lines = [f"  file      {path.name}",
             f"  size      {int(fmt['size']):,} bytes ({int(fmt['size'])/1e6:.2f} MB)",
             f"  duration  {float(fmt['duration']):.3f} s"]
    for s in data["streams"]:
        if s["codec_type"] == "video":
            lines.append(
                f"  video     {s.get('codec_name', '?')} {s['width']}x{s['height']} "
                f"{s.get('r_frame_rate', '?')} fps, {s.get('nb_frames', '?')} frames"
            )
        elif s["codec_type"] == "audio":
            lines.append(
                f"  audio     {s.get('codec_name', '?')} {s.get('sample_rate', '?')} Hz "
                f"{s.get('channels', '?')} ch, {int(s.get('bit_rate', 0))/1000:.0f} kb/s"
            )
    return "\n".join(lines)


def require_tool(name: str) -> None:
    if not shutil.which(name):
        sys.exit(f"error: {name} not found on PATH")


def find_font(candidates: list[tuple[str, int]]) -> tuple[str, int]:
    for path, index in candidates:
        if Path(path).exists():
            return path, index
    sys.exit("error: no usable system font found (looked for SF Pro / Helvetica / Arial)")


SF_CANDIDATES = [
    ("/System/Library/Fonts/SFNS.ttf", 0),
    ("/System/Library/Fonts/HelveticaNeue.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
]
SF_BOLD_CANDIDATES = [
    ("/System/Library/Fonts/SFNS.ttf", 0),
    ("/System/Library/Fonts/HelveticaNeue.ttc", 1),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
]
MONO_CANDIDATES = [
    ("/System/Library/Fonts/SFNSMono.ttf", 0),
    ("/System/Library/Fonts/Menlo.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Courier New.ttf", 0),
]


class Type:
    def __init__(self) -> None:
        self.regular_path, self.regular_idx = find_font(SF_CANDIDATES)
        self.bold_path, self.bold_idx = find_font(SF_BOLD_CANDIDATES)
        self.mono_path, self.mono_idx = find_font(MONO_CANDIDATES)

    def _load(self, size: float, bold: bool = False, mono: bool = False,
              weight: str = "Semibold") -> ImageFont.FreeTypeFont:
        if mono:
            return ImageFont.truetype(self.mono_path, int(round(size)), index=self.mono_idx)
        if bold:
            f = ImageFont.truetype(self.bold_path, int(round(size)), index=self.bold_idx)
            try:
                f.set_variation_by_name(weight)
            except (OSError, ValueError):
                pass
            return f
        return ImageFont.truetype(self.regular_path, int(round(size)), index=self.regular_idx)

    def display(self, size: float, weight: str = "Semibold") -> ImageFont.FreeTypeFont:
        return self._load(size, bold=True, weight=weight)

    def body(self, size: float) -> ImageFont.FreeTypeFont:
        return self._load(size)

    def mono(self, size: float) -> ImageFont.FreeTypeFont:
        return self._load(size, mono=True)


def tracked(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str,
            font: ImageFont.FreeTypeFont, fill: tuple[int, int, int],
            tracking: float = 0.0, anchor: str = "ls") -> tuple[float, float]:
    """Draw text with letter-spacing. anchor is l/r/m + s (baseline)."""
    x, y = xy
    widths = [font.getlength(ch) for ch in text]
    total = sum(widths) + tracking * max(0, len(text) - 1)
    if anchor.startswith("r"):
        x -= total
    elif anchor.startswith("m"):
        x -= total / 2
    for ch, w in zip(text, widths):
        draw.text((x, y), ch, font=font, fill=fill, anchor="ls")
        x += w + tracking
    return x, y


def load_logo(path: Path, width: int) -> Image.Image:
    logo = Image.open(path).convert("RGBA")
    bbox = logo.getchannel("A").getbbox()
    if bbox:
        logo = logo.crop(bbox)
    height = round(logo.height * width / logo.width)
    return logo.resize((width, height), Image.LANCZOS)


def resize_exact(im: Image.Image, width: int) -> Image.Image:
    """Resize to an exact width, preserving the source aspect (no stretching)."""
    height = max(1, round(im.height * width / im.width))
    return im.resize((width, height), Image.LANCZOS)


# --------------------------------------------------------------------------
# Source + crop
# --------------------------------------------------------------------------


def probe_source(source: Path) -> None:
    data = ffprobe(source)
    v = next(s for s in data["streams"] if s["codec_type"] == "video")
    duration = float(data["format"]["duration"])
    print(f"\nSource: {source}")
    print(f"  {v['width']}x{v['height']} {v.get('r_frame_rate')} fps, "
          f"{duration:.3f} s, {int(data['format']['size']):,} bytes")
    if abs(duration - 103.6) > 0.2:
        print(f"  warning: expected a 103.6 s pilot, got {duration:.2f} s")


def extract_crop(source: Path, work: Path) -> Image.Image:
    frame = work / "compare-source.png"
    run([
        "ffmpeg", "-v", "error", "-ss", f"{CROP_TIME}", "-i", str(source),
        "-frames:v", "1", "-q:v", "1", "-y", str(frame),
    ], "Extract comparison frame")
    im = Image.open(frame).convert("RGB")
    scale = im.width / 960.0
    box = tuple(round(v * scale) for v in CROP_BOX_960)
    crop = im.crop(box)
    crop.save(work / "comparison-crop.png")
    print(f"  crop {box} -> {crop.size}px")
    return crop


# --------------------------------------------------------------------------
# 1. GIF
# --------------------------------------------------------------------------


def make_title_card(types: Type, logo_path: Path, out: Path) -> None:
    s = 2
    w, h = GIF_WIDTH * s, 405 * s
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)

    logo = load_logo(logo_path, 132 * s)
    img.paste(logo, ((w - logo.width) // 2, 96 * s), logo)

    d.rectangle([(w - 48 * s) // 2, 146 * s, (w + 48 * s) // 2, 149 * s], fill=ACCENT)
    d.text((w // 2, 252 * s), TITLE, font=types.display(84 * s), fill=INK, anchor="ms")
    d.text((w // 2, 286 * s), SUBTITLE, font=types.body(18 * s), fill=INK_DIM, anchor="ms")
    tracked(d, (w - 56 * s, 372 * s), "V5 PILOT  ·  103.6S",
            types.mono(8 * s), (95, 108, 120), tracking=1.6 * s, anchor="rs")

    img.resize((GIF_WIDTH, 405), Image.LANCZOS).save(out)


def make_gif(source: Path, title: Path, out: Path) -> None:
    count = len(SEGMENTS)
    parts = [
        "[0:v]scale=720:405:flags=lanczos,setsar=1,format=rgb24[t]",
        f"[1:v]{redaction_filter()},split={count}"
        + "".join(f"[r{i}]" for i in range(1, count + 1)),
    ]
    for i, (start, end, _label) in enumerate(SEGMENTS, start=1):
        parts.append(
            f"[r{i}]trim=start={start:g}:end={end:g},setpts=PTS-STARTPTS,fps={GIF_FPS},"
            f"scale={GIF_WIDTH}:-1:flags=lanczos,setsar=1[s{i}]"
        )
    seq = "[t]" + "".join(f"[s{i}]" for i in range(1, len(SEGMENTS) + 1))
    parts.append(
        f"{seq}concat=n={len(SEGMENTS) + 1}:v=1:a=0,split[a][b]"
    )
    parts.append(
        f"[a]palettegen=stats_mode=diff:max_colors={GIF_COLORS}[p]"
    )
    parts.append(
        f"[b][p]paletteuse=dither={GIF_DITHER}:diff_mode={GIF_DIFF_MODE}"
    )
    graph = ";".join(parts)

    run([
        "ffmpeg", "-v", "error", "-y",
        "-loop", "1", "-framerate", str(GIF_FPS), "-t", f"{TITLE_SECONDS}",
        "-i", str(title),
        "-i", str(source),
        "-filter_complex", graph,
        "-loop", "0",
        str(out),
    ], "Encode demo.gif")


# --------------------------------------------------------------------------
# 2 + 3. Poster and social card
# --------------------------------------------------------------------------


def make_poster(crop: Image.Image, logo_path: Path, types: Type, out: Path) -> None:
    W, H = 1920, 1080
    M, RIGHT = 96, 1824
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    tracked(d, (RIGHT, 82), META, types.mono(17), (108, 120, 133),
            tracking=2.6, anchor="rs")

    d.rectangle([M, 148, M + 72, 153], fill=ACCENT)
    d.text((M - 3, 320), TITLE, font=types.display(190), fill=INK, anchor="ls")
    d.text((M, 392), SUBTITLE, font=types.body(38), fill=INK_DIM, anchor="ls")

    d.line([(M, 450), (RIGHT, 450)], fill=HAIR, width=2)
    tracked(d, (M, 480), "COMPARISON CARD  ·  00:01:19.5",
            types.mono(14), (95, 108, 120), tracking=2.4, anchor="ls")

    ex = resize_exact(crop, 1480)
    ex_y = 506
    img.paste(ex, (M, ex_y))
    if ex_y + ex.height > H - 32:
        raise SystemExit("poster layout error: exhibit overflows the canvas")

    logo = load_logo(logo_path, 190)
    img.paste(logo, (RIGHT - logo.width, 1012 - logo.height), logo)

    img.save(out, quality=92, subsampling=0)


def make_social(crop: Image.Image, logo_path: Path, types: Type, out: Path) -> None:
    W, H = 1280, 640
    M, RIGHT = 64, 1216
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    logo = load_logo(logo_path, 120)
    img.paste(logo, (M, 26), logo)

    tracked(d, (RIGHT, 38), META, types.mono(12), (118, 131, 144),
            tracking=1.7, anchor="rs")

    d.text((M - 2, 132), TITLE, font=types.display(80), fill=INK, anchor="ls")
    d.text((M, 172), SUBTITLE, font=types.body(21), fill=INK_DIM, anchor="ls")

    d.line([(M, 194), (RIGHT, 194)], fill=HAIR, width=2)

    ex = resize_exact(crop, 1152)
    ex_y = 214
    img.paste(ex, (M, ex_y))
    if ex_y + ex.height > H:
        raise SystemExit("social layout error: exhibit overflows the canvas")

    img.save(out)


# --------------------------------------------------------------------------
# 4 + 5. MP4s
# --------------------------------------------------------------------------


def make_mp4s(source: Path, out_dir: Path) -> tuple[Path, Path]:
    hd = out_dir / "auditreel-v5-demo.mp4"
    run([
        "ffmpeg", "-v", "error", "-stats", "-y", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0",
        "-vf", redaction_filter(),
        "-c:v", "libx264", "-crf", "22", "-preset", "slow",
        "-maxrate", "2800k", "-bufsize", "5600k",
        "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1",
        "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "48000",
        str(hd),
    ], "Encode 1080p MP4")

    sm = out_dir / "auditreel-v5-demo-720p.mp4"
    run([
        "ffmpeg", "-v", "error", "-stats", "-y", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0",
        "-vf", f"{redaction_filter()},scale=1280:720:flags=lanczos",
        "-c:v", "libx264", "-crf", "23", "-preset", "slow",
        "-maxrate", "1350k", "-bufsize", "2700k",
        "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "3.1",
        "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "48000",
        str(sm),
    ], "Encode 720p MP4")
    return hd, sm


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--logo", type=Path, default=None,
                    help="FlowAudit logo PNG (default: docs/assets/flowaudit-logo.png)")
    ap.add_argument("--work", type=Path, default=None,
                    help="scratch directory (default: <out>/.build)")
    ap.add_argument("--keep-work", action="store_true")
    args = ap.parse_args()

    logo = args.logo or (
        Path(__file__).resolve().parents[1] / "docs" / "assets" / "flowaudit-logo.png"
    )

    for tool in ("ffmpeg", "ffprobe"):
        require_tool(tool)
    for path, label in ((args.source, "source"), (logo, "logo")):
        if not path.exists():
            sys.exit(f"error: {label} not found: {path}")

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    work: Path = args.work or (out / ".build")
    work.mkdir(parents=True, exist_ok=True)

    types = Type()
    print(f"Fonts: {types.regular_path} / {types.mono_path}")
    probe_source(args.source)

    crop = extract_crop(args.source, work)

    title = work / "title-card.png"
    make_title_card(types, logo, title)

    gif = out / "demo.gif"
    make_gif(args.source, title, gif)

    poster = out / "poster.jpg"
    make_poster(crop, logo, types, poster)

    social = out / "social-preview.png"
    make_social(crop, logo, types, social)

    hd, sm = make_mp4s(args.source, out)

    print("\n" + "=" * 72)
    print("OUTPUT METADATA (ffprobe)")
    print("=" * 72)
    for p in (gif, poster, social, hd, sm):
        if p.suffix in (".mp4", ".gif"):
            print(probe_summary(p))
        else:
            im = Image.open(p)
            print(f"  file      {p.name}\n  size      {p.stat().st_size:,} bytes "
                  f"({p.stat().st_size/1e6:.2f} MB)\n  image     {im.width}x{im.height} "
                  f"{im.mode}")

    limits = {gif: 8_000_000, hd: 30_000_000, sm: 15_000_000}
    ok = True
    print("\nSize gates")
    for p, limit in limits.items():
        size = p.stat().st_size
        passed = size < limit
        ok &= passed
        print(f"  {'PASS' if passed else 'FAIL'}  {p.name}: {size:,} < {limit:,}")

    if not args.keep_work:
        shutil.rmtree(work, ignore_errors=True)

    if not ok:
        sys.exit(1)
    print("\nDone.")


if __name__ == "__main__":
    main()
