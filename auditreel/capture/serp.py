# @status: green — ordered-results reading and fair competitor choice
# @issues: none
# @todo: none
#
# The competitor is the one number in the reel the prospect cannot check for
# themselves in five seconds, so it carries the most weight and deserves the most
# suspicion. Every rejection reason here corresponds to a way a previous run
# produced a comparison that looked fair and was not: a directory page standing in
# for a business, a sponsored slot read as a rank, a well-ranked competitor whose
# website was dead (Thomas Roofing, 2026-08-01).
#
# Nothing here reaches the network except `http_probe`; the selection logic takes
# the probe result as an argument so it can be tested without one.

"""Read an ordered results page and choose a defensible competitor."""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

# Aggregators, review sites and social profiles. A result pointing at one of these
# is not a business a customer would hire; it is a list of businesses.
DIRECTORY_HOSTS = frozenset({
    "yelp.com", "angi.com", "angieslist.com", "thumbtack.com", "bbb.org",
    "homeadvisor.com", "porch.com", "houzz.com", "networx.com", "buildzoom.com",
    "facebook.com", "instagram.com", "nextdoor.com", "yellowpages.com",
    "manta.com", "mapquest.com", "birdeye.com", "expertise.com", "trustpilot.com",
    # Manufacturer "find a contractor" locators and editorial best-of lists. These
    # outrank real businesses constantly and are not businesses a customer hires;
    # the first live Example run picked the GAF locator and it 403'd both probes.
    "gaf.com", "owenscorning.com", "certainteed.com", "malarkeyroofing.com",
    "iko.com", "tamko.com", "local.yahoo.com", "yahoo.com",
})

CONTROL_SITES = ("https://example.com", "https://www.iana.org", "https://www.wikipedia.org")

_SUFFIXES = re.compile(
    r"\b(company|co|inc|incorporated|llc|l\.l\.c|ltd|corp|corporation|"
    r"roofing|roofers|roof|and|&)\b", re.I,
)
_NON_WORD = re.compile(r"[^a-z0-9\s]")


class ComparabilityFailure(Exception):
    """Raised when a competitor cannot be shown beside the target honestly."""


@dataclass(frozen=True)
class OrganicResult:
    position: int
    name: str
    url: str
    snippet: str = ""
    is_sponsored: bool = False


def _host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def is_directory(url: str) -> bool:
    host = _host(url)
    return any(host == d or host.endswith("." + d) for d in DIRECTORY_HOSTS)


def normalise_name(name: str) -> str:
    """Strip punctuation and trade/entity words so name variants compare equal.

    "Example & Sons Roofing Company" and "Example and Sons Roofing" have to resolve to
    the same business, because reporting a present business as absent is the worst
    error this pipeline can make.
    """
    lowered = _NON_WORD.sub(" ", name.lower())
    stripped = _SUFFIXES.sub(" ", lowered)
    return " ".join(stripped.split())


def dedupe(results: list[OrganicResult]) -> list[OrganicResult]:
    """Collapse pagination overlap and renumber, keeping first appearance.

    Google served four repeated URLs across six pages on the first Example run. The
    narration says how many results were examined out loud, so counting a result
    twice is a false statement about the search, not a cosmetic problem.
    """
    seen: set[str] = set()
    unique: list[OrganicResult] = []
    for r in results:
        if r.url in seen:
            continue
        seen.add(r.url)
        unique.append(OrganicResult(
            position=len(unique) + 1, name=r.name, url=r.url,
            snippet=r.snippet, is_sponsored=r.is_sponsored,
        ))
    return unique


def find_target(results: list[OrganicResult], name_variants: list[str]) -> OrganicResult | None:
    """The target's own result, or None when it is genuinely absent.

    A directory page carrying the target's name is not the target: the customer who
    clicks it lands on Yelp, not on the business.
    """
    wanted = {normalise_name(v) for v in name_variants if normalise_name(v)}
    for r in results:
        if is_directory(r.url):
            continue
        candidate = normalise_name(r.name)
        if not candidate:
            continue
        if candidate in wanted or any(w and (w in candidate or candidate in w) for w in wanted):
            return r
    return None


def pick_competitor(
    results: list[OrganicResult],
    target_position: int | None,
    probe_ok,
) -> OrganicResult | None:
    """The highest-ranked result that passes every comparability test, else None.

    `target_position` is None when the target is absent, in which case every organic
    result ranks above it by definition.
    """
    ceiling = target_position if target_position is not None else float("inf")
    for r in sorted(results, key=lambda r: r.position):
        if r.is_sponsored:
            continue
        if r.position >= ceiling:
            continue
        if is_directory(r.url):
            continue
        if not probe_ok(r.url):
            continue
        return r
    return None


# ------------------------------------------------------------------------ probes


PROBEABLE_SCHEMES = frozenset({"http", "https"})


def http_probe(url: str, timeout: float = 15.0) -> str:
    """The status code as a string, or a short failure token. Never raises.

    The target comes off a Google results page, so it is attacker-influenceable in
    principle. urllib will open file://, ftp:// and friends without comment, which
    turns a liveness check on a competitor's website into a fetch of whatever the URL
    happens to name, from the operator's own network. Only http and https are a
    website, so only those are probed.
    """
    if urlparse(url).scheme.lower() not in PROBEABLE_SCHEMES:
        return "error:UnsupportedScheme"

    req = urllib.request.Request(
        url, method="GET",
        headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                               "AppleWebKit/537.36 (KHTML, like Gecko) "
                               "Chrome/150.0.0.0 Safari/537.36"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return str(resp.status)
    except urllib.error.HTTPError as exc:
        return str(exc.code)
    except Exception as exc:                                   # noqa: BLE001
        return f"error:{type(exc).__name__}"


def assert_probe_log(log: list[tuple[str, float]], min_gap_s: float = 60.0) -> None:
    """Two 200s, far enough apart that one transient success cannot pass for uptime."""
    if len(log) < 2:
        raise ComparabilityFailure(
            f"competitor website needs two probes, got {len(log)}"
        )
    codes = [c for c, _ in log]
    if any(c != "200" for c in codes):
        raise ComparabilityFailure(
            f"competitor website did not return 200 on every probe: {codes}"
        )
    gap = abs(log[-1][1] - log[0][1])
    if gap < min_gap_s:
        raise ComparabilityFailure(
            f"competitor website probes were {gap:.0f}s apart; {min_gap_s:.0f}s minimum. "
            "Two hits in quick succession prove one moment, not that the site is up."
        )


def assert_controls_healthy(controls: dict[str, bool]) -> None:
    """At least one unrelated site must be reachable.

    Without this, "the competitor's site is up" and "our network is up" are the same
    observation, and a local outage would silently disqualify a healthy business.
    """
    if not any(controls.values()):
        raise ComparabilityFailure(
            f"every control site failed ({sorted(controls)}); the network is not "
            "healthy, so no probe result about the competitor means anything"
        )
