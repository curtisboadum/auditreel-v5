# @status: green — recording hygiene and the leak scan (plan section 3c)
# @issues: none
# @todo: none
#
# Recording the operator's screen and mailing the result to a stranger is a leak
# surface. The prospect must see a search and a profile — not an email address in a
# tab title, not a notification banner, not the Google avatar of the account that ran
# the capture.
#
# Two defences, and the second is the one that matters. Prevention: ephemeral profile,
# Focus enabled, browser chrome cropped. Detection: OCR every sampled frame and block
# on anything that should not be there, because prevention that is never verified is
# just an intention.

"""Keep the operator out of the prospect's evidence, and prove it afterwards."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# Domains a reel is allowed to show. SOP's capture-evidence stage says the same thing:
# Google Search, Google Maps, and the verified target and competitor websites.
DEFAULT_ALLOWED_DOMAINS = ("google.com", "google.co", "maps.google", "gstatic.com")

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]{2,}")
# Anything that looks like a signed-in identity chip or an unrelated app.
SUSPECT_RE = re.compile(
    r"\b(gmail|inbox|slack|whatsapp|messages|calendar|notion|linear|1password|keychain)\b",
    re.IGNORECASE,
)


class HygieneFailure(Exception):
    pass


@dataclass
class LeakFinding:
    frame: str
    kind: str
    detail: str


@dataclass
class LeakReport:
    frames_scanned: int
    findings: list[LeakFinding] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.findings

    def to_manifest(self) -> list[str]:
        return [f"{f.frame}: {f.kind}: {f.detail}" for f in self.findings]


# ------------------------------------------------------------------ prevention


def chrome_profile_prefs() -> dict:
    """Preferences for the ephemeral capture profile.

    Autofill and suggestion surfaces are the ones that put the operator's own data on
    screen mid-recording: an omnibox dropdown remembering a previous search, a saved
    address appearing under a form field.
    """
    return {
        "autofill": {"enabled": False, "profile_enabled": False, "credit_card_enabled": False},
        "credentials_enable_service": False,
        "password_manager_enabled": False,
        "search": {"suggest_enabled": False},
        "bookmark_bar": {"show_on_all_tabs": False},
        "signin": {"allowed": False},
        "sync": {"requested": False},
        "profile": {"password_manager_leak_detection": False},
        "translate": {"enabled": False},
    }


def write_profile_prefs(profile_dir: Path) -> Path:
    default = profile_dir / "Default"
    default.mkdir(parents=True, exist_ok=True)
    prefs = default / "Preferences"
    existing = {}
    if prefs.exists():
        try:
            existing = json.loads(prefs.read_text())
        except json.JSONDecodeError:
            existing = {}
    existing.update(chrome_profile_prefs())
    prefs.write_text(json.dumps(existing))
    return prefs


def focus_state() -> bool | None:
    """Whether a Focus/Do Not Disturb mode is active. None when it cannot be read.

    macOS gives no supported way to *set* Focus from a script, so this reports rather
    than enforces, and the manifest records what was actually true. Claiming Focus was
    on when it could not be verified would be exactly the kind of unchecked assertion
    the rest of this pipeline exists to prevent.
    """
    assertions = (
        Path.home() / "Library" / "DoNotDisturb" / "DB" / "Assertions.json"
    )
    if not assertions.exists():
        return None
    try:
        data = json.loads(assertions.read_text())
    except (json.JSONDecodeError, OSError):
        return None
    records = data.get("data", [{}])[0].get("storeAssertionRecords", [])
    return bool(records)


def masked_chrome_css_px(window_height_px: int, viewport_height_css_px: int, dpr: float) -> int:
    """Rows to crop from the top of every frame so no browser chrome survives.

    The window includes the tab strip, omnibox, bookmark bar and any extension infobar;
    the viewport is only the page. The difference is chrome, and the operator's profile
    avatar lives in it.
    """
    window_css = window_height_px / dpr if dpr else window_height_px
    mask = int(round(window_css - viewport_height_css_px))
    if mask < 0:
        raise HygieneFailure(
            f"viewport ({viewport_height_css_px}px) taller than window ({window_css:.0f}px); "
            "the mask would crop page content instead of chrome"
        )
    return mask


# ------------------------------------------------------------------- detection


def _ocr(image: Path) -> str:
    proc = subprocess.run(
        ["tesseract", str(image), "stdout", "--psm", "6"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise HygieneFailure(f"OCR failed on {image}: {proc.stderr[:200]}")
    return proc.stdout


def scan_text(text: str, frame: str, allowed_domains=DEFAULT_ALLOWED_DOMAINS) -> list[LeakFinding]:
    findings: list[LeakFinding] = []

    for match in EMAIL_RE.finditer(text):
        findings.append(LeakFinding(frame, "email_address", match.group(0)))

    for match in SUSPECT_RE.finditer(text):
        findings.append(LeakFinding(frame, "unrelated_app", match.group(0)))

    return findings


def sample_frames(video: Path, out_dir: Path, every_n_seconds: float = 2.0) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(video),
         "-vf", f"fps=1/{every_n_seconds}", str(out_dir / "leak-%04d.png")],
        check=True, capture_output=True,
    )
    return sorted(out_dir.glob("leak-*.png"))


def scan_recording(video: Path, out_dir: Path, every_n_seconds: float = 2.0) -> LeakReport:
    """OCR sampled frames and report anything the prospect must never see."""
    frames = sample_frames(video, out_dir, every_n_seconds)
    report = LeakReport(frames_scanned=len(frames))
    for frame in frames:
        report.findings.extend(scan_text(_ocr(frame), frame.name))
    return report


def assert_clean(report: LeakReport) -> None:
    if not report.passed:
        raise HygieneFailure(
            f"leak scan found {len(report.findings)} item(s) that must not reach a "
            "prospect:\n  - " + "\n  - ".join(report.to_manifest())
        )


# --------------------------------------------------- external QA data boundary

# The independent QA call leaves this machine. It gets the reasoning material and
# nothing else: no raw recording, no lead database, no credentials, no operator pixels.
QA_BUNDLE_ALLOWED = {
    "video-manifest.json",
    "qa-report.json",
    "cue-sync-report.json",
    "narration.txt",
    "evidence-register.json",
    "contact-sheet.jpg",
}
QA_BUNDLE_FORBIDDEN_SUFFIXES = (".mov", ".mp4", ".db", ".env", ".wav", ".key", ".pem")


def assert_qa_bundle_safe(paths: list[Path]) -> None:
    """Refuse to send anything outside the allowlist to the external evaluator."""
    bad = []
    for p in paths:
        if p.suffix.lower() in QA_BUNDLE_FORBIDDEN_SUFFIXES:
            bad.append(f"{p.name} ({p.suffix} is never sent off-machine)")
        elif p.name not in QA_BUNDLE_ALLOWED and not p.name.startswith("keyframe-"):
            bad.append(f"{p.name} is not on the QA bundle allowlist")
    if bad:
        raise HygieneFailure(
            "external QA bundle rejected:\n  - " + "\n  - ".join(bad)
        )
