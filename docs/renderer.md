# Renderer

The renderer is a Remotion composition driven entirely by `video-manifest.v5.json`. It is a pure function of the manifest and the run directory's assets.

## Input contract

`renderer/scripts/render.ts` takes a manifest and an output path:

```bash
node renderer/scripts/render.ts out/<run>/video-manifest.json out/<run>/final.mp4 --chrome-mask 55
```

The run directory is also the Remotion `publicDir`, so `staticFile('screenshots/x.png')` resolves inside the run being rendered and nowhere else.

## Validation order

Each stage is cheaper than the next, so the failures that are easiest to cause are also caught fastest:

1. **Schema** — `validateManifest.ts` reads `schema/video-manifest.v5.json`.
2. **Invariants** — evidence ids resolve, session classes permit the claims, cues sit inside their beats.
3. **Lint** — attention overlap, beat holes, CTA visibility, caption/evidence collisions and missing assets.
4. **Bundle** — Remotion bundles the composition.
5. **Encode** — H.264/AAC through Remotion's renderer.

Nothing renders from a manifest that has not passed schema and lint.

## Guards

- `renderer/src/lib/attentionGuard.ts` throws when two attention devices overlap in time.
- `renderer/src/lib/camera.ts` projects the capture box through the camera transform; `assertBoxOnScreen()` throws when a highlight would leave the frame.
- `renderer/src/lib/captionFade.ts` keeps the caption plate ahead of the text, so a caption never fades against the page behind it.
- `renderer/src/lib/manifestLint.ts` enforces the timeline, cue containment, CTA duration and asset checks.

The rules are tests, not comments. See `renderer/test/`.

## What Remotion does not do

It does not cut the recording, normalise the audio or decide a claim. Those stay in Python (`src/auditreel/finish/`), so the renderer remains a pure function of the manifest and a re-render cannot quietly change what the video says.

## Running the tests

```bash
cd renderer
node --test 'test/*.test.ts'
```

The suite covers camera projection, attention overlap, caption fade, comparison formatting and manifest lint.

## History

The earlier HyperFrames prototype and the migration write-up are in [the archive](archive/renderer-migration.md). HyperFrames is not part of the V5 path and is preserved on the `archive/v1-v4` branch.
