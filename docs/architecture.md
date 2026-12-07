# Architecture

AuditReel runs at two speeds. The browser half is interactive and needs a person (or an agent) to judge what is on screen. The half after `capture.json` is deterministic code. The boundary is the whole design.

```mermaid
flowchart TD
  brief[brief.json] --> preflight[preflight<br/>egress, screen recording, disk]
  preflight --> capture[signed-out capture]
  capture --> take{take.verify<br/>decode + timebase}
  take -->|fail| capture
  take -->|pass| capturejson[capture.json]
  capturejson --> scaffold[scaffold + evidence register]
  scaffold --> templates[locked narration templates]
  templates --> voice[Fish Audio<br/>real word timestamps]
  voice --> manifest[video-manifest.v5.json]
  manifest --> schema[schema + invariant lint]
  schema --> render[Remotion render]
  render --> master[FFmpeg master]
  master --> qa[deterministic QA]
  qa --> review[independent review]
  review --> approval[AWAITING_HUMAN_APPROVAL]
  qa -->|blocking failure| blocked[BLOCKED]
```

## Modules

| Path | Responsibility |
|---|---|
| `src/auditreel/cli_v5.py` | `preflight`, `record`, `build`, `render`, `finish` subcommands. Safe to re-run; never deletes a previous artifact. |
| `src/auditreel/capture/` | The capture lane: brief, egress, browser policy, window recorder, session marks, SERP parsing, performance plan, timebase, take verification, hygiene, scaffold. |
| `src/auditreel/build_run.py` | `capture.json` → validated manifest. Fails on a missing value instead of guessing. |
| `src/auditreel/manifest_v5.py` | Beats, cues, captions and narration assembly. |
| `src/auditreel/manifest_schema.py` | JSON Schema validation plus cross-field invariants that the schema cannot express. |
| `src/auditreel/qa_v5.py` | Deterministic release checks and the 28-check report. |
| `src/auditreel/captions.py` | Word timing, caption packing and event alignment. |
| `src/auditreel/finish/` | Dead-air analysis, audio bed, loudness mastering and ASR checking. |
| `src/auditreel/narration/` | Locked templates, language linter, Fish Audio client and word alignment. |
| `renderer/` | Remotion composition, camera projection, attention guard and the manifest linter. |
| `schema/` | `video-manifest.v5.json`, the only schema either language may read. |
| `scripts/` | Operator entry points: capture loop, scaffold, voice, independent QA. |
| `tests/` | Unit and contract tests, plus synthetic fixtures that need no Google or Fish account. |

## Invariants

1. **The browser is not a subprocess.** A person or agent drives the session and writes `capture.json`. The pipeline never pretends it can judge a page.
2. **Every sentence has an evidence id.** `manifest_schema.py` rejects unknown ids, and the build refuses to emit a sentence without one.
3. **Order-sensitive claims need a signed-out US capture.** A ranking, ordering or absence claim bound to `signed_in_fallback` is a build failure, not a warning.
4. **One attention device at a time.** `AttentionGuard` throws at render time when two cues overlap.
5. **A highlight must stay on its evidence.** `assertBoxOnScreen()` throws when a camera move would push the focus box off frame.
6. **The renderer only reads the manifest.** It does not cut, master, decide or re-order. Those live in Python.
7. **A gate that cannot run is a failure.** Skipping a check is not a pass.
8. **Clean automation is not approval.** The final state is `AWAITING_HUMAN_APPROVAL` until a person watches it with sound.

## Failure model

- A CAPTCHA is a hard stop. The capture loop does not switch exits, retry in a second tab or work around the block.
- A take that fails timebase verification is discarded. The loop has an attempt ceiling, a no-progress detector and a daily capture cap.
- A missing field in the brief or `capture.json` stops the build at zero cost; the pipeline never fills in a plausible value.
- A blocking QA failure leaves the artifacts in place and reports `BLOCKED`. The operator repairs the input, not the report.
- The independent review is advisory evidence, not a gate that can be talked into a pass.

## Test strategy

| Layer | What it proves |
|---|---|
| Unit tests | Parsing, timebase, lazy camera bounds, caption packing, loudness, schema invariants, linter language rules. |
| Contract tests | Python and TypeScript accept and reject the same manifest fixtures. |
| Fixture tests | A 15-second synthetic run directory renders through the real Remotion path without Google or Fish. |
| Smoke tests | A real Patchright/Chrome recording produces 1920×1080 video. Opt-in with `AUDITREEL_SMOKE=1`. |

The default `pytest` run is deterministic and offline. The browser and network paths are opt-in because a machine without Chrome or screen-recording permission should not make the suite red.

## Privacy boundary

- The repository contains no credentials, lead data, browser profiles, recordings or run artifacts.
- Live capture uses an isolated, signed-out Chrome profile. The desktop behind the browser is never recorded.
- Independent review receives a hygiene-checked bundle: manifest, narration, evidence register, QA report and scanned key frames. Never the raw recording, `leads.db` or `.env`.
- The public demo uses public Google listings. It is labeled as a pilot and was not sent to the business.

## Where to read next

- [Engineering notes](engineering-notes.md) for the bugs that shaped the guards.
- [Case study](case-study.md) for the pilot run and its limits.
- [Runbook](runbook.md) for the operator sequence.
- [Renderer](renderer.md) for the Remotion contract.
