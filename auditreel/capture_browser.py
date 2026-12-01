"""Fail-closed browser runtime and profile policy for live AuditReel capture."""

from __future__ import annotations

import fcntl
import hashlib
import importlib.metadata
import json
import platform
import re
import shutil
import subprocess
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path


PROVIDER = "patchright"
WRAPPER_VERSION = importlib.metadata.version("patchright")
RUNTIME_SCHEMA = "auditreel.browser-runtime/v2"
PROFILE_SCHEMA = "auditreel.chrome-profile/v1"
CONSUMER_MAPS_LANE = "consumer_maps"
PLACES_UI_LANE = "places_ui"
CHROME_CHANNEL = "chrome"
BUNDLED_CHANNEL = "bundled"

GOOGLE_AUTH_COOKIES = frozenset({
    "SID", "HSID", "SSID", "APISID", "SAPISID", "__Secure-1PSID",
    "__Secure-3PSID", "__Secure-1PAPISID", "__Secure-3PAPISID",
})


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def signed_out_google_context(context) -> bool:
    """Return true without exposing cookie values when no Google auth cookie exists."""
    cookies = context.cookies("https://www.google.com")
    return not any(str(item.get("name") or "") in GOOGLE_AUTH_COOKIES for item in cookies)


@dataclass(frozen=True)
class CaptureBrowserConfig:
    lane: str
    provider: str
    channel: str
    profile_dir: Path
    signed_out_required: bool
    humanize: bool
    required: bool

    def session_kwargs(self) -> dict:
        return {
            "provider": self.provider,
            "browser_channel": None if self.channel == BUNDLED_CHANNEL else self.channel,
            "profile_kind": self.lane,
            "signed_out_required": self.signed_out_required,
            "humanize": self.humanize,
        }


@dataclass(frozen=True)
class BrowserRuntime:
    provider: str
    wrapper_version: str
    browser_channel: str
    browser_version: str
    tier: str
    platform: str
    binary_path: str
    binary_sha256: str
    profile_kind: str
    signed_out_required: bool
    humanize: bool

    def to_dict(self) -> dict:
        return {"schema": RUNTIME_SCHEMA, **asdict(self)}


def _lane_settings(settings: dict, lane: str) -> dict:
    root = settings.get("capture_browser")
    if not isinstance(root, dict):
        raise RuntimeError("capture_browser settings are required for live capture")
    value = root.get(lane)
    if not isinstance(value, dict):
        raise RuntimeError(f"capture_browser.{lane} settings are required for live capture")
    return value


def _is_personal_chrome_path(profile: Path) -> bool:
    lowered = str(profile.expanduser().resolve(strict=False)).casefold().replace("\\", "/")
    return (
        "/library/application support/google/chrome" in lowered
        or "/appdata/local/google/chrome/user data" in lowered
        or "/.config/google-chrome" in lowered
    )


def config_from_settings(settings: dict,
                         lane: str = CONSUMER_MAPS_LANE) -> CaptureBrowserConfig:
    if lane not in {CONSUMER_MAPS_LANE, PLACES_UI_LANE}:
        raise RuntimeError(f"unknown capture browser lane: {lane}")
    value = _lane_settings(settings, lane)
    provider = str(value.get("provider") or "")
    channel = str(value.get("channel") or "")
    required = value.get("required", True) is True
    humanize = value.get("humanize", False) is True
    signed_out_required = value.get(
        "signed_out_required", lane == CONSUMER_MAPS_LANE,
    ) is True
    profile_value = str(value.get("profile_dir") or "")
    if not required:
        raise RuntimeError(f"capture_browser.{lane}.required must be true")
    if provider != PROVIDER:
        raise RuntimeError(f"capture_browser.{lane} requires provider=patchright")
    if humanize:
        raise RuntimeError(
            "Patchright humanize must remain disabled; AuditReel owns narration timing"
        )
    if not profile_value:
        raise RuntimeError(f"capture_browser.{lane}.profile_dir is required")
    profile = Path(profile_value).expanduser()
    lowered = str(profile).casefold()
    if _is_personal_chrome_path(profile):
        raise RuntimeError("live capture must never use a personal Chrome data directory")
    if any(item in lowered for item in ("cloakbrowser-profile", "chromium-profile")):
        raise RuntimeError("live capture cannot reuse CloakBrowser or a legacy profile")
    if lane == CONSUMER_MAPS_LANE:
        if channel != CHROME_CHANNEL:
            raise RuntimeError("consumer Maps capture requires channel=chrome")
        if not signed_out_required:
            raise RuntimeError("consumer Maps capture must require a signed-out profile")
    else:
        if channel != BUNDLED_CHANNEL:
            raise RuntimeError("Places UI capture requires channel=bundled")
        if signed_out_required:
            raise RuntimeError("Places UI capture must not claim signed-out consumer evidence")
    return CaptureBrowserConfig(
        lane, provider, channel, profile, signed_out_required, humanize, required,
    )


def _chrome_binary() -> Path:
    candidates = [
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    ]
    for command in ("google-chrome-stable", "google-chrome", "chrome"):
        resolved = shutil.which(command)
        if resolved:
            candidates.append(Path(resolved))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise RuntimeError("Google Chrome Stable is unavailable for consumer Maps capture")


def runtime_metadata_is_current(value: dict | None, *, channel: str,
                                signed_out_required: bool,
                                compare_installed: bool = False) -> bool:
    runtime = value or {}
    binary_hash = str(runtime.get("binary_sha256") or "")
    valid = (
        runtime.get("schema") == RUNTIME_SCHEMA
        and runtime.get("provider") == PROVIDER
        and runtime.get("wrapper_version") == WRAPPER_VERSION
        and runtime.get("browser_channel") == channel
        and runtime.get("signed_out_required") is signed_out_required
        and bool(str(runtime.get("browser_version") or ""))
        and re.fullmatch(r"[0-9a-f]{64}", binary_hash) is not None
    )
    if not valid or not compare_installed:
        return valid
    try:
        installed = require_runtime(
            PROVIDER,
            None if channel == BUNDLED_CHANNEL else channel,
            False,
            signed_out_required,
            CONSUMER_MAPS_LANE if signed_out_required else PLACES_UI_LANE,
        )
    except RuntimeError:
        return False
    return (
        runtime.get("browser_version") == installed.browser_version
        and runtime.get("binary_sha256") == installed.binary_sha256
    )


@lru_cache(maxsize=8)
def require_runtime(provider: str = PROVIDER,
                    browser_channel: str | None = None,
                    humanize: bool = False,
                    signed_out_required: bool = False,
                    profile_kind: str = "ephemeral") -> BrowserRuntime:
    if provider != PROVIDER:
        raise RuntimeError("live capture cannot fall back from Patchright")
    if browser_channel not in {None, CHROME_CHANNEL}:
        raise RuntimeError("live capture supports only bundled Chromium or Chrome Stable")
    if humanize:
        raise RuntimeError("Patchright humanize is incompatible with timed AuditReel actions")
    try:
        from patchright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Patchright is required for live capture") from exc
    wrapper_version = importlib.metadata.version("patchright")
    if wrapper_version != WRAPPER_VERSION:
        raise RuntimeError(
            f"Patchright wrapper drift: expected {WRAPPER_VERSION}, found {wrapper_version}"
        )
    if browser_channel == CHROME_CHANNEL:
        binary = _chrome_binary()
        tier = "branded"
        channel = CHROME_CHANNEL
    else:
        playwright = sync_playwright().start()
        try:
            binary = Path(playwright.chromium.executable_path).resolve()
        finally:
            playwright.stop()
        tier = "bundled"
        channel = BUNDLED_CHANNEL
    if not binary.is_file():
        raise RuntimeError(
            "Patchright Chromium is unavailable; run `uv run patchright install chromium`"
        )
    try:
        version_output = subprocess.run(
            [str(binary), "--version"], capture_output=True, text=True,
            check=True, timeout=15,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"{channel} browser version could not be identified") from exc
    match = re.search(r"(\d+(?:\.\d+){2,3})", version_output)
    if not match:
        raise RuntimeError(f"{channel} browser version could not be identified")
    return BrowserRuntime(
        provider=PROVIDER,
        wrapper_version=wrapper_version,
        browser_channel=channel,
        browser_version=match.group(1),
        tier=tier,
        platform=f"{platform.system().lower()}-{platform.machine().lower()}",
        binary_path=str(binary),
        binary_sha256=_sha256(binary),
        profile_kind=profile_kind,
        signed_out_required=signed_out_required,
        humanize=False,
    )


def profile_lock_path(profile_dir: str | Path) -> Path:
    profile = Path(profile_dir)
    return profile.parent / f"{profile.name}.lock"


@contextmanager
def profile_lock(profile_dir: str | Path):
    """Prevent concurrent browser processes from opening one persistent profile."""
    target = profile_lock_path(profile_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = target.open("a+")
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                f"AuditReel browser profile is already in use: {Path(profile_dir)}"
            ) from None
        yield target
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def profile_is_available(profile_dir: str | Path) -> bool:
    try:
        with profile_lock(profile_dir):
            return True
    except RuntimeError:
        return False


def write_runtime_manifest(path: str | Path, runtime: BrowserRuntime, *,
                           recording_path: str | Path | None = None) -> Path:
    payload = runtime.to_dict()
    if recording_path is not None:
        recording = Path(recording_path)
        if not recording.is_file():
            raise RuntimeError("browser recording is missing from runtime manifest")
        payload["recording_path"] = str(recording.resolve())
        payload["recording_sha256"] = _sha256(recording)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, indent=2, sort_keys=True))
    return destination
