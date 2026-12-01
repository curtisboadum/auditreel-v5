# AuditReel chain contracts (v3/v4)

The Python definitions in `auditreel/contracts.py`, `auditreel/evidence.py`, `auditreel/manifest.py`, `auditreel/performance_trace.py`, `auditreel/stage_chain.py`, and `auditreel/qa.py` are authoritative.

| Artifact | Schema | Required release property |
|---|---|---|
| Candidate | `auditreel.audit-candidate/v3` | One entity, explicit contract/authority, full locations, Place ID, phone, and hard position/review/site gates |
| Evidence | `auditreel.evidence/v3` | Fresh authority-specific Google evidence, exact facts, screenshots, attribution, expiry, and bounded runtime-verifiable targets |
| Manifest | `auditreel.video-manifest/v3` | Evidence-linked sentences, native timestamps, fixed captions, semantic actions |
| Trace | `auditreel.performance-trace/v2` | Actual action time, live DOM geometry, and explicit missing-control evidence for the recorded performance |
| QA | `auditreel.qa-report/v4` | Sticky findings, repair history, hashes, human approval, final verdict |
| Chain | `auditreel.stage-chain/v1` | Ordered stage status and preceding/output SHA-256 hashes |

All stages return `passed`, `blocked`, or `human_review_required`. A downstream stage may run only after the previous stage passed and the input file hash equals that previous stage's output hash.

`no-site-low-rank-v1` uses only fresh signed-out `google.com/search`,
`google.com/maps`, and the verified prospect website. Its authority is
`consumer_maps_rank`.

`no-site-low-rank-maps-first-v1` uses the same `consumer_maps_rank` authority,
but its `capture_entrypoint` is permanently `google_maps_direct`. Qualification
and the narration-timed performance must open `google.com/maps`, type into the
Maps search box, and remain on Maps; they must never visit `google.com/search`
or contain a Search-to-Maps transition. Its health report, circuit, attempt
ledger, and lock are separate from the legacy Search-first lane. A challenge on
the direct Maps surface blocks this contract without clearing or weakening the
legacy circuit.

`google-places-relevance-v1` is a separate contract. Its authority is
`places_ui_relevance`, and its position means only the ordered result position in
the exact standardized Places UI Kit text search. It uses a short-lived loopback
origin containing Google's official Place Search and Place Details components;
it must never request consumer Search, Maps, or `/sorry/`. It additionally
requires visible attribution, exact Place IDs, a 24-hour expiry, dual missing-
Website proof (`websiteUri` absent and Website control absent), and written Google
Maps Platform approval covering video creation, narration/TTS, transient
retention, and cold outreach before scripting or voice generation.

External delivery is out of scope and must remain disabled for every contract.
