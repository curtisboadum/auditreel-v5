# AuditReel V5

[![CI](https://github.com/curtisboadum/auditreel-v5/actions/workflows/ci.yml/badge.svg)](https://github.com/curtisboadum/auditreel-v5/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)
![Node 24+](https://img.shields.io/badge/node-24%2B-339933)
![Remotion 4](https://img.shields.io/badge/remotion-4.0-0B84F3)
![Status: V5 pilot](https://img.shields.io/badge/status-V5%20pilot-E7B75F)

**Evidence-led video audits for local businesses.** AuditReel captures a fresh, signed-out Google Search and Maps session, binds every spoken claim to an artifact from that session, renders a 95–110 second audit with Remotion, and stops for human approval instead of treating a green test suite as permission to send.

[Watch the 104-second demo](https://curtisboadum.github.io/auditreel-v5/) · [Download the MP4](https://github.com/curtisboadum/auditreel-v5/releases/tag/demo-v5) · [Case study](docs/case-study.md) · [Architecture](docs/architecture.md) · [Runbook](docs/runbook.md)

![AuditReel demo](docs/assets/demo.gif)

## What it does

- **Capture one real session.** A per-run brief fixes the prospect, trade, city and comparison business before a browser opens. The capture records a signed-out Google Search and Maps session on verified US egress, then writes one `capture.json` that describes what actually appeared.
- **Bind every sentence.** Narration is rendered from locked templates against typed slots. Every sentence cites evidence ids; a sentence with no evidence does not reach the manifest.
- **Render from the manifest.** Remotion receives the recording, screenshots, evidence boxes, captions and comparison rows. Components contain no business name, number or claim.
- **Fail closed.** Deterministic checks cover provenance, capture hygiene, timebase, captions, attention overlap, loudness, codecs, duration and the CTA. Missing evidence or a failed gate stops the run at `BLOCKED`, not “best effort”.
- **Stop for a person.** A clean automated result is `AWAITING_HUMAN_APPROVAL`. Only a person who has watched it with sound can call it releasable.

## Why this is harder than it looks

**The claim has to exist before the sentence.** The evidence register is not a fact-check applied afterwards. `manifest_schema.py` refuses unknown evidence ids, and refuses order-sensitive claims bound to anything except a signed-out US capture. A missing Website control is a statement about a Google profile, not a statement that the business has no website; the manifest invariants are written to keep those apart.

**The recording has to agree with the narration.** The browser is driven interactively, so the recording has a wall-clock timeline and the narration has word timestamps. Two luma flashes and a timebase resolver reconcile them; the pilot resolved at **0.85 frames of drift** with confidence 1.00. A take that fails verification is discarded, not narrated over.

**Attention is a runtime constraint, not a style note.** `AttentionGuard` throws when two attention devices overlap in time. `assertBoxOnScreen()` throws when a camera move pushes a highlight off its own evidence. The rules are tests, not comments.

**The renderer is a pure function.** `renderer/scripts/render.ts` validates the schema, runs the renderer lint, bundles, then encodes. The evidence and session invariants run in Python when the manifest is built and gated. No component decides a claim. A re-render cannot quietly change what the video says.

**Two languages, one contract.** `schema/video-manifest.v5.json` is the single source of truth. Python validates it with `jsonschema`; TypeScript validates the same file with Ajv. `tests/test_schema_contract.py` asserts both agree on every fixture, including the invalid ones.

## How it works

```mermaid
flowchart LR
  A[brief.json] --> B[preflight<br/>egress + screen recording]
  B --> C[signed-out capture]
  C --> D[capture.json]
  D --> E[scaffold + evidence register]
  E --> F[locked narration templates]
  F --> G[Fish Audio + word timestamps]
  G --> H[video-manifest.v5.json]
  H --> I[schema + invariant lint]
  I --> J[Remotion render]
  J --> K[FFmpeg master]
  K --> L[QA gates + independent review]
  L -->|pass| M[AWAITING_HUMAN_APPROVAL]
  L -->|fail| N[BLOCKED]
```

The seam is deliberate. The browser half needs judgement and a person. Everything after `capture.json` is deterministic code. That boundary is what makes the output reviewable.

## Quickstart

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 24+, npm, FFmpeg and ffprobe.

```bash
uv sync --locked
npm --prefix renderer ci --ignore-scripts

uv run --locked pytest -q
(cd renderer && node --test 'test/*.test.ts')
./bin/auditreel-v5 --help
```

Generate and validate the offline renderer fixture without touching Google or Fish Audio:

```bash
uv run --locked python tests/fixtures/build_render_fixture.py
node renderer/scripts/validate-cli.ts tests/fixtures/render-fixture/video-manifest.json
```

The fixture proves the renderer's input contract. It is not a prospect audit and does not meet the production duration requirement.

The live browser smoke tests are opt-in because they need a real Chrome install and screen-recording permission:

```bash
AUDITREEL_SMOKE=1 uv run --locked pytest -q -m smoke
```

## Produce a V5 audit

Follow the [runbook](docs/runbook.md) in order. The short version:

```bash
# 1. Write out/<run>/brief.json from config/brief.template.json.
# 2. Verify the competitor, then confirm egress.
./bin/auditreel-v5 --run-dir out/<run> preflight

# 3. Capture one verified take, scaffold capture.json, synthesise one voice take.
uv run python scripts/capture_until_clean.py --run-dir out/<run>
uv run python scripts/scaffold_capture.py --run-dir out/<run>
uv run python scripts/synthesize_voice.py --run-dir out/<run>

# 4. Build the manifest, render, master and gate.
./bin/auditreel-v5 --run-dir out/<run> build
./bin/auditreel-v5 --run-dir out/<run> render
./bin/auditreel-v5 --run-dir out/<run> finish

# 5. Independent review, then watch it yourself.
uv run python scripts/qa_independent_v5.py --run-dir out/<run>
```

A CAPTCHA is a hard stop. Live capture, voice synthesis and independent review are operator-run, may need configured access, and can incur usage costs.

## The demo run

The [104-second demo](https://curtisboadum.github.io/auditreel-v5/) is a real V5 pilot against public Google listings; the [demo release](https://github.com/curtisboadum/auditreel-v5/releases/tag/demo-v5) has the downloadable MP4s.

| | |
|---|---|
| Output | 103.6 s, 1920×1080, 30 fps, H.264/AAC |
| QA | 27/28 checks passed, one non-blocking advisory |
| Claim provenance | 100% of 7 sentences |
| Timebase | 0.85 frames drift, confidence 1.00 |
| Capture | signed-out US session, Florida egress, 58 organic results, target absent |
| Voice | Fish Audio, real word timestamps, WER 1.8% |
| Mastering | −15.90 LUFS integrated, −1.42 dBTP peak |

This is a pilot, not a client deliverable. It was not sent to the business. The names are shown because the audit is only credible if you can see the session it came from; the claims are scoped to what that session recorded. Phone numbers and street addresses are redacted in the public media; the website link and the “Add website” row stay visible because they are the evidence. See the [case study](docs/case-study.md) for what the gates caught and what the demo does not prove.

## Repository map

```text
src/auditreel/      Python pipeline: capture, finish, narration, manifest, QA
renderer/           Remotion composition, camera/attention guards, 52 tests
schema/             Canonical video-manifest.v5.json, shared by Python and TS
tests/              Python unit/contract tests and synthetic fixtures
docs/               Architecture, case study, engineering notes, runbook, demo
scripts/            Operator scripts: capture, scaffold, voice, independent QA
bin/auditreel-v5    CLI wrapper for preflight / record / build / render / finish
config/             Run-brief template and independent-review schema
```

The earlier V1–V4 campaign runner and the HyperFrames prototype are preserved on the [`archive/v1-v4`](https://github.com/curtisboadum/auditreel-v5/tree/archive/v1-v4) branch. This branch is the V5 path.

## Status and limits

- This is a local operator CLI, not a public service or a production deployment. Run it from a checkout: the canonical schema, run config and Remotion app live beside the package.
- The reusable capture path accepts a per-run brief. Its components have tests; an end-to-end live run of that newer path is not established.
- Passing every automated gate yields `AWAITING_HUMAN_APPROVAL`, never `CAMPAIGN_READY`.
- Live work needs your own approved Fish Audio voice and Google access. Never commit provider credentials, browser profiles, recordings or lead data.
- Review dependency advisories before deploying. The renderer is pinned; `npm audit` is deliberately not a CI gate yet.

## Related

- [auditreel-demo](https://github.com/curtisboadum/auditreel-demo) — offline evidence-to-storyboard demo with synthetic observations. It does not capture evidence or render video.

## License

Copyright © 2026 Curtis Boadum. All rights reserved. Published for review and evaluation only; no reuse is granted. See [LICENSE](LICENSE). The demo video, screenshots and FlowAudit/AuditReel marks are not licensed for reuse.
