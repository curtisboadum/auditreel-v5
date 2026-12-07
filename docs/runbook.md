# AuditReel V5 runbook

Produce or review a fail-closed 95–110 second local-business audit reel from fresh signed-out Google Search and Maps evidence. Use this when making, rebuilding, repairing or reviewing an AuditReel video, capturing evidence for one, writing a run brief, or judging whether a reel is safe to send.

## Outcome

One reel, backed by evidence captured in a single signed-out US session, that stops at
`AWAITING_HUMAN_APPROVAL`. **Never send anything from this workflow.** Passing every
automated gate is not permission to send; only a person who has watched it with sound
gives that.

This runbook is the path that produced the 2026-08-02 V5 pilot, including the things
that went wrong. Follow it in order.

## Before anything

```bash
uv run pytest -q && (cd renderer && node --test "test/*.test.ts")
```

Stop if anything is red. A pipeline change and a capture failure look identical from the
far end, and you do not want to be diagnosing both at once.

## 1. Write the brief

Copy `config/brief.template.json` to `out/<run>/brief.json` and fill it. The template's
`_`-prefixed keys explain each field; read them, they encode decisions.

The brief is the **only** place per-prospect facts live. If you find yourself editing a
script to change a business name, stop — that is how the second run ends up narrating one
business over another's footage.

`auditreel.capture.brief.load()` refuses a brief that cannot produce a defensible reel:
missing fields, a competitor with no website, a competitor that is the prospect. It runs
before any request, so everything it catches is free.

## 2. Verify the competitor, before filming

The competitor must be settled **before** a take, not discovered during one. All five
comparability tests, plus two HTTP 200s at least 60s apart with three healthy control
sites. Write the result to `out/<run>/competitor.json`.

A competitor that fails comparability halfway through a capture wastes the capture, and
captures are capped at twelve a day.

## 3. Confirm egress

```bash
bin/auditreel-v5 --run-dir out/<run> preflight
```

Must print US. Ranking, ordering and absence claims are only defensible from a signed-out
session on verified US egress — a ranking captured from Bogota is not what an Orlando
customer sees, and no wording in the manifest makes it so.

The egress record carries a `verified_at`. It is an observation, not a property: a US
exit recorded this morning is a different exit this afternoon.

## 4. Get one verified take

```bash
uv run python scripts/capture_until_clean.py --run-dir out/<run>
```

A bounded loop, not a free retry. Attempt ceiling, no-progress detector, per-day cap on
disk. **The capture never grades itself** — `auditreel.capture.take.verify` decides by
decoding the recording and resolving the timebase from two luma flashes. Four takes have
exited 0 and been unusable; that is the whole reason the split exists.

**A CAPTCHA is a hard stop, not a retry trigger.** Do not switch exits for a fresh IP, do
not open a second tab. Tell the operator and give it hours.

What the capture records that you must not re-derive by hand:

- **event marks** — wall-clock stamps for typing, first results, pagination end, each
  profile. Beat sources come from these. The Example run read them off a contact sheet
  frame by frame, which worked once and does not scale.
- **`add_website_box`** — Google's own "Add website" row on the prospect's profile. The
  missing website control has no DOM box because it is not there; this row is, in the
  same panel, and it is the strongest single frame the reel has.

## 5. Scaffold `capture.json`

```bash
uv run python scripts/scaffold_capture.py --run-dir out/<run>
```

Before this step, write `out/<run>/hygiene.json` with the session's recorded
ephemeral-profile, focus, autofill, chrome-mask, TCC-preflight and leak-scan results. The
scaffolder copies them and refuses to invent a pass; a missing or false flag stops the
scaffold. The session class and egress come from `preflight.json`, not from a default.

`src/auditreel/capture/scaffold.py` reads the brief, the checkpoint, the preflight and the
resolved timebase and emits everything mechanical: screenshot records with real capture
times, beat sources in raw recording seconds, cues with the boxes the capture measured,
caption positions flipped out of the third their own evidence occupies.

**It never invents.** Where the capture came up short it names the field and stops.
That is correct — a scaffolder that guesses produces output that looks authored.

Then review it by hand. `docs/capture-format.md` is the contract. Two things are yours,
not the scaffolder's:

- **Evidence summaries.** Say what was actually observed, in full. The independent
  reviewer will read these and judge every sentence against them, and it is right to:
  a claim the register under-states reads as an overreach. Example's first pass had
  "a way to ask for a price" flagged as unsupported when the competitor's site plainly
  carried a *Request an estimate* button — the record just had not said so.
- **`session_class` per evidence record.** `signed_out_us` is the only value that
  permits a ranking, ordering or absence claim. `signed_in_fallback` is narrow but not
  useless: review counts, ratings and website state are not order-sensitive. The manifest
  invariants refuse to bind an order-sensitive sentence to a fallback record, so getting
  this wrong fails the build rather than shipping quietly.

## 6. Voice

```bash
uv run python scripts/synthesize_voice.py --run-dir out/<run>
```

One full-context Fish request, never one per beat: section joins are audible, and worse,
they make the word timeline a concatenation of independently-clocked takes, which is
exactly what the cue binder assumes it does not have.

Narration is **not written here**. It is rendered from the locked templates in
`src/auditreel/narration/templates/v5.yaml` against the slots, so the audio and the manifest
read from the same source. The script refuses to spend twice — re-synthesising by accident
costs money and invalidates every cue timing already bound to the previous take.

Requires `approx: false`. Estimated timings cannot meet the ±250ms sync gate.

## 7. Build, render, gate

```bash
bin/auditreel-v5 --run-dir out/<run> build     # capture.json -> manifest
bin/auditreel-v5 --run-dir out/<run> render    # lint + Remotion + master
bin/auditreel-v5 --run-dir out/<run> finish    # probe + every gate
```

`render` masters into `final.mp4` and keeps the unmastered Remotion output at
`final.raw.mp4`, so `finish` measures a delivery it did not produce. A gate that fixes
what it measures is not a gate.

If `finish` reports blocking failures, repair the capture or the manifest and re-render.
Two passes maximum; an identical re-render hash is a stop signal. Stop there and tell the
operator rather than trying a third time.

**A gate that cannot run counts as FAIL, never as a skip.**

## 8. Watch it yourself

Not optional, and not the same as reading the QA report. Pull the contact sheet and the
frames at each cue:

```bash
ffmpeg -ss <cue_start> -i out/<run>/final.mp4 -frames:v 1 frame.png
```

Check the highlight is around the thing the sentence is about, and that captions are
legible over whatever the page happens to show.

## 9. Independent QA

```bash
uv run python scripts/qa_independent_v5.py --run-dir out/<run>
```

gpt-5.6-sol over a bundle allowlisted by `hygiene.assert_qa_bundle_safe` — manifest,
narration, evidence register, QA report, key frames. Never the recording, `leads.db` or
`.env`.

**The narration and register are inlined into the prompt, not merely left on disk.** A
reviewer handed images inline and files on a path answers from the images and reports
"could not verify" for everything else, while still returning a confident verdict. The
Example run learned this the expensive way (ERR-151).

Treat its findings as claims to check, not verdicts to obey. Its first pass produced two
MAJORs that dissolved on reading, and one — caption contrast — that was real and had
passed every automated gate and two human viewings.

## 10. Deliver

`final.mp4`, `poster.jpg`, `contact-sheet.jpg`, `qa-report.json`, `model-qa.json`, and a
`DELIVERY.md` that states plainly:

- what the reel claims and which evidence record backs each sentence
- what you fixed in response to review, and **what you did not fix and why**
- anything the reel asserts but does not show on screen

`final.mp4` is a CRF-18 master, not a send-ready file.

## Rules that do not bend

- A sentence with no evidence id does not get rendered. Never route around a gate.
- No causation, no invented financial loss, no guarantees, no unverified social claims.
  If you are arguing with the narration linter, the sentence is wrong.
- Never delete a recording that has not been superseded by a verified one.
- Passing every automated gate yields `AWAITING_HUMAN_APPROVAL`, never `CAMPAIGN_READY`.
- `leads.db` is a lead list, never evidence (ERR-141).

## Traps this pipeline has actually fallen into

Each of these shipped green tests and still broke a real run (ERR-150).

| Trap | What it looks like |
|---|---|
| A recording with no audio track | `cutlist` used to crash; the Playwright lane records video only |
| Contractions in narration | Word counting must split on whitespace, not on punctuation, or the take "runs out" |
| A focus box near the frame edge | The camera clamps its pan; without that it panned off its own footage into background |
| Loudness | Nothing masters the mix unless `render` does; ask loudnorm for headroom below the ceiling, not the ceiling |
| Proper nouns in the ASR gate | Only names the script actually speaks can be listened for |
| Fixtures | Derive at least one from a real artifact. A fixture written beside the code inherits the code's assumptions |
