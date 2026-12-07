# @status: amber — brief-driven rewrite of the proven Example capture; not yet run live
# @issues: the Example take was produced by the hardcoded predecessor. The moves are
#          unchanged and the pure parts are tested, but this file has not itself driven
#          a live Google session. Expect the first run of a new brief to shake it out.
# @todo: run once against a real brief, then drop this to green.
#
# The whole Required Video Sequence in one take: search, absence, competitor, friction.
# Profiles are reached by place id rather than by searching Maps, which keeps the session
# to a single submitted query — the cheapest thing you can do against a rate limiter.
#
# The competitor is verified BEFORE filming (two 200s, 65s apart, controls healthy), so
# nothing here can discover a disqualifying fact halfway through a take.
#
# Every capture spends against a daily cap. Read the brief first, fail on a missing
# field, and only then open a browser.

"""Record one audit reel's evidence: search, absence, competitor, friction."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from auditreel.capture import brief as brief_mod
from auditreel.capture import browser as capture_browser
from auditreel.capture import hygiene, performance, serp, session, timebase
from auditreel.capture import window_recorder as recorder
from auditreel.capture.session import (
    ABSENCE_LOST,
    CAPTCHA,
    OK,
    SIGNED_IN,
    log,
    mark,
)


def capture_profile(page, party, label: str, evidence: dict) -> dict:
    page.goto(party.profile_url, wait_until="domcontentloaded")
    page.wait_for_timeout(5000)
    facts = page.evaluate(session.ACTION_ROW_JS)
    page.screenshot(path=str(Path(evidence["_shots"]) / f"{label}.png"))
    evidence[label] = facts
    log(f"{label}: website_control={facts['website_control_present']} "
        f"add_website_box={'yes' if facts['add_website_box'] else 'no'} "
        f"peers={facts['peer_controls']} title={facts['title']!r}")
    return facts


def run(sess, evidence: dict, brief) -> int:
    ctx = sess.context
    shots = Path(evidence["_shots"])
    ctx.grant_permissions(["geolocation"], origin="https://www.google.com")
    ctx.set_geolocation(brief.geolocation)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_default_timeout(45000)

    page.goto("https://www.google.com/", wait_until="domcontentloaded")
    # Wait for paint, not for a fixed delay. A Playwright recording opens on a white
    # frame, drops to a dark background for a second or so while the page loads, then
    # settles white. A fixed 1200ms put the dark marker on the dark stretch, where it
    # cleared the detection threshold by too little to be found.
    page.locator('textarea[name="q"], input[name="q"]').first.wait_for(
        state="visible", timeout=30000)
    page.wait_for_timeout(1800)
    evidence["head_flash_event_ms"] = page.evaluate(timebase.flash_script())
    log(f"head flash {evidence['head_flash_event_ms']}")
    page.wait_for_timeout(700)

    if not session.signed_out(page):
        log("ABORT: signed in")
        return SIGNED_IN
    evidence["signed_out_verified"] = True

    steps = performance.type_plan(brief.query)
    log(f"typing {brief.query!r} ({performance.typing_seconds(steps):.2f}s)")
    mark(page, evidence, "typing_start")
    session.perform_typing(page, steps)
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(2600)
    if session.challenged(page):
        session.checkpoint(evidence["_run_dir"], "captcha", {"url": page.url})
        log("CAPTCHA: stopping immediately")
        return CAPTCHA
    mark(page, evidence, "first_results")
    page.screenshot(path=str(shots / "02-first-results.png"))

    results = []
    query_url = brief.query.replace(" ", "+")
    for index in range(brief.pages):
        if index:
            page.goto(f"https://www.google.com/search?q={query_url}&start={index * 10}",
                      wait_until="domcontentloaded")
            page.wait_for_timeout(1600)
            if session.challenged(page):
                session.checkpoint(evidence["_run_dir"], "captcha",
                                   {"url": page.url, "page": index + 1})
                return CAPTCHA
        for item in page.evaluate(session.EXTRACT_JS):
            results.append(serp.OrganicResult(
                position=len(results) + 1, name=item["name"], url=item["url"],
                snippet=item["snippet"], is_sponsored=item["is_sponsored"]))
        session.perform_scroll(page, seed=f"{brief.query}-{index}")
        page.screenshot(path=str(shots / f"03-results-page-{index + 1}.png"))
        log(f"page {index + 1}: running {len(results)}")
    mark(page, evidence, "pagination_end")

    unique = serp.dedupe(results)
    evidence["results"] = [r.__dict__ for r in unique]
    evidence["results_examined"] = len(unique)
    target = serp.find_target(unique, list(brief.prospect.variants))
    evidence["target_found"] = target.__dict__ if target else None
    log(f"target {'at ' + str(target.position) if target else 'ABSENT'} of {len(unique)}")
    if target is not None:
        # The reel's headline is an absence claim. If the target turned up this time,
        # this capture and the last one disagree and neither is safe to narrate.
        session.checkpoint(evidence["_run_dir"], "absence-lost", evidence)
        log("target now PRESENT; absence claim withdrawn rather than re-litigated")
        return ABSENCE_LOST

    host = brief.competitor.website.split("//")[-1].split("/")[0].lower()
    competitor = next((r for r in unique if host in r.url.lower()), None)
    evidence["competitor_in_this_capture"] = competitor.__dict__ if competitor else None
    log(f"competitor this capture: {competitor.position if competitor else 'MISSING'}")

    mark(page, evidence, "competitor_profile")
    capture_profile(page, brief.competitor, "06-competitor-profile", evidence)
    mark(page, evidence, "competitor_site")
    page.goto(brief.competitor.website, wait_until="domcontentloaded")
    page.wait_for_timeout(3200)
    page.screenshot(path=str(shots / "05-competitor-site.png"))
    evidence["competitor_site_final_url"] = page.url

    mark(page, evidence, "prospect_profile")
    capture_profile(page, brief.prospect, "07-prospect-profile", evidence)

    page.wait_for_timeout(900)
    evidence["tail_flash_event_ms"] = page.evaluate(timebase.flash_script())
    log(f"tail flash {evidence['tail_flash_event_ms']}")
    page.wait_for_timeout(1000)
    evidence["video_raw"] = str(page.video.path()) if page.video else None
    return OK


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    args = ap.parse_args()

    run_dir = Path(args.run_dir).resolve()
    brief = brief_mod.load(run_dir / "brief.json")
    log(f"brief: {brief.run} — {brief.query!r}, {brief.pages} pages")

    shots = run_dir / "screenshots"
    recordings = run_dir / "recordings"
    profile = run_dir / "chrome-profile"
    for d in (shots, recordings, profile):
        d.mkdir(parents=True, exist_ok=True)
    hygiene.write_profile_prefs(profile)

    competitor = json.loads((run_dir / "competitor.json").read_text())["competitor"]
    evidence: dict = {
        "query": brief.query,
        "competitor_verified": competitor,
        "_run_dir": str(run_dir),
        "_shots": str(shots),
    }

    with recorder.browser_session(
        headless=False, user_data_dir=str(profile),
        browser_channel=capture_browser.CHROME_CHANNEL,
        signed_out_required=True,
        profile_kind=capture_browser.CONSUMER_MAPS_LANE,
        record_video_dir=str(recordings),
        record_video_size={"width": 1920, "height": 1080},
    ) as sess:
        code = run(sess, evidence, brief)

    evidence.pop("_run_dir", None)
    evidence.pop("_shots", None)
    session.checkpoint(run_dir, "final-session", evidence)
    log(f"closed with code {code}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
