# Case study: the V5 pilot

The public demo is a real V5 pilot run against public Google listings. It is useful precisely because it is not a mock: the capture, the timebase, the narration and the gates all ran against a live session.

> **Status:** `AWAITING_HUMAN_APPROVAL`. The pilot was not sent to the business and is not a client deliverable. The names are visible because the audit is only credible if you can see the session it came from.

## The run

| | |
|---|---|
| Output | 103.6 s, 1920×1080, 30 fps, H.264/AAC |
| QA | 27/28 checks passed; one non-blocking advisory |
| Claim provenance | 100% of 7 sentences |
| Capture | one take, 81.2 s of footage, signed-out Chrome, US egress (Florida) |
| Search | `roofing contractors Orlando Florida`, six pages, 58 unique organic results |
| Target | absent from the 58 results examined |
| Timebase | luma-flash method, 0.85 frames drift, confidence 1.00 |
| Voice | Fish Audio, one full-context request, 1,441 characters, real word timestamps |
| Speech check | WER 1.8%; every number exact |
| Mastering | −15.90 LUFS integrated, −1.42 dBTP peak |

## What was captured

One signed-out session on a fresh profile. The egress record is US/Florida (AS141039 PacketHub), stamped at `18:44:31Z`; the capture is stamped at `18:26:57Z`. The runbook requires preflight before a take, so this pilot's ordering is a gap to tighten on the next live run, not a claim that the check happened first. The search was submitted once; the results were paged six times. The target business was not in the 58 unique organic results. The competitor appeared at organic position 3, carried a working website control, and had 371 reviews against the target's 32.

The recording is authoritative. The manifest's beats and cues are expressed in raw recording seconds and resolved through the same timebase the narration uses. Every ordering, ranking and absence claim binds to the signed-out US capture. The signed-in reads are confined to review counts and ratings, which are not order-sensitive.

## What the gates caught

The pilot's own review was not a rubber stamp.

- **Caption contrast.** The first pass put white text mid-fade over a light Maps page. The caption plate now resolves ahead of the text, so the text fades against the plate, never the page. The scrim went from 0.72 to 0.86.
- **A competitor pricing claim.** “A way to ask for a price” was true — the competitor site carries a *Request an estimate* button — but the evidence record did not say so. The record was corrected before the sentence could stand.
- **“Same city.”** The review-count evidence did not establish the city. Both records now carry the addresses, both in Orlando.
- **One advisory.** `cropped_screenshots_present` remained non-blocking: every shot is a full viewport capture. The check is recorded as a gap, not hidden.

## What the demo does not prove

- It is one pilot, not a statistical claim about the product.
- The newer reusable capture path accepts a per-run brief. Its components have tests, but an end-to-end live run of that newer path is not established.
- The reel never shows the competitor's search-result row. The rank is real and evidenced, and the comparison card labels it as organic position 3; but the row itself sat below the fold at the moment of capture. The spoken line is the softer “I opened one near the top”, which the footage supports.
- Two beats hold real screenshots with a slow push rather than footage, because their narration runs longer than the footage of them.
- The independent reviewer's strongest objection was that one locked-template line turns the verified “no website control” finding into an unproven customer-friction narrative. That is a template decision, not a per-run one, and it is the next content change rather than a code change.

## What I would tighten next

1. **Preflight ordering.** Make the egress `verified_at` earlier than `captured_at` a hard build gate. The pilot's record is stamped after the capture; the runbook already says before, but the artifact should enforce it.
2. **b05 template.** Drop the “phone number is the whole path” line and the universal claim about people who say they know how Google ordered the results. The verified finding — no website control on the profile — is stronger without them.
3. **Review dates.** Collect them in the capture so the recency note can be said when it favours the prospect, instead of being dropped as `inconclusive`.
4. **Rank visibility.** Scroll the competitor row into view and record its box, so the search result that establishes the rank can be shown, not only labelled on the comparison card.
5. **Cropped screenshot evidence.** Add a crop record so the advisory becomes a real check rather than a known gap.

## Provenance

- Attempt ledger: two of the day's twelve-capture budget spent; the first take exited 0 and failed verification at 1.77 frames of sync drift, so it was discarded.
- Timebase: `luma_flash_v1`, offset recorded in `timebase.json`.
- Cut list: no cuts. The recording has no audio track, so audio dead-air detection does not apply.
- Voice: Fish Audio, one full-context request, `approx: false`.
- Independent review: a hygiene-checked bundle of manifest, narration, evidence register, QA report and key frames. Never the recording, lead data or credentials.

## Watch it

[The 104-second demo](https://curtisboadum.github.io/auditreel-v5/) · [Download the MP4](https://github.com/curtisboadum/auditreel-v5/releases/tag/demo-v5) · [Demo notes](demo.md) · [Runbook](runbook.md)
