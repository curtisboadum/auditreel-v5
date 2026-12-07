# @status: green — deterministic music bed and SFX synthesis (SOP Steps 42-43)
# @issues: none
# @todo: none
#
# Steps 42 and 43 have never been implemented; the reels have shipped silent under the
# narration. Rather than licensing a track, the bed is synthesised here: it is
# deterministic, it is ours, and there is no rights question on a file being emailed to
# a stranger who never asked for it.
#
# Step 42's brief, held to literally: professional, forward movement, no cinematic
# overstatement, no vocals, no distracting percussion, clearly below narration. That
# rules out a beat. What is left that still moves is a slow harmonic swell — a root, a
# fifth, and an octave, breathing against each other on different cycles.

"""Synthesise the music bed and the four permitted sound effects."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

SAMPLE_RATE = 48000

# Sits about 22 LU under a -16 LUFS narration, which keeps it audible as texture and
# useless as a distraction. Step 42: "Music should never compete with spoken evidence."
BED_GAIN_DB = -30.0

SFX_GAIN_DB = {"click": -18.0, "whoosh": -20.0, "transition": -22.0}

# D minor, low. Chosen because it sits under a male-range voice without fighting it.
ROOT_HZ = 73.42      # D2
FIFTH_HZ = 110.00    # A2
OCTAVE_HZ = 146.83   # D3


@dataclass(frozen=True)
class SfxSpec:
    kind: str
    path: Path
    gain_db: float


def _ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True, capture_output=True)


def synth_bed(out: Path, duration_s: float) -> Path:
    """Three sines on different slow tremolo cycles, low-passed to remove any edge.

    The differing tremolo rates (0.07/0.05/0.031 Hz) never realign inside a two-minute
    reel, so the bed keeps evolving instead of looping audibly under the voice.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    d = f"{duration_s:.3f}"

    # `tremolo` refuses anything below 0.1 Hz, which is far faster than a bed should
    # breathe, so the LFO is written as a volume expression instead.
    def swell(peak: float, hz: float, depth: float) -> str:
        return (
            f"volume='{peak}*({1 - depth:.3f}+{depth:.3f}"
            f"*sin(2*PI*{hz}*t))':eval=frame"
        )

    filt = (
        f"sine=frequency={ROOT_HZ}:duration={d}:sample_rate={SAMPLE_RATE}[a];"
        f"sine=frequency={FIFTH_HZ}:duration={d}:sample_rate={SAMPLE_RATE}[b];"
        f"sine=frequency={OCTAVE_HZ}:duration={d}:sample_rate={SAMPLE_RATE}[c];"
        f"[a]{swell(0.90, 0.070, 0.30)}[a1];"
        f"[b]{swell(0.55, 0.050, 0.35)}[b1];"
        f"[c]{swell(0.30, 0.031, 0.40)}[c1];"
        "[a1][b1][c1]amix=inputs=3:normalize=0,"
        "lowpass=f=520,"
        # Long fades so the bed arrives and leaves without anyone noticing an edit.
        f"afade=t=in:st=0:d=2.5,afade=t=out:st={max(0.0, duration_s - 3.0):.3f}:d=3.0,"
        "aformat=channel_layouts=stereo[bed]"
    )
    _ffmpeg(["-filter_complex", filt, "-map", "[bed]", "-t", d, str(out)])
    return out


def synth_click(out: Path) -> Path:
    """A soft UI click for a search submit or a result opening. Not a snap."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg([
        "-filter_complex",
        f"sine=frequency=1650:duration=0.045:sample_rate={SAMPLE_RATE},"
        "afade=t=out:st=0.006:d=0.039,lowpass=f=5200,"
        "aformat=channel_layouts=stereo",
        str(out),
    ])
    return out


def synth_whoosh(out: Path) -> Path:
    """Brown noise swept downward: motion, without an impact."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg([
        "-filter_complex",
        f"anoisesrc=duration=0.42:color=brown:sample_rate={SAMPLE_RATE}:seed=7,"
        "highpass=f=180,lowpass=f=2400,"
        "afade=t=in:st=0:d=0.12,afade=t=out:st=0.14:d=0.28,"
        "aformat=channel_layouts=stereo",
        str(out),
    ])
    return out


def synth_transition(out: Path) -> Path:
    """A short rising swell for the one moment the reel changes register."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg([
        "-filter_complex",
        f"anoisesrc=duration=0.7:color=pink:sample_rate={SAMPLE_RATE}:seed=11,"
        "highpass=f=400,lowpass=f=3000,"
        "afade=t=in:st=0:d=0.5,afade=t=out:st=0.5:d=0.2,"
        "aformat=channel_layouts=stereo",
        str(out),
    ])
    return out


SYNTHS = {
    "click": synth_click,
    "whoosh": synth_whoosh,
    "transition": synth_transition,
}


def build_all(run_dir: Path, duration_s: float) -> dict[str, object]:
    """Produce every audio asset a manifest may reference, and return the manifest
    fragment describing them."""
    audio = run_dir / "audio"
    bed = synth_bed(audio / "bed.wav", duration_s)

    specs = []
    for kind, synth in SYNTHS.items():
        path = synth(audio / f"{kind}.wav")
        specs.append(SfxSpec(kind=kind, path=path, gain_db=SFX_GAIN_DB[kind]))

    return {
        "bed": {
            "path": str(bed.relative_to(run_dir)),
            "gain_db": BED_GAIN_DB,
            "generated": True,
        },
        "available_sfx": {
            s.kind: {"path": str(s.path.relative_to(run_dir)), "gain_db": s.gain_db}
            for s in specs
        },
    }
