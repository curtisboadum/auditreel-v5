# @status: green — audio normalisation and final delivery checks (SOP Steps 44, 46)
# @issues: none
# @todo: none
#
# ffmpeg 8.1.2, argv-only, inputs preserved, every master probed and hashed.
#
# The loudness targets are the SOP's: -16 LUFS integrated, true peak under -1 dBTP.
# Two-pass loudnorm rather than one, because single-pass is a live estimator and lands
# a decibel or so off — which is the difference between passing the gate and arguing
# with it.

"""Normalise the mix, then prove the delivered file is what it claims to be."""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

TARGET_LUFS = -16.0
LUFS_TOLERANCE = 0.5
MAX_TRUE_PEAK_DB = -1.0
MAX_LRA = 11.0

# Ask the limiter for headroom below the delivery ceiling rather than for the ceiling
# itself. loudnorm aims at its TP target and lands within a few hundredths of it, so
# asking for -1.0 produces files measured at -0.99 — over the limit, blocked, and
# indistinguishable in the report from audio that is genuinely too hot.
TRUE_PEAK_MARGIN_DB = 0.5

# SOP Step 46: no black frames. An ungranted screen recording and a broken asset path
# both look like this.
#
# These thresholds account for limited-range YUV, where black is Y=16 rather than Y=0.
# A naive "mean < 12" never fires on a genuinely black h264 frame, which is how a
# black-frame check can sit in a pipeline for months without ever having worked.
# Real page content, even a dark theme, has bright text somewhere: YMAX lands near 235.
MIN_MEAN_LUMA = 20.0
MIN_BRIGHT_FRACTION = 0.25


class MixError(Exception):
    pass


@dataclass(frozen=True)
class Loudness:
    integrated_lufs: float
    true_peak_db: float
    lra: float
    threshold: float

    @property
    def passed(self) -> bool:
        return (
            abs(self.integrated_lufs - TARGET_LUFS) <= LUFS_TOLERANCE
            and self.true_peak_db <= MAX_TRUE_PEAK_DB
            and self.lra <= MAX_LRA
        )

    def reasons(self) -> list[str]:
        out = []
        if abs(self.integrated_lufs - TARGET_LUFS) > LUFS_TOLERANCE:
            out.append(
                f"integrated {self.integrated_lufs:.2f} LUFS, target {TARGET_LUFS} "
                f"+/-{LUFS_TOLERANCE}"
            )
        if self.true_peak_db > MAX_TRUE_PEAK_DB:
            out.append(f"true peak {self.true_peak_db:.2f} dBTP exceeds {MAX_TRUE_PEAK_DB}")
        if self.lra > MAX_LRA:
            out.append(f"loudness range {self.lra:.1f} LU exceeds {MAX_LRA}")
        return out


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["ffmpeg", "-hide_banner", *args], capture_output=True, text=True)


def measure_loudness(path: Path) -> Loudness:
    """Pass one of loudnorm: measure without changing anything."""
    proc = _run([
        "-i", str(path), "-af",
        f"loudnorm=I={TARGET_LUFS}:TP={MAX_TRUE_PEAK_DB}:LRA=11:print_format=json",
        "-f", "null", "-",
    ])
    start = proc.stderr.rfind("{")
    end = proc.stderr.rfind("}")
    if start == -1 or end == -1:
        raise MixError(f"loudnorm produced no measurement for {path}")
    data = json.loads(proc.stderr[start : end + 1])
    return Loudness(
        integrated_lufs=float(data["input_i"]),
        true_peak_db=float(data["input_tp"]),
        lra=float(data["input_lra"]),
        threshold=float(data["input_thresh"]),
    )


def normalise(src: Path, dst: Path) -> Loudness:
    """Two-pass loudnorm. The source is never modified; a new file is written."""
    if src.resolve() == dst.resolve():
        raise MixError("refusing to normalise in place; write a new file")

    m = measure_loudness(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    proc = _run([
        "-y", "-v", "error", "-i", str(src), "-af",
        f"loudnorm=I={TARGET_LUFS}:TP={MAX_TRUE_PEAK_DB - TRUE_PEAK_MARGIN_DB}:LRA=11:"
        f"measured_I={m.integrated_lufs}:measured_TP={m.true_peak_db}:"
        f"measured_LRA={m.lra}:measured_thresh={m.threshold}:linear=true:print_format=summary",
        # Mastering is an audio operation. Copying the video stream keeps a render's
        # picture bit-identical; re-encoding h264 to fix a level costs a generation of
        # quality for nothing. Harmless on audio-only sources, which have no video map.
        "-c:v", "copy",
        "-ar", "48000", str(dst),
    ])
    if proc.returncode != 0:
        raise MixError(f"loudnorm pass two failed: {proc.stderr.strip()[:300]}")
    return measure_loudness(dst)


def has_clipping(path: Path) -> bool:
    proc = _run(["-v", "info", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"])
    for line in proc.stderr.splitlines():
        if "max_volume" in line:
            return float(line.split("max_volume:")[1].strip().split()[0]) >= 0.0
    raise MixError(f"could not measure peak for {path}")


def frame_stats(video: Path, at_seconds: float) -> tuple[float, float]:
    """Mean luma and brightest-pixel fraction at a timestamp."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-f", "lavfi",
         f"movie={video}:sp={at_seconds},signalstats",
         "-show_entries", "frame_tags=lavfi.signalstats.YAVG,lavfi.signalstats.YMAX",
         "-read_intervals", "%+#1", "-of", "json"],
        capture_output=True, text=True,
    )
    frames = json.loads(proc.stdout or "{}").get("frames", [])
    if not frames:
        raise MixError(f"could not sample {video} at {at_seconds}s")
    tags = frames[0].get("tags", {})
    return (
        float(tags.get("lavfi.signalstats.YAVG", 0)),
        float(tags.get("lavfi.signalstats.YMAX", 0)) / 255.0,
    )


def find_black_frames(video: Path, duration_s: float, samples: int = 12) -> list[float]:
    """Timestamps that are effectively black. SOP Step 46 allows none.

    Both conditions must hold, not either. The brand's own cards sit on #0E1116, which
    has a mean luma of about 17 — darker than the threshold — while carrying bright
    accent text. Testing mean alone would condemn every CTA frame in the reel; a frame
    is only black when it is dark AND contains nothing bright.
    """
    black = []
    for i in range(samples):
        t = duration_s * (i + 0.5) / samples
        mean, bright = frame_stats(video, t)
        if mean < MIN_MEAN_LUMA and bright < MIN_BRIGHT_FRACTION:
            black.append(round(t, 2))
    return black


def poster(video: Path, dst: Path, at_seconds: float) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    proc = _run(["-y", "-v", "error", "-ss", str(at_seconds), "-i", str(video),
                 "-frames:v", "1", "-q:v", "2", str(dst)])
    if proc.returncode != 0 or not dst.exists():
        raise MixError(f"could not write poster: {proc.stderr.strip()[:200]}")
    return dst


def contact_sheet(video: Path, dst: Path, duration_s: float, cols: int = 3, rows: int = 3) -> Path:
    """A 9-point sheet for the human review gate: the whole reel at a glance."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    n = cols * rows
    every = max(1.0, duration_s / n)
    proc = _run(["-y", "-v", "error", "-i", str(video),
                 "-vf", f"fps=1/{every:.4f},scale=560:-1,tile={cols}x{rows}",
                 "-frames:v", "1", "-q:v", "3", str(dst)])
    if proc.returncode != 0 or not dst.exists():
        raise MixError(f"could not write contact sheet: {proc.stderr.strip()[:200]}")
    return dst


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe(path: Path) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration,size:stream=codec_name,codec_type,width,height,r_frame_rate",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(proc.stdout)
    video = next((s for s in data["streams"] if s.get("codec_type") == "video"), {})
    audio = next((s for s in data["streams"] if s.get("codec_type") == "audio"), {})
    num, _, den = (video.get("r_frame_rate") or "0/1").partition("/")
    return {
        "duration_s": float(data["format"]["duration"]),
        "size_bytes": int(data["format"]["size"]),
        "width": video.get("width"),
        "height": video.get("height"),
        "fps": float(num) / float(den or 1),
        "video_codec": video.get("codec_name"),
        "audio_codec": audio.get("codec_name"),
        "sha256": sha256(path),
    }
