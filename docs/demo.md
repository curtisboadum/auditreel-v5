# Demo

The 104-second V5 pilot is on the [self-hosted demo page](https://curtisboadum.github.io/auditreel-v5/) and the [demo release](https://github.com/curtisboadum/auditreel-v5/releases/tag/demo-v5) (downloadable MP4s). The GIF on the README is a silent title card plus five source windows from the same master.

![AuditReel demo](assets/demo.gif)

[![AuditReel poster](assets/poster.jpg)](https://curtisboadum.github.io/auditreel-v5/)

## What to look for

| Time | Beat | What it demonstrates |
|---|---|---|
| 0:00 | Cold open | The search is typed in a real signed-out Google session, not reconstructed. |
| 0:08 | Results | The query and the ordered result list are the evidence the narration points at. |
| 0:23 | Absence callout | “Not in 58 results” is a statement about the results examined, not a claim about Google. |
| 0:39 | Competitor profile | The website control is circled where it actually appears in the profile. |
| 0:55 | Prospect profile | Google's own “Add website” row is the evidence for the missing control. |
| 1:15 | Comparison card | Review count, rating and website state, each bound to the capture. |
| 1:26 | CTA | The reel ends with the reproducibility line, not a guarantee. |

The full video has the voiceover. The GIF is silent by design; it is meant to show the visual grammar in a few seconds, not replace the demo.

## Disclaimer

This is a pilot run against public Google listings. It was not sent to the business and is not a client deliverable. The names are shown because the audit is only credible if you can see the session it came from. The claims are scoped to what that session recorded. Phone numbers and street addresses in the profile panels are redacted in the public media; the website link and the “Add website” row stay visible because they are the evidence. See the [case study](case-study.md) for what the gates caught and what the demo does not prove.

## How the assets are made

`scripts/build_demo_assets.py` generates the GIF, poster and social preview from the master, and encodes the release MP4. It uses ffmpeg for the cuts and encodes, and Pillow for the poster composition. The source master is not committed.

The five GIF segments are: search (`0.0–2.2s`), competitor website highlight (`43.8–46.9s`), prospect “Add website” (`56.6–59.5s`), comparison card (`74.9–80.2s`) and CTA (`86.7–89.8s`). If the source changes, adjust the segment list in the script and re-run it.

## Files

- `assets/demo.gif` — README loop, 720 px wide
- `assets/poster.jpg` — 1920×1080 poster
- `assets/social-preview.png` — 1280×640 social card
- The release MP4 is a 1080p delivery encode; the 720p copy is for quick review.
