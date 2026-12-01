"""Runtime DOM evidence emitted while the browser performance is recorded."""

from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from auditreel.evidence import BoundingBox


@dataclass(frozen=True)
class PerformanceEvent:
    action_id: str
    timestamp_seconds: float
    url: str
    expected_text: str
    observed_text: str
    target_role: str
    selector: str
    bbox: BoundingBox
    scroll_x: float
    scroll_y: float
    screenshot_sha256: str
    target_type: str = "visible_element"
    container_bbox: BoundingBox | None = None
    observed_controls: tuple[str, ...] = ()
    expected_absent_control: str | None = None

    def __post_init__(self):
        if isinstance(self.bbox, dict):
            object.__setattr__(self, "bbox", BoundingBox.from_value(self.bbox))
        if isinstance(self.container_bbox, dict):
            object.__setattr__(self, "container_bbox", BoundingBox.from_value(self.container_bbox))
        object.__setattr__(self, "observed_controls", tuple(self.observed_controls or ()))

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class PerformanceTrace:
    events: tuple[PerformanceEvent, ...]
    verified_target_site: str | None = None
    controlled_origin: str | None = None
    capture_entrypoint: str | None = None
    schema: str = "auditreel.performance-trace/v2"

    def __post_init__(self):
        object.__setattr__(self, "events", tuple(
            item if isinstance(item, PerformanceEvent) else PerformanceEvent(**item)
            for item in self.events
        ))

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, value: dict) -> "PerformanceTrace":
        return cls(
            events=tuple(value.get("events") or ()),
            verified_target_site=value.get("verified_target_site"),
            controlled_origin=value.get("controlled_origin"),
            capture_entrypoint=value.get("capture_entrypoint"),
            schema=value.get("schema") or "auditreel.performance-trace/v1",
        )

    def write(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True))


def _allowed_source(url: str, verified_target_site: str | None,
                    controlled_origin: str | None = None) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").casefold()
    if controlled_origin:
        controlled = urlparse(controlled_origin)
        if (parsed.scheme, parsed.hostname, parsed.port) == (
                controlled.scheme, controlled.hostname, controlled.port):
            return parsed.hostname in {"127.0.0.1", "localhost"}
    if host == "google.com" or host.endswith(".google.com"):
        return parsed.path == "/search" or parsed.path.startswith("/maps")
    if verified_target_site:
        target = (urlparse(verified_target_site).hostname or "").casefold()
        return bool(target and (host == target or host.endswith("." + target)))
    return False


def validate_trace(trace: PerformanceTrace, actions) -> list[str]:
    errors: list[str] = []
    if trace.schema != "auditreel.performance-trace/v2":
        errors.append("campaign performance trace must use v2 absence evidence")
    events = {event.action_id: event for event in trace.events}
    for action in actions:
        if action.action_type not in {"zoom", "spotlight", "circle"}:
            continue
        event = events.get(action.action_id)
        if event is None:
            errors.append(f"{action.action_id}: missing runtime target")
            continue
        if not _allowed_source(event.url, trace.verified_target_site, trace.controlled_origin):
            errors.append(f"{action.action_id}: unapproved source domain")
        if event.target_role != action.target_role:
            errors.append(f"{action.action_id}: runtime target role mismatch")
        expected = " ".join(action.expected_text.casefold().split())
        observed = " ".join(event.observed_text.casefold().split())
        if event.target_type == "missing_control":
            controls = {" ".join(value.casefold().split()) for value in event.observed_controls}
            absent = " ".join((event.expected_absent_control or "").casefold().split())
            if action.target_role != "profile_actions" or absent != "website":
                errors.append(f"{action.action_id}: invalid missing-control assertion")
            if not controls or any(absent in value for value in controls):
                errors.append(f"{action.action_id}: Website control is present or controls are missing")
            if event.container_bbox is None:
                errors.append(f"{action.action_id}: missing-control container geometry is absent")
        elif event.target_type != "visible_element":
            errors.append(f"{action.action_id}: unknown runtime target type")
        elif expected and expected not in observed:
            errors.append(f"{action.action_id}: expected text is not visible")
        if event.container_bbox is None:
            errors.append(f"{action.action_id}: live container geometry is absent")
        elif max(
            abs(event.bbox.x - event.container_bbox.x),
            abs(event.bbox.y - event.container_bbox.y),
            abs(event.bbox.width - event.container_bbox.width),
            abs(event.bbox.height - event.container_bbox.height),
        ) > 12:
            errors.append(f"{action.action_id}: target differs from live container by over 12px")
        if (event.bbox.x < 0 or event.bbox.y < 0
                or event.bbox.x + event.bbox.width > 1920
                or event.bbox.y + event.bbox.height > 1080):
            errors.append(f"{action.action_id}: runtime target is not fully visible")
        if event.bbox.width * event.bbox.height > 1920 * 1080 * .20:
            errors.append(f"{action.action_id}: runtime target box is too broad")
        if (not event.selector
                or not re.fullmatch(r"[0-9a-f]{64}", event.screenshot_sha256)):
            errors.append(f"{action.action_id}: runtime provenance incomplete")
        if abs(event.timestamp_seconds - action.start_seconds) > .15:
            errors.append(f"{action.action_id}: runtime action is more than 150ms from plan")
    return errors
