# Operator scripts

These run against a local `out/<run>/` directory. They are not a public API.

| Script | Purpose |
|---|---|
| `capture_reel.py` | Drive one signed-out capture: search, absence, competitor profile, prospect profile. |
| `capture_until_clean.py` | Bounded retry loop around the capture; a take must pass timebase verification. |
| `scaffold_capture.py` | Turn the brief, checkpoint, preflight, timebase and `hygiene.json` into `capture.json`. It reads, never invents. |
| `synthesize_voice.py` | One full-context Fish Audio request; refuses to overwrite an existing take unless `--force`. |
| `qa_independent_v5.py` | Send a hygiene-checked bundle to an independent reviewer and record the verdict. |
| `build_demo_assets.py` | Regenerate the README GIF, poster, social preview and release encodes from a local master. |

Run them with `uv run`, from the repository root:

```bash
uv run python scripts/scaffold_capture.py --run-dir out/<run>
```

The live capture and voice scripts may require Chrome, screen-recording permission, a
Fish Audio key and a voice you are authorised to use. None of that is included here.
