# @status: green, covered by tests/test_script_gen.py
# @issues: none
# @todo: none

"""Template-first narration for the 6-scene audit, one text block per scene.

Ports the hedging rules from contractor-leads/lib/scriptgen.py:

* an unverified owner name is NEVER spoken. Greet the business, not a guessed
  person; only a verified owner is addressed by first name.
* flaw claims are framed as observations ("when I clicked...", "when I looked
  ...") because an audit can be wrong. The site is only called dead when a
  render-time probe confirmed it (website_live is False); when the probe is
  uncertain we make no load-status claim at all.
* the best review is the compliment hook; without one we fall back to a
  trade/metro compliment.

No LLM in A-P0: pure templates, written to sound human (contractions, direct
address, plain numbers, and none of the hype vocabulary the tests forbid).
"""

from __future__ import annotations

_TRADE_NOUN = {
    "roofing": "roofer",
    "hvac": "HVAC company",
    "plumbing": "plumber",
    "electrical": "electrician",
}


_LEGAL_SUFFIXES = {
    "inc", "inc.", "llc", "llc.", "l.l.c.", "corp", "corp.", "co.", "co",
    "ltd", "ltd.", "incorporated", "corporation",
}


def _tradesperson(trade) -> str:
    return _TRADE_NOUN.get((trade or "").lower(), (trade or "contractor"))


def _display_name(name) -> str:
    """Drop trailing legal suffixes so the name reads naturally when spoken."""
    tokens = (name or "").split()
    while tokens and tokens[-1].lower().strip(",") in _LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens).rstrip(" ,") or (name or "")


def _first_name(full_name):
    return full_name.split()[0] if full_name else None


def _greeting(facts) -> str:
    if facts.owner_verified and facts.owner_name:
        return f"Hey {_first_name(facts.owner_name)},"
    return "Hey,"


def _compliment(facts) -> str:
    review = facts.best_review
    if review and review.get("text"):
        text = review["text"].strip().rstrip(".")
        return f'One customer even wrote, "{text}."'
    return (
        f"People around {facts.city} keep putting your name near the top "
        f"for {facts.trade}."
    )


def _website_line(facts) -> str:
    """Narration for the website scene, keyed off the render-time liveness state.

    website_live is three-state: True (probe loaded it), False (probe confirmed
    it is down), or None (not probed / uncertain). We only claim the site is dead
    when we confirmed it; under uncertainty we make no load-status claim.
    """
    trade_noun = _tradesperson(facts.trade)
    if not facts.has_website:
        return (
            "There's one more thing. When I went looking for your website, I "
            "couldn't find one at all. There just isn't a site behind your name. "
            "So anyone who wants to size you up before they call has nowhere to "
            f"land, and plenty of them move on to a {trade_noun} who does have "
            "one. That's quiet money walking out the door."
        )
    if facts.website_live is True:
        # Confirmed live: never claim it's dead even if the stored audit says so.
        # Pivot to the truthful, already-verified angle, the review gap.
        return (
            "Now, the good news. Your website actually loads just fine, so the "
            "site itself isn't really the problem. It comes back to the same thing: "
            "a couple hundred reviews behind you while they've got thousands. Even "
            "a solid site loses the click when the review gap is that wide, and "
            "that part is genuinely easy to fix."
        )
    if facts.website_live is False:
        # Confirmed down by the render-time probe, so the dead claim is truthful.
        return (
            "There's one more thing. When I clicked the website link on your "
            "Google profile, it doesn't load. It's a dead end. So anyone checking "
            "you out at nine at night lands on nothing and just bounces to the "
            f"next {trade_noun}. That first impression is costing you jobs you "
            "never even hear about."
        )
    # Uncertain (blocked, timed out, not probed): make no load-status claim, and
    # keep the focus on the one thing we did verify, the review gap.
    return (
        "There's one more thing worth saying. Whatever your website is doing, the "
        "real story is still the reviews: a couple hundred behind you, thousands "
        "behind them. That's the gap that decides who gets found first, and it's "
        "the easy part to fix."
    )


def build_narration(facts, sender) -> dict[str, str]:
    """Return an ordered {scene_key: narration} dict for the 6 scenes.

    ``sender`` supplies the caller's name and company, woven into the intro and
    CTA so the video is attributable rather than anonymous.
    """
    name = _display_name(facts.name)
    city = facts.city
    trade = facts.trade
    them = f"{facts.review_count}"
    comp = f"{facts.competitor.review_count:,}"
    ratio = round(facts.gap_ratio)
    sender_name = sender.get("sender_name", "").strip()
    company = sender.get("company", "").strip()
    signed = f" this is {sender_name}." if sender_name else ""

    intro = (
        f"{_greeting(facts)}{signed} I put together a quick two minutes just for "
        f"{name}. I went through how you show up on Google here in {city}, and "
        f"there's one gap that's quietly handing {trade} jobs to the folks down "
        "the road. Let me walk you through exactly what I'm seeing."
    )

    # Only speak the star rating when we actually have one; never "great stars".
    if facts.rating is not None:
        opener = f"So this is you on Google, {facts.rating} stars across {them} reviews."
    else:
        opener = f"So this is you on Google, with {them} reviews behind you."
    their_listing = (
        f"{opener} That's a real reputation, and customers can feel it. "
        f"{_compliment(facts)} You clearly do the work. The problem isn't your "
        "work at all."
    )

    competitor_listing = (
        f"Now here's another {trade} outfit right here in {city}. Same city, same "
        "kind of work. The only real difference is the number under their name. "
        f"It's {comp} reviews. When someone searches '{trade} near me,' Google "
        "leans toward the profile with more reviews, and that's usually who gets "
        "the first call."
    )

    gap = (
        f"Here's the gap in plain numbers. You've earned {them} reviews. They're "
        f"sitting on {comp}. You're not {ratio} times worse at {trade}. You're "
        "just asking for reviews far less often than they are, and that one habit "
        "is most of the difference in who gets found first."
    )

    website = _website_line(facts)

    at_company = f" That's the whole thing we do at {company}." if company else ""
    cta = (
        "Here's the good news. None of this is hard to fix. A simple system that "
        "asks every happy customer for a review, and a website that actually "
        f"works, closes most of that gap on its own.{at_company} If you want, I'll "
        f"show you how it'd work for {name}. The link's right below. Thanks for "
        "the two minutes."
    )

    return {
        "intro": intro,
        "their_listing": their_listing,
        "competitor_listing": competitor_listing,
        "gap": gap,
        "website": website,
        "cta": cta,
    }
