# capture.json — the seam between the browser and the pipeline

The browser work cannot be a subprocess: a person (or Claude in Chrome) drives it and
judges what they see. So the session writes **one file**, `out/<run>/capture.json`, and
everything after that is code.

`bin/auditreel-v5 --run-dir out/<run> build` turns it into a validated manifest, or
refuses. It never guesses a missing value.

## Rules the format enforces

- **Narration is not written here.** You supply typed *slots*; the locked templates in
  `src/auditreel/narration/templates/v5.yaml` supply the words. A slot you cannot fill drops
  its whole sentence rather than softening it.
- **`website_state_enum` and `recency_verdict` are enums, not prose.** They map to fixed,
  SOP-approved phrasings. This is what stops "there's no website linked on your profile"
  drifting into "you don't have a website".
- **Every slot names the evidence that justifies it** via `evidence_for_slot`. A slot with
  no evidence id fails the build.
- **Cues are declared against beat names**, not sentence ids, because a dropped beat
  renumbers everything. A cue whose beat was dropped is dropped with it.

## Shape

```jsonc
{
  "run": "example-v5-20260802",
  "entity_id": "example-entity",

  "business": {
    "name": "Example & Sons Roofing Company",
    "trade": "roofing contractors", "city": "Orlando", "state": "Florida",
    "query": "roofing contractors Orlando Florida",   // SOP Step 2: trade+city+state, never the company name
    "phone": "+1 239-555-0100",
    "profile_url": "https://maps.google.com/?cid=..."
  },

  "capture": {
    "session_class": "signed_out_us",       // or signed_in_fallback — see below
    "egress": { "ip_country": "US", "region": "Florida", "org": "...", "verified_at": "<iso>" },
    "viewport": { "width": 1512, "height": 858 },
    "device_scale_factor": 2,
    "masked_chrome_css_px": 55,             // hygiene.masked_chrome_css_px(window, viewport, dpr)
    "geo_pin": { "lat": 28.5383, "lng": -81.3792, "label": "Orlando, FL" },
    "captured_at": "<iso>",
    "hygiene": {
      "ephemeral_profile": true, "focus_enabled": true, "autofill_disabled": true,
      "chrome_masked": true, "tcc_preflight_passed": true,
      "leak_scan_passed": true, "leak_scan_findings": []
    }
  },

  "recording": {
    "path": "recordings/session.mov",
    "head_flash_event_ms": 1738450000123,   // what the page returned from timebase.flash_script()
    "tail_flash_event_ms": 1738450240456
  },

  "protected_ranges": [                     // raw-timeline spans no cut may touch
    { "raw_start": 0.0, "raw_end": 96.0, "label": "search_to_absence" }
  ],

  "screenshots": [
    { "id": "shot-pack", "path": "screenshots/02-first-results.png",
      "kind": "full_page",                  // full_page | cropped | viewport
      "source_url": "https://www.google.com/search?q=...",
      "captured_at": "<iso>", "scroll_offset_css_px": 0 }
  ],

  "evidence": [                             // the register every claim points into
    { "id": "ev-target-absent", "kind": "target_absence",
      "source_url": "...", "captured_at": "<iso>",
      "session_class": "signed_out_us",
      "summary": "Target absent from 60 captured organic results.",
      "screenshot_ids": ["shot-pack"], "sha256": null }
  ],

  "slots": {
    "query": "roofing contractors Orlando Florida",
    "business_name": "Example and Sons Roofing Company",   // spelled for the voice, not the sign
    "results_examined": 60,
    "rank_or_absence": "You're not on it.",
    "competitor_name": "Sample Key Roofing",
    "competitor_reviews": 554,
    "prospect_reviews": 32,
    "website_state_enum": "NO_WEBSITE_LINKED",
    "recency_verdict": "prospect_newer"      // prospect_newer | competitor_newer | inconclusive
  },

  "evidence_for_slot": {
    "query": ["ev-order"], "results_examined": ["ev-target-absent"],
    "rank_or_absence": ["ev-target-absent"],
    "competitor_name": ["ev-competitor"], "competitor_reviews": ["ev-competitor"],
    "prospect_reviews": ["ev-reviews"], "website_state": ["ev-no-website"],
    "recency_note": ["ev-reviews"], "business_name": ["ev-identity"]
  },

  "beat_sources": {                          // one entry per surviving beat
    "cold_open":         { "visual": "query typed", "source": { "kind": "recording", "ref": "recordings/session.mov", "raw_start": 0.0, "raw_end": 8.0 } },
    "review_compare":    { "visual": "side by side", "source": { "kind": "composed", "ref": "split_compare", "raw_start": null, "raw_end": null } },
    "cta":               { "visual": "CTA card",     "source": { "kind": "composed", "ref": "cta", "raw_start": null, "raw_end": null } }
  },

  "beat_cameras": {
    "prospect_friction": { "from_scale": 1.0, "to_scale": 1.15, "target_box_id": "ev-no-website", "ease": "spring" }
  },

  "cues": [
    { "beat": "prospect_friction",
      "phrase": "that button is not there",  // must be spoken verbatim, or the build stops
      "attention_device": "marker_circle",   // spotlight | marker_circle | underline | rank_label | callout | split_compare | count_up
      "evidence_id": "ev-no-website",
      "display_label": "No website row",     // never echo an evidence id
      "focus_box": { "x": 380, "y": 420, "width": 300, "height": 64,
                     "scroll_offset_css_px": 0,
                     "capture_viewport": { "width": 1512, "height": 858 },
                     "device_scale_factor": 2 } }
  ],

  "caption_positions": { "b05": "upper_third" },   // flip where evidence sits low

  "issues": [ { "type": "search_visibility", "severity": "high",
                "customer_impact": "...", "evidence_ids": ["ev-target-absent"] } ],

  "competitor": {
    "name": "Sample Key Roofing", "organic_position": 3,
    "profile_url": "...", "website_url": "...", "rating": 4.8, "review_count": 554,
    "selection_reason": "Same trade and city, ranked above the target, working site.",
    "comparability": {                        // all five must be true or the build fails
      "ranked_above_target": true, "same_trade_category": true,
      "service_area_overlaps": true, "not_directory_or_marketplace": true,
      "website_http_200_twice": true,
      "probe_log": ["200 @ 22:00:00Z", "200 @ 22:01:30Z"]
    },
    "evidence_ids": ["ev-competitor"]
  },

  "comparison": { "rows": [
    { "field": "review_count", "label": "Reviews", "left": 554, "right": 32,
      "right_is_weaker": true, "count_up": true, "evidence_ids": ["ev-reviews"] }
  ] },

  "voice": { "provider": "fish_audio", "voice_id": "11111111111111111111111111111111",
             "model": "s2.1-pro-free", "speed": 0.83, "approx_timestamps": false,
             "wpm": 158.0, "lufs": -16.1, "true_peak_db": -1.5, "sections": 1 },

  "sfx": [ { "at": 6.4, "kind": "click", "path": "audio/click.wav", "gain_db": -18.0 } ]
}
```

## session_class

`signed_out_us` is the only value that permits a ranking, ordering,
absence-from-results, or "what a customer sees" claim, and it requires US egress.

`signed_in_fallback` is narrow, not useless: profile fields, review counts, ratings,
review recency, owner responses and website state are not order-sensitive and remain
usable. The manifest invariants refuse to bind an order-sensitive sentence to a
fallback record, so getting this wrong fails the build rather than shipping quietly.

## Where the recording comes from

`bin/auditreel-v5 record` films a Chrome window with `screencapture`. That path needs a
signed-out Chrome the operator can drive, and on the current machine there isn't one:
Claude in Chrome and the desktop app's browser are both signed in, and the OS recorder
cannot tell the operator's own Chrome from the capture one.

`scripts/capture_reel.py` is the working lane, driven by `out/<run>/brief.json` (copy
`config/brief.template.json`). It drives a Patchright Chrome on a fresh profile and takes
the recording from Playwright's video at 1920x1080. Two consequences for this file:

- `masked_chrome_css_px` is **0** — there is no browser chrome in the frame to crop.
- `recording.path` is the transcoded `recordings/session.mov`, produced by
  `auditreel.capture.take.prepare`, which also resolves the timebase and refuses the
  take if it cannot.

The timebase is indifferent to which produced it: it is derived from two luma flashes
found in the recording, never from a recorder start timestamp.

## You do not write this file by hand

`scripts/scaffold_capture.py` assembles it from the brief, the checkpoint and the resolved
timebase: screenshot records with real capture times, beat sources in raw recording
seconds taken from the marks the capture stamped as it went, cues carrying the boxes the
capture measured, and captions flipped out of the third their own evidence occupies.

It never invents. Where the capture came up short it names the field and stops, which is
the only safe behaviour for a file whose output looks authored.

Two things remain yours after scaffolding, and the scaffolder marks the first `REVIEW ME`:

- **Evidence summaries.** Say what was actually observed, in full. The independent
  reviewer judges every sentence against these, and a record that under-states what was
  captured makes a sound claim read as an overreach.
- **`session_class` per record.** See below.

## Also required in the run directory

| File | From |
|---|---|
| `word-timestamps.json` | Fish, with `approx: false`. Estimated timings are refused. |
| `voice-master.wav` | the synthesised narration |
| `narration-stem.wav` | pre-music copy; the ASR gate measures this, not the final mix |
| `recordings/session.mov` | `bin/auditreel-v5 record` |
| `screenshots/*.png` | the capture session |

`audio/bed.wav` and the SFX are generated by the build.
