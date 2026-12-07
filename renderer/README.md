# Renderer

The Remotion composition is driven entirely by `video-manifest.v5.json`. It does not
contain a business name, a number or a claim; those live in the manifest, where the
evidence checks can see them.

```bash
npm ci
node --test 'test/*.test.ts'
node scripts/render.ts ../out/<run>/video-manifest.json ../out/<run>/final.mp4 --chrome-mask 55
```

`scripts/render.ts` validates the schema, runs the invariant lint, bundles and encodes,
in that order. `scripts/validate-cli.ts` exposes the schema verdict as JSON for the
cross-language contract test. See [../docs/renderer.md](../docs/renderer.md) for the
guards and the history.
