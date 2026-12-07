# HyperFrames → Remotion

> **Archived.** This note records the migration. HyperFrames is not part of the V5
> public snapshot and the current renderer contract is documented in
> [../renderer.md](../renderer.md). The full pre-cleanup tree is preserved on the
> `archive/v1-v4` branch.

**Status:** Remotion is built and proven; HyperFrames is still installed and callable.
The default does not flip until a reel is accepted (see Rollout).

## Why

SOP Step 49 made HyperFrames the only renderer that could produce a campaign-ready
reel. In practice it was never wired up: `hyperframes/` contains a single `index.html`,
and every reel to date was produced either by a run-local PIL script or not at all. The
rule blocked releases without ever having rendered anything.

The 2026-08-01 Example run made the cost concrete. It cleared 32 of 39 checks with 100%
claim provenance and real word timestamps, and still could not be sent — partly on the
renderer rule, and partly because its motion was Ken Burns over eleven static PNGs.
The evidence was right and the reel did not look like a person made it.

## What changed

| Before | After |
|---|---|
| Prose rule: "only one attention device at a time" | `AttentionGuard` throws at render time |
| Prose rule: "validate each box after camera movement" | `assertBoxOnScreen()` throws on drift |
| Highlights positioned per run | One projection chain in `camera.ts`, unit-tested |
| Manifest checked by reading it | Pre-render lint, milliseconds, before bundling |
| Schema restated per language | One JSON Schema, both languages, contract-tested |
| Motion over stills | Real recording via `<OffthreadVideo>` |

The renderer is driven entirely by `video-manifest.json`. No component contains a
business name, a number, or a claim, which makes "every frame traces to captured
evidence" a structural property rather than a promise.

## Running it

```bash
node renderer/scripts/render.ts out/<run>/video-manifest.json out/<run>/final.mp4 --chrome-mask 55
```

Validation order is deliberate and each stage is cheaper than the next: schema →
invariants → lint → bundle → encode.

## What Remotion does not do

Cut the recording, normalise audio, or decide anything. Those stay in Python
(`auditreel/finish/`), so the renderer remains a pure function of the manifest and a
re-render cannot quietly change a claim.

## Rollout

1. ~~Build alongside HyperFrames~~ — done, `hyperframes@0.7.56` still installed.
2. ~~Schema, contract test, lint, fixture render~~ — done, green.
3. ~~`settings.yaml` duration field~~ — see below.
4. Live capture on verified US egress → render → QA → gpt-5.6-sol.
5. **Human watches it with sound and accepts it.**
6. Only then: rewrite SOP Phase 10 and Step 49, flip the default, retire HyperFrames.

Steps 4-6 are open. The SOP on disk is untouched.

## The duration field

`config/settings.yaml` sets `narration.min_seconds: 50` / `max_seconds: 58`, and
`pipeline.py:362` passes those into `compose.gate_render()` — which gates the duration
of the **final rendered file**, not the length of the speech. The field name has been
describing the wrong thing, and the 50-58 value contradicts SOP Step 29's 95-110s
window. Two handoffs recorded the conflict without resolving it.

Resolution: add `video.min_seconds/max_seconds = 95/110` and point the gate at that.
`narration.*` stays present and marked deprecated rather than being repurposed, because
silently changing what an existing field means is how the confusion started.

## Bugs this migration surfaced

Worth recording, because each one was invisible until something started checking.

- **The black-frame check could never fire.** Limited-range YUV puts black at Y=16, not
  Y=0, so a `mean < 12` threshold sails past a completely black h264 frame. Then the
  corrected threshold flagged the brand's own dark CTA card. A frame is black when it
  is dark **and** contains nothing bright — both, not either.
- **The typing plan swallowed a space.** The pause before the location replaced the
  keystroke instead of preceding it, so the browser would have typed
  `contractorsOrlando`.
- **A false positive from a correct guard.** `AttentionGuard` fired on the first real
  render because `useCurrentFrame()` is Sequence-relative: two cues seconds apart both
  reported "frame 6". Devices now register against absolute frames.
