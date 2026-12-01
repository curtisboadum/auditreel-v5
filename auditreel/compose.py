# @status: green, covered by tests/test_compose.py
# @issues: none
# @todo: none

"""ffmpeg composition: per-scene Ken-Burns/push, trim-to-audio, concat, logo
overlay, burned captions, and a post-render ffprobe gate.

Ported from violencepays/src/lib/ffmpeg.ts (full assembly + caption burn + audio
mux) into a single ``-filter_complex`` graph. Each scene's video is scaled and
cropped to 1080p, given a slow zoom (a strong Ken-Burns on stills, a subtle push
on recorded clips), and trimmed to exactly its narration audio length, so audio
and video stay locked with zero drift. Scenes concat, the logo overlays top-right
at 40% alpha, and captions burn in.

The local ffmpeg is a minimal build with no libass/drawtext, so captions are
burned as timed PNG overlays (rendered by captions.render_caption_pngs) via the
``overlay`` filter with per-event ``enable`` windows, rather than ``-vf ass=``.
The .ass remains the canonical caption artifact. The render gate refuses anything
outside the 90-150s / has-audio contract (keeping artifacts for inspection).
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

WIDTH = 1920
HEIGHT = 1080
FPS = 30


class RenderGateError(RuntimeError):
    """The finished render failed the duration / has-audio contract."""


@dataclass(frozen=True)
class SceneClip:
    video: str            # recorded .mp4 (clip) or .png (still)
    audio: str            # per-scene narration audio
    kind: str             # "still" | "clip"
    duration: float       # authoritative length = the audio's duration


def _scene_video_filter(idx, scene, width, height, fps) -> str:
    base = (
        f"[{idx}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,"
    )
    dur = scene.duration
    if scene.kind == "composited":
        # A finished screen-effects clip (zoom + inset already baked in): just
        # conform it to exactly its audio length.
        move = (
            f"fps={fps},tpad=stop_mode=clone:stop_duration=2,"
            f"trim=duration={dur},setpts=PTS-STARTPTS"
        )
    elif scene.kind == "still":
        # Cards are designed full-bleed frames: a barely-there 1.0->1.04 breath
        # for life, deliberately NOT a Ken-Burns slideshow pan.
        move = (
            f"zoompan=z='min(pzoom+0.0004,1.04)':d=1:"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps},"
            f"trim=duration={dur},setpts=PTS-STARTPTS"
        )
    else:
        # A raw recorded clip with no screen-effects pre-pass: subtle animated-
        # crop push, tpad-filled to its audio slot (fallback path).
        move = (
            f"fps={fps},tpad=stop_mode=clone:stop_duration={dur},"
            f"trim=duration={dur},setpts=PTS-STARTPTS,"
            f"crop=w='iw/(1+0.06*min(t/{dur},1))':h='ih/(1+0.06*min(t/{dur},1))':"
            f"x='(iw-ow)/2':y='(ih-oh)/2',scale={width}:{height},setsar=1"
        )
    return base + move + f"[v{idx}]"


def _scene_audio_filter(audio_input_idx, out_idx, duration) -> str:
    return (
        f"[{audio_input_idx}:a]"
        "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
        f"apad,atrim=duration={duration},asetpts=PTS-STARTPTS[a{out_idx}]"
    )


def build_filter_complex(scenes, logo, captions, width=WIDTH, height=HEIGHT, fps=FPS,
                         logo_opacity=0.4) -> str:
    """Assemble the full ``-filter_complex`` string.

    Video inputs occupy indices ``0..N-1``, audio inputs ``N..2N-1``, the logo
    (when present) the next index, then one input per caption overlay.
    ``captions`` is a list of ``{"start": s, "end": e}`` (paths become inputs).
    """
    n = len(scenes)
    captions = captions or []
    stmts: list[str] = []

    for i, scene in enumerate(scenes):
        stmts.append(_scene_video_filter(i, scene, width, height, fps))
    vconcat = "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vcat]"
    stmts.append(vconcat)

    for i, scene in enumerate(scenes):
        stmts.append(_scene_audio_filter(n + i, i, scene.duration))
    aconcat = "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[acat]"
    stmts.append(aconcat)

    cur = "vcat"
    idx = 2 * n
    if logo:
        # Scale, drop to the configured opacity, and add a soft dark shadow so the
        # wordmark stays legible over light Maps backgrounds as well as dark cards.
        stmts.append(
            f"[{idx}:v]format=rgba,colorchannelmixer=aa={logo_opacity},scale=220:-1,"
            f"split[lo][losh];[losh]colorchannelmixer=rr=0:gg=0:bb=0,"
            f"boxblur=6:1[losh2];[losh2][lo]overlay=4:4[logofx]"
        )
        stmts.append(f"[{cur}][logofx]overlay=W-w-48:48[vlogo]")
        cur = "vlogo"
        idx += 1
    for j, cap in enumerate(captions):
        cap_idx = idx + j
        stmts.append(
            f"[{cur}][{cap_idx}:v]overlay=0:0:"
            f"enable='between(t,{cap['start']:.3f},{cap['end']:.3f})'[c{j}]"
        )
        cur = f"c{j}"
    if cur != "vout":
        stmts.append(f"[{cur}]null[vout]")

    return ";".join(stmts)


def build_ffmpeg_args(scenes, logo_path, captions, out_path, crf=21,
                      width=WIDTH, height=HEIGHT, fps=FPS, logo_opacity=0.4) -> list[str]:
    captions = captions or []
    args: list[str] = ["ffmpeg", "-y"]
    for scene in scenes:
        if scene.kind == "still":
            args += ["-loop", "1", "-framerate", str(fps), "-t", str(scene.duration),
                     "-i", scene.video]
        else:
            args += ["-i", scene.video]
    for scene in scenes:
        args += ["-i", scene.audio]
    if logo_path:
        args += ["-i", logo_path]
    for cap in captions:
        args += ["-i", cap["path"]]

    fc = build_filter_complex(scenes, logo=bool(logo_path), captions=captions,
                              width=width, height=height, fps=fps,
                              logo_opacity=logo_opacity)
    args += [
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "[acat]",
        "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        out_path,
    ]
    return args


def compose(scenes, out_path, captions=None, logo_path=None, crf=21,
            width=WIDTH, height=HEIGHT, fps=FPS, logo_opacity=0.4) -> str:
    """Render the final mp4. Raises RuntimeError with ffmpeg's stderr on failure;
    inputs are never deleted, so a failed render leaves everything for --resume."""
    args = build_ffmpeg_args(scenes, logo_path, captions, out_path, crf, width, height,
                             fps, logo_opacity)
    proc = subprocess.run(args, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-25:])
        raise RuntimeError(f"ffmpeg compose failed:\n{tail}")
    return out_path


def ffprobe_duration(path) -> float:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, check=True,
    )
    return float(proc.stdout.strip())


def has_audio_stream(path) -> bool:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=codec_type", "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True,
    )
    return "audio" in proc.stdout


def gate_render(path, min_seconds=90, max_seconds=150):
    """Enforce the render contract; raise RenderGateError (keeping artifacts)."""
    dur = ffprobe_duration(path)
    if not (min_seconds <= dur <= max_seconds):
        raise RenderGateError(
            f"duration {dur:.1f}s outside [{min_seconds}, {max_seconds}]s"
        )
    if not has_audio_stream(path):
        raise RenderGateError("render has no audio stream")
    return dur


# --- Screen Studio composite (openscreen-ported inset + zoom) ---------------

def _lerp_rgb(c1, c2, t):
    return tuple(round(a + (b - a) * t) for a, b in zip(c1, c2))


def _hex_rgb(value, default):
    if isinstance(value, str) and value.startswith("#") and len(value) >= 7:
        return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
    return default


def screen_effect_assets(out_dir, brand, layout, width=WIDTH, height=HEIGHT):
    """Generate the shared composite assets once per render: a dark branded
    gradient background, a rounded-corner alpha mask, and a soft drop-shadow.
    Returns ``{bg, mask, shadow, shadow_pad}`` (openscreen compositeLayout.ts)."""
    import os

    from PIL import Image, ImageDraw, ImageFilter

    os.makedirs(out_dir, exist_ok=True)
    top = _hex_rgb(brand.get("bg_alt"), (27, 38, 50))
    bottom = _hex_rgb(brand.get("bg"), (14, 17, 22))

    # Vertical gradient (small then upscaled = smooth + fast).
    strip = Image.new("RGB", (1, 256))
    for i in range(256):
        strip.putpixel((0, i), _lerp_rgb(top, bottom, i / 255))
    bg = strip.resize((width, height))
    bg_path = os.path.join(out_dir, "fx_bg.png")
    bg.save(bg_path)

    iw, ih, radius = layout.width, layout.height, layout.border_radius
    mask = Image.new("L", (iw, ih), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, iw - 1, ih - 1], radius=radius, fill=255)
    mask_path = os.path.join(out_dir, "fx_mask.png")
    mask.save(mask_path)

    pad = layout.shadow_blur * 2
    shadow = Image.new("RGBA", (iw + 2 * pad, ih + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        [pad, pad, pad + iw, pad + ih], radius=radius, fill=layout.shadow_color)
    shadow = shadow.filter(ImageFilter.GaussianBlur(layout.shadow_blur))
    shadow_path = os.path.join(out_dir, "fx_shadow.png")
    shadow.save(shadow_path)

    return {"bg": bg_path, "mask": mask_path, "shadow": shadow_path, "shadow_pad": pad}


def apply_screen_effects(clip, duration, zoom_spec, layout, assets, out_path,
                         width=WIDTH, height=HEIGHT, fps=FPS, is_still=False):
    """Composite one recorded clip into the Screen-Studio look: keyframed zoom,
    then the recording inset on the branded background with rounded corners and a
    soft shadow. Output is exactly ``duration`` seconds at 1080p. ``is_still``
    composites a screenshot fallback (a single looped frame)."""
    from auditreel import effects

    iw, ih, ix, iy = layout.width, layout.height, layout.x, layout.y
    pad = assets["shadow_pad"]
    sx, sy = ix - pad + layout.shadow_dx, iy - pad + layout.shadow_dy
    zoom = (effects.zoom_crop_filter(zoom_spec, width, height) + ","
            if zoom_spec is not None else "")

    fc = (
        f"[0:v]fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,"
        f"tpad=stop_mode=clone:stop_duration={duration},trim=duration={duration},"
        f"setpts=PTS-STARTPTS,{zoom}"
        f"scale={iw}:{ih},setsar=1,format=yuva420p[rec];"
        f"[2:v]format=gray[msk];[rec][msk]alphamerge[rounded];"
        f"[1:v]scale={width}:{height},trim=duration={duration},setpts=PTS-STARTPTS[bg];"
        f"[bg][3:v]overlay={sx}:{sy}[bgsh];"
        f"[bgsh][rounded]overlay={ix}:{iy}[out]"
    )
    src_input = (["-loop", "1", "-t", str(duration), "-i", clip] if is_still
                 else ["-i", clip])
    args = [
        "ffmpeg", "-y",
        *src_input,
        "-loop", "1", "-t", str(duration), "-i", assets["bg"],
        "-loop", "1", "-t", str(duration), "-i", assets["mask"],
        "-loop", "1", "-t", str(duration), "-i", assets["shadow"],
        "-filter_complex", fc, "-map", "[out]",
        "-r", str(fps), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "12", out_path,
    ]
    proc = subprocess.run(args, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-20:])
        raise RuntimeError(f"screen-effects composite failed:\n{tail}")
    return out_path


# --- synthetic cursor (openscreen spring smoothing + sendcmd overlay) --------

_CURSOR_TIP = (3, 3)


def _cursor_sprite(path, scale=2):
    """A classic pointer arrow (white fill, dark outline) with the tip near the
    top-left, sized for a 1080p overlay."""
    from PIL import Image, ImageDraw

    pts = [(2, 2), (2, 40), (12, 30), (19, 47), (26, 44), (19, 27), (33, 27)]
    pts = [(x * scale, y * scale) for x, y in pts]
    w = max(x for x, _ in pts) + 4
    h = max(y for _, y in pts) + 4
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(img).polygon(pts, fill=(255, 255, 255, 255), outline=(18, 20, 24, 255))
    img.save(path)
    return path


def cursor_cmd_lines(frames, width, height, fps, tip=_CURSOR_TIP) -> str:
    """A sendcmd script that walks the overlay to each frame's cursor position.
    ``frames`` is a list of (x, y) fractions; the sprite tip lands on the point."""
    lines = []
    for i, (nx, ny) in enumerate(frames):
        t = i / fps
        x = int(round(nx * width)) - tip[0]
        y = int(round(ny * height)) - tip[1]
        lines.append(f"{t:.3f} overlay x {x}, overlay y {y};")
    return "\n".join(lines) + "\n"


def overlay_cursor(clip, waypoints_x, waypoints_y, duration, out_path,
                   width=WIDTH, height=HEIGHT, fps=FPS):
    """Burn a spring-smoothed synthetic cursor onto a recorded clip (its own pass,
    so the sendcmd only drives this one overlay). Returns ``out_path``."""
    import os

    from auditreel import effects

    work = os.path.dirname(out_path) or "."
    sprite = _cursor_sprite(os.path.join(work, "cursor_sprite.png"))
    frames = effects.smoothed_cursor_path(waypoints_x, waypoints_y, duration, fps)
    cmd_path = os.path.join(work, os.path.basename(out_path) + ".cursor.cmd")
    with open(cmd_path, "w") as fh:
        fh.write(cursor_cmd_lines(frames, width, height, fps))

    fc = (
        f"[0:v]fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,tpad=stop_mode=clone:stop_duration={duration},"
        f"trim=duration={duration},setpts=PTS-STARTPTS,sendcmd=f='{cmd_path}'[base];"
        f"[base][1:v]overlay=x=0:y=0[out]"
    )
    args = [
        "ffmpeg", "-y", "-i", clip, "-loop", "1", "-t", str(duration), "-i", sprite,
        "-filter_complex", fc, "-map", "[out]",
        "-r", str(fps), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "12", out_path,
    ]
    proc = subprocess.run(args, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-20:])
        raise RuntimeError(f"cursor overlay failed:\n{tail}")
    return out_path
