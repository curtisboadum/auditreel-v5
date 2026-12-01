# @status: green, exercises auditreel/compose.py
# @issues: none
# @todo: none

"""compose.py, ffmpeg filtergraph/arg builders and the render+probe gate."""

import shutil
import subprocess
from pathlib import Path

import pytest

from auditreel import compose

HAVE_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None

SCENES = [
    compose.SceneClip("s0.png", "a0.mp3", kind="still", duration=1.0),
    compose.SceneClip("s1.mp4", "a1.mp3", kind="clip", duration=1.0),
    compose.SceneClip("s2.png", "a2.mp3", kind="still", duration=1.0),
]


CAPS = [{"path": "cap0.png", "start": 0.0, "end": 1.5},
        {"path": "cap1.png", "start": 1.5, "end": 3.0}]


def test_filter_complex_concats_all_streams():
    fc = compose.build_filter_complex(SCENES, logo=True, captions=CAPS)
    assert "concat=n=3:v=1:a=0" in fc
    assert "concat=n=3:v=0:a=1" in fc
    assert "[vout]" in fc
    assert "[acat]" in fc


def test_stills_get_gentle_breath_clips_get_push():
    fc = compose.build_filter_complex(SCENES, logo=False, captions=None)
    # Cards (stills) get a barely-there 1.04 breath, NOT a Ken-Burns pan; raw
    # clips get the animated-crop push. SCENES has 2 stills + 1 clip.
    assert fc.count("zoompan") == 2
    assert "1.04" in fc               # gentle card breath ceiling
    assert fc.count("crop=w='iw/(1+0.06") == 1  # one clip push
    assert "tpad=stop_mode=clone" in fc


def test_cursor_cmd_lines_place_tip_on_point():
    frames = [(0.5, 0.5), (0.25, 0.75)]
    text = compose.cursor_cmd_lines(frames, 1000, 800, fps=10, tip=(3, 3))
    lines = text.strip().splitlines()
    assert lines[0] == "0.000 overlay x 497, overlay y 397;"   # 500-3, 400-3
    assert lines[1] == "0.100 overlay x 247, overlay y 597;"   # 250-3, 600-3


def test_composited_scene_conforms_without_extra_zoom():
    scenes = [compose.SceneClip("fx.mp4", "a.mp3", kind="composited", duration=5.0)]
    fc = compose.build_filter_complex(scenes, logo=False, captions=None)
    assert "zoompan" not in fc                 # zoom already baked in
    assert "crop=w='iw/(1+0.06" not in fc      # no extra push
    assert "trim=duration=5.0" in fc


def test_logo_and_caption_overlays_included():
    fc = compose.build_filter_complex(SCENES, logo=True, captions=CAPS)
    assert "colorchannelmixer=aa=0.4" in fc  # logo at 40% alpha
    assert fc.count("enable='between(t,") == 2  # one gated overlay per caption
    assert "between(t,1.500,3.000)" in fc


def test_no_logo_still_overlays_captions():
    fc = compose.build_filter_complex(SCENES, logo=False, captions=CAPS)
    assert "colorchannelmixer=aa=0.4" not in fc  # no logo
    assert "enable='between(t," in fc


def test_ffmpeg_args_input_flags_and_encode_settings():
    args = compose.build_ffmpeg_args(
        SCENES, logo_path="logo.png", captions=CAPS,
        out_path="final.mp4", crf=21,
    )
    joined = " ".join(args)
    # Stills are looped image inputs; clips and overlays are plain.
    assert args.count("-loop") == 2
    # 3 scene videos + 3 scene audios + 1 logo + 2 captions = 9 inputs.
    assert args.count("-i") == 9
    assert "libx264" in joined
    assert "-crf 21" in joined
    assert "+faststart" in joined
    assert "-map [vout]" in joined
    assert "-map [acat]" in joined
    assert "-pix_fmt yuv420p" in joined


def _color_clip(path, seconds, color, sr_audio=False):
    args = ["ffmpeg", "-y", "-f", "lavfi", "-i",
            f"color=c={color}:s=640x360:d={seconds}:r=30"]
    args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(args, check=True, capture_output=True)


def _still(path, color):
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                    f"color=c={color}:s=640x360:d=1", "-frames:v", "1", str(path)],
                   check=True, capture_output=True)


def _tone(path, seconds, freq):
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                    f"sine=frequency={freq}:duration={seconds}",
                    "-c:a", "libmp3lame", str(path)], check=True, capture_output=True)


@pytest.mark.smoke
@pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg/ffprobe not installed")
def test_end_to_end_render_and_gate(tmp_path):
    from auditreel import captions

    scenes = []
    for i, (kind, color, freq) in enumerate([
        ("still", "navy", 220), ("clip", "teal", 330), ("still", "maroon", 440),
    ]):
        vid = tmp_path / (f"s{i}.png" if kind == "still" else f"s{i}.mp4")
        aud = tmp_path / f"a{i}.mp3"
        if kind == "still":
            _still(vid, color)
        else:
            _color_clip(vid, 3, color)
        _tone(aud, 2.0, freq)
        scenes.append(compose.SceneClip(str(vid), str(aud), kind=kind, duration=2.0))

    # Real caption overlay PNGs so the burn path is exercised end to end.
    align = {"characters": list("hi there"),
             "character_start_times_seconds": [i * 0.2 for i in range(8)],
             "character_end_times_seconds": [i * 0.2 + 0.2 for i in range(8)]}
    events = captions.caption_events([{"offset": 0.0, "alignment": align}])
    caps = captions.render_caption_pngs(events, str(tmp_path / "caps"),
                                        captions.CaptionStyle(font_size=28),
                                        width=640, height=360)
    assert caps and Path(caps[0]["path"]).exists()

    out = tmp_path / "final.mp4"
    compose.compose(scenes, out_path=str(out), captions=caps,
                    logo_path=None, crf=28, width=640, height=360)
    assert out.exists()

    dur = compose.ffprobe_duration(str(out))
    assert 5.0 <= dur <= 7.0  # 3 x 2s
    assert compose.has_audio_stream(str(out)) is True
    # Gate raises when the real 90-150s window is applied to this 6s clip.
    with pytest.raises(compose.RenderGateError):
        compose.gate_render(str(out), min_seconds=90, max_seconds=150)
    # And passes with a matching window.
    compose.gate_render(str(out), min_seconds=5, max_seconds=7)
