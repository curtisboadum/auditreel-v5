# Engineering notes

These are the problems that changed the design. Each one shipped a green test suite and still broke a real run, or was invisible until something started checking.

## The recording and the voice are on different clocks

The browser is driven interactively. The recording has a wall-clock timeline; the narration has word timestamps from Fish Audio. Neither can be trusted to start at zero.

The capture stamps a dark luma flash at the head and tail of the recording. `capture/timebase.py` finds both flashes, measures the offset and reports the drift. The pilot resolved at **0.85 frames of drift, confidence 1.00**. A take whose flashes are too far apart is discarded rather than narrated over.

The important part is that the timebase is resolved **before** the manifest is built. Every beat, cue and highlight is expressed in raw recording seconds, then shifted once. A cut applied afterwards would silently break the relationship between the words and the footage.

Pinned by `tests/test_timebase.py` and `tests/test_take.py`.

## A missing evidence id is a build failure

It is easy to write a convincing sentence and then look for evidence. The pipeline refuses that order.

Every narration sentence carries `evidence_ids`. `manifest_schema.py` checks that each id exists in the register. It also checks the session class: an order-sensitive sentence may only bind to `signed_out_us` evidence. A review count or rating may bind to `signed_in_fallback`; a ranking may not.

The linter is deliberately narrow. If a sentence needs a new claim, it needs a new template slot and a new evidence record. That is slower than editing prose, and it is the point.

Pinned by `tests/test_manifest_invariants.py`, `tests/test_narration_linter.py` and `tests/test_schema_contract.py`.

## The black-frame check that could never fire

The original check treated a frame as black when its mean luma was below 12. Limited-range YUV puts black at Y=16, not Y=0, so a completely black h264 frame sailed past the threshold. The first fix then flagged the brand's own dark CTA card.

The working rule is both conditions: the frame must be dark **and** contain no bright pixels. A dark card with white text is not a black frame. A black rectangle with nothing in it is.

Pinned by `tests/test_mix.py` and the `no_black_frames` check in
`src/auditreel/qa_v5.py`.

## The typing plan that swallowed a space

The search-typing plan replaced the pause before a location with the keystroke instead of placing the pause before it. The browser would have typed the query with a missing space, and the resulting search would not have been the search the narration described.

The fix is small. The test is not: the typing plan is asserted keystroke by keystroke, including the pause positions, because a query that looks right in a screenshot can still be the wrong query.

## One schema, two validators

The manifest is read by Python (build, invariants, QA) and TypeScript (renderer lint, schema validation). Two hand-written schemas would drift.

`schema/video-manifest.v5.json` is the only schema. Python validates it with `jsonschema`; TypeScript validates the same file with Ajv. `tests/test_schema_contract.py` feeds both validators the same fixtures, including the invalid ones, and asserts they agree. If one language starts accepting something the other rejects, the contract test fails before a render can.

## A gate that cannot run is a failure

A QA step that silently skips because a binary is missing is worse than a red check: it looks green. The finishing stage treats an unavailable probe as a failure. The test suite skips environment-dependent tests explicitly (smoke, a missing `auto-editor`, macOS-only paths), never by silently passing.

This is also why the capture loop has an attempt ceiling, a no-progress detector and a daily cap. A retry loop that cannot tell “the page was slow” from “the take is unusable” is not a retry loop; it is a way to burn a day.

## The renderer is a pure function

`renderer/scripts/render.ts` validates, lints, bundles, then encodes. The Remotion components read the manifest and nothing else. No component contains a business name, a review count or a claim. A re-render of the same manifest produces the same film, and a changed claim has to enter through the manifest where the evidence checks can see it.

That is also why the attention guard lives in the renderer. A cue that overlaps another is not a style problem; it is a frame that shows two things at once and asks the viewer to choose. The guard throws rather than rendering it.

## Where the tests live

- `tests/test_timebase.py` — flash detection, offset, drift
- `tests/test_take.py` — take verification and the stop rules
- `tests/test_manifest_invariants.py` — evidence binding, session class, cue containment
- `tests/test_narration_linter.py` — banned language and unsupported claims
- `tests/test_schema_contract.py` — Python/TypeScript agreement
- `tests/test_qa_v5.py` — the 28-check report
- `renderer/test/attentionGuard.test.ts` — overlapping attention devices
- `renderer/test/manifestLint.test.ts` — cue/beat/CTA asset checks
