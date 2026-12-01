// @status: green — pre-render manifest lint tests
// @issues: none
// @todo: none
//
// The lint runs against the same fixture the Python invariants use, so a rule that
// fires on one side and not the other shows up here rather than in a rendered frame.

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, it} from 'node:test';

import {
	assertManifestClean,
	lintManifest,
	ManifestLintError,
} from '../src/lib/manifestLint.ts';
import {parseManifest} from '../src/lib/validateManifest.ts';
import type {AuditReelVideoManifestV5} from '../src/lib/manifest.types.ts';

const here = dirname(fileURLToPath(import.meta.url));
const FIXTURE = resolve(here, '../../tests/fixtures/manifest-v5-valid.json');

const load = (): AuditReelVideoManifestV5 =>
	parseManifest(JSON.parse(readFileSync(FIXTURE, 'utf8')));

// Assets live in a run directory that does not exist for a fixture, so asset
// existence is exercised separately rather than poisoning every other case.
const opts = {manifestPath: FIXTURE, maskedChromeCssPx: 55, checkAssets: false};

const rules = (m: AuditReelVideoManifestV5) => lintManifest(m, opts).map((f) => f.rule);

describe('manifest lint', () => {
	it('passes the clean fixture', () => {
		const findings = lintManifest(load(), opts);
		assert.deepEqual(findings, [], JSON.stringify(findings, null, 2));
	});

	it('flags two attention devices overlapping in time', () => {
		const m = load();
		m.cues[1].cue_start = 12.0;
		m.cues[1].cue_end = 15.0;
		assert.ok(rules(m).includes('attention/one-device-at-a-time'));
	});

	it('THROWS via assertManifestClean on an attention overlap', () => {
		const m = load();
		m.cues[1].cue_start = 12.0;
		m.cues[1].cue_end = 15.0;
		assert.throws(() => assertManifestClean(m, opts), ManifestLintError);
	});

	it('flags a hole in the beat timeline', () => {
		const m = load();
		m.beats[2].start = 30.0; // leaves 8s of nothing after first_results
		assert.ok(rules(m).includes('timeline/beat-gap'));
	});

	it('flags beats that do not cover the output duration', () => {
		const m = load();
		m.output.duration_s = 130.0;
		assert.ok(rules(m).includes('timeline/coverage'));
	});

	it('flags a cue that starts before its beat', () => {
		const m = load();
		m.cues[2].cue_start = 55.0; // prospect_friction starts at 62
		assert.ok(rules(m).includes('timeline/cue-before-beat'));
	});

	it('flags a cue bound to no beat at all', () => {
		const m = load();
		m.cues[0].sentence_id = 's99';
		assert.ok(rules(m).includes('timeline/cue-orphan'));
	});

	it('flags a focus box that leaves the frame under the beat camera', () => {
		const m = load();
		// A full-width profile row: fine at 1.0, but this beat zooms to 1.15, and the
		// row is then wider than the canvas. Circling it would draw off the edge.
		m.cues[2].focus_box!.x = 40;
		m.cues[2].focus_box!.width = 1420;
		assert.ok(rules(m).includes('geometry/box-off-screen'));
	});

	it('flags a caption sitting on top of the evidence it describes', () => {
		const m = load();
		// Move the circled row into the lower third, and put the caption there too.
		m.cues[2].focus_box!.y = 780;
		m.captions[2].position = 'lower_third';
		assert.ok(rules(m).includes('captions/covers-evidence'));
	});

	it('flags a CTA that is not on screen long enough to read and type', () => {
		const m = load();
		m.cta.visible_to = m.cta.visible_from + 3.0;
		assert.ok(rules(m).includes('cta/legibility'));
	});

	it('flags missing assets when asset checking is enabled', () => {
		const findings = lintManifest(load(), {...opts, checkAssets: true});
		assert.ok(findings.some((f) => f.rule === 'assets/missing'));
	});

	it('flags a beat pointing at a screenshot that is not in the register', () => {
		const m = load();
		m.beats[3].source.ref = 'shot-does-not-exist';
		const findings = lintManifest(m, {...opts, checkAssets: true});
		assert.ok(findings.some((f) => f.rule === 'assets/unknown-plate'));
	});
});
