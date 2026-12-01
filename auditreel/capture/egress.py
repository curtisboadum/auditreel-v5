# @status: green — egress verification gate (plan section 2)
# @issues: none
# @todo: none
#
# Local-finder ordering is geo- and personalisation-sensitive. A ranking captured from
# Bogota is not what an Orlando customer sees, and no wording in the manifest makes it
# so. This module is the hard stop in front of that: order-sensitive claims require a
# signed-out session on verified US egress, full stop.
#
# The last run shipped a reel whose headline claim was captured from Colombian egress.
# That is the failure this file exists to make impossible to repeat by accident.

"""Verify where this machine appears to be before any Google request is made."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import Any

REQUIRED_COUNTRY = "US"
LOOKUP_URL = "https://ipinfo.io/json"
TIMEOUT_S = 12


class EgressBlocked(Exception):
    """Raised when the capture may not proceed from this network position."""


@dataclass(frozen=True)
class Egress:
    ip: str
    country: str
    region: str
    city: str
    org: str
    raw: dict[str, Any]

    @property
    def is_us(self) -> bool:
        return self.country.upper() == REQUIRED_COUNTRY

    def describe(self) -> str:
        return f"{self.country} / {self.region} / {self.city} ({self.org})"

    def to_manifest(self, verified_at: str) -> dict[str, Any]:
        return {
            "ip_country": self.country.upper(),
            "region": self.region,
            "org": self.org,
            "verified_at": verified_at,
        }


def lookup(url: str = LOOKUP_URL) -> Egress:
    """Ask where we appear to be. Uses curl rather than a Python HTTP client so the
    answer reflects the machine's actual routing, VPN included."""
    proc = subprocess.run(
        ["curl", "-s", "--max-time", str(TIMEOUT_S), url],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise EgressBlocked(
            f"could not determine egress ({url} unreachable). Refusing to capture "
            "blind: an unverified network position cannot back a ranking claim."
        )
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise EgressBlocked(f"egress lookup returned unparseable data: {exc}") from exc

    return Egress(
        ip=data.get("ip", ""),
        country=data.get("country", ""),
        region=data.get("region", ""),
        city=data.get("city", ""),
        org=data.get("org", ""),
        raw=data,
    )


def require_us_egress(egress: Egress | None = None) -> Egress:
    """Gate for order-sensitive capture. Raises unless egress resolves to the US.

    Deliberately offers no override flag. An override would be used exactly once, at
    the end of a long session, on the run that mattered.
    """
    current = egress or lookup()
    if not current.is_us:
        raise EgressBlocked(
            f"egress is {current.describe()}, not {REQUIRED_COUNTRY}.\n"
            "Rank, ordering and 'what a customer sees' claims require US egress and a "
            "signed-out session.\n"
            "Fix: switch the VPN to a US exit (Florida preferred for an Orlando "
            "target), then re-run. Nothing is captured until this passes."
        )
    return current


def classify_session(*, signed_out: bool, egress: Egress) -> str:
    """Map the session to the manifest's `session_class`.

    `signed_in_fallback` remains usable for facts that are not order-sensitive —
    profile fields, review counts, website state — and the manifest invariants refuse
    to let it back anything that is.
    """
    return "signed_out_us" if (signed_out and egress.is_us) else "signed_in_fallback"
