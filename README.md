# AuditReel V5

AuditReel turns captured search and business-profile evidence into a personalised **95–110 second video audit** for a local-service business. The video shows what a customer saw for a particular Google query, compares the business with a relevant competitor and highlights where the path from search to enquiry could be clearer. It ends with an invitation to book a FlowAudit audit call. It does not send the video or book the call.

This is the public source release of the Python and Remotion V5 workflow. It excludes private operational history, recordings, lead data and credentials. The separate [public demo](https://github.com/curtisboadum/auditreel-demo) takes fictional observations and emits a JSON storyboard; it does not capture evidence or render video.

## How it works

1. Start with a [run brief](config/brief.template.json) that identifies the prospect, trade, location and comparison business. Verify the competitor before recording.
2. Capture a fresh, signed-out Google Search and Maps session. Use what appeared in that session, not Places API result order, to make claims about visibility. A business missing from the results examined is not necessarily absent from Google. A missing Website button also does not prove the business has no website.
3. Review the evidence register and build the script from [typed narration templates](auditreel/narration/templates/v5.yaml). Bind claims to specific evidence. The walkthrough can compare review counts, profile controls and website friction where it has evidence, without claiming why Google ranked a business a certain way or quantifying lost enquiries.
4. Generate timestamped Fish Audio narration and assemble the [V5 manifest](schema/video-manifest.v5.json). Remotion uses the recording, evidence highlights, comparison graphics, captions and CTA to render the video; FFmpeg masters the output.
5. Run deterministic checks and independent review. Missing evidence, unverifiable claims, blocked capture or failed checks stop the workflow. A clean automated result is **awaiting human approval**, not permission to release.

## Run the checks

Use Python 3.11+, `uv`, Node.js 24+ and npm. Install FFmpeg and ffprobe for media-backed checks and rendering.

```bash
uv sync --locked
npm --prefix renderer ci --ignore-scripts
uv run --locked pytest -q
(cd renderer && node --test 'test/*.test.ts')
./bin/auditreel-v5 --help
```

To generate and validate a short, synthetic renderer fixture without a Google search or Fish Audio request:

```bash
uv run --locked python tests/fixtures/build_render_fixture.py
node renderer/scripts/validate-cli.ts tests/fixtures/render-fixture/video-manifest.json
```

The fixture tests the renderer's input contract. It is not a prospect audit and does not meet the production duration requirement.

## Produce a V5 audit

Follow the [V5 runbook](skills/auditreel-video/SKILL.md) for prerequisites, fresh evidence, capture, narration and independent review. The capture path needs a supported, isolated Chrome session; ranking and absence claims require verified signed-out US capture. A CAPTCHA is a hard stop. Live capture, voice synthesis and independent model review are operator-run and may require configured access or incur usage costs.

Once the runbook's capture and voice inputs are ready, the V5 CLI builds, renders and checks the run:

```bash
./bin/auditreel-v5 --run-dir out/example build
./bin/auditreel-v5 --run-dir out/example render
./bin/auditreel-v5 --run-dir out/example finish
```

The working folder holds the evidence and `video-manifest.json`, the `final.mp4` master, poster, contact sheet and QA reports. Credentials, browser profiles, recordings and run artifacts stay local.

## Status and scope

- A V5 pilot rendered at **103.6 seconds** and stopped for human approval. It was not sent.
- The newer reusable capture path accepts a per-run brief. Its components have tests; an end-to-end live run of that newer path is not established.
- The older `auditreel-one` and `auditreel-pilot` commands still exist. They are not the V5 CLI. See the [renderer migration notes](docs/renderer-migration.md) and the [capture schema guide](docs/capture-format.md).

## Configuration and release boundaries

- Start with [configuration and data handling](docs/configuration.md). The offline fixture needs no provider credentials.
- Use your own approved Fish Audio voice and Google access for live work; never commit provider credentials or capture files. The legacy runner may need private inputs that are not distributed here.
- The reusable V5 capture path should be treated as a pilot. This is a local operator CLI, not a public service or production deployment. Review dependency advisories and validate the live setup before relying on it.

The project has no redistribution licence attached to this release. Dependencies retain their own licences.
