# Configuration and data handling

## Offline verification

The README's test and fixture commands do not need Google, Fish Audio or a model-review
account. The synthetic render fixture has a 15-second plan to exercise the renderer
without presenting it as live evidence. Use the manifest validator before rendering it.

## Operator-run workflow

1. Install Chrome in an environment where you can use a separate, signed-out profile
   and, if using the macOS window recorder, grant the appropriate screen-recording
   permission. Install FFmpeg and ffprobe; live finishing may also require the ASR
   tools listed in the runbook.
2. Copy the sample brief into an ignored run folder and replace the placeholders
   with details you are authorised to process. Treat all captures as private.
3. Set `FISH_AUDIO_API_KEY` in your environment or a local `.env` file. Export
   `AUDITREEL_FISH_VOICE_ID` with the ID of a voice you are authorised to use
   before running the scaffold and synthesis stages. The synthesis command refuses
   to call the provider without both settings.
4. Record the session hygiene in `out/<run>/hygiene.json` before scaffolding. The
   scaffolder copies the recorded flags and refuses to invent a pass.
5. Review the exact capture evidence and the assembled manifest before generating
   anything shareable. Do not bypass a platform challenge or use replayed evidence for
   live ranking claims. Passing automated checks is not permission to send.

See the [runbook](runbook.md) and [capture schema guide](capture-format.md). Actual run
directories, access keys, test recordings, device profiles and lead stores are not
included.
