// @status: green — pre-render manifest lint
// @issues: none
// @todo: none
//
// The cheapest of the three enforcement layers. Catches in milliseconds what
// AttentionGuard would otherwise catch a few thousand rendered frames later.
//
//   1. this lint            - pre-render, whole timeline visible at once
//   2. AttentionGuard       - runtime, per frame, catches anything dynamic
//   3. assertBoxOnScreen    - runtime, per box, catches camera drift
//
// The attention-overlap rule is deliberately duplicated from the Python invariants.
// This is a gate boundary: a manifest can reach the renderer from a hand edit or an
// older pipeline, and "the other side already checked" is how bad frames ship.

import {existsSync} from 'node:fs';
import {dirname, isAbsolute, resolve} from 'node:path';

import {
	assertBoxOnScreen,
	focusOn,
	projectRect,
	rectToCanvas,
	type CaptureSpace,
} from './camera.ts';
import type {AuditReelVideoManifestV5} from './manifest.types.ts';

export type LintFinding = {
	rule: string;
	severity: 'error' | 'warning';
	message: string;
};

const captureSpaceOf = (m: AuditReelVideoManifestV5, maskedChromeCssPx: number): CaptureSpace => ({
	viewport: m.capture.viewport,
	deviceScaleFactor: m.capture.device_scale_factor,
	maskedChromeCssPx,
});

/** SOP Step 32. Two attention devices may never be live in the same instant. */
const lintAttentionOverlap = (m: AuditReelVideoManifestV5): LintFinding[] => {
	const cues = [...m.cues].sort((a, b) => a.cue_start - b.cue_start);
	const findings: LintFinding[] = [];
	for (let i = 1; i < cues.length; i++) {
		const prev = cues[i - 1];
		const cur = cues[i];
		if (cur.cue_start < prev.cue_end) {
			findings.push({
				rule: 'attention/one-device-at-a-time',
				severity: 'error',
				message:
					`${prev.attention_device} (${prev.cue_start.toFixed(2)}-${prev.cue_end.toFixed(2)}s) ` +
					`overlaps ${cur.attention_device} (${cur.cue_start.toFixed(2)}-${cur.cue_end.toFixed(2)}s)`,
			});
		}
	}
	return findings;
};

const lintBeatTimeline = (m: AuditReelVideoManifestV5): LintFinding[] => {
	const findings: LintFinding[] = [];
	const beats = [...m.beats].sort((a, b) => a.start - b.start);

	beats.forEach((b) => {
		if (b.end <= b.start) {
			findings.push({
				rule: 'timeline/beat-duration',
				severity: 'error',
				message: `beat ${b.beat} ends at or before it starts (${b.start}-${b.end}s)`,
			});
		}
	});

	for (let i = 1; i < beats.length; i++) {
		const gap = beats[i].start - beats[i - 1].end;
		if (gap > 0.5) {
			findings.push({
				rule: 'timeline/beat-gap',
				severity: 'error',
				message:
					`${gap.toFixed(2)}s of nothing between ${beats[i - 1].beat} and ${beats[i].beat}; ` +
					'a black hole in the middle of an audit reads as a broken file',
			});
		}
	}

	const last = beats[beats.length - 1];
	if (last && Math.abs(last.end - m.output.duration_s) > 1.0) {
		findings.push({
			rule: 'timeline/coverage',
			severity: 'error',
			message: `beats end at ${last.end.toFixed(2)}s but the output is ${m.output.duration_s.toFixed(2)}s`,
		});
	}
	return findings;
};

const lintCueBinding = (m: AuditReelVideoManifestV5): LintFinding[] => {
	const findings: LintFinding[] = [];
	const beatOf = new Map<string, (typeof m.beats)[number]>();
	m.beats.forEach((b) => b.sentence_ids.forEach((sid) => beatOf.set(sid, b)));

	m.cues.forEach((c) => {
		const beat = beatOf.get(c.sentence_id);
		if (!beat) {
			findings.push({
				rule: 'timeline/cue-orphan',
				severity: 'error',
				message: `cue on ${c.sentence_id} belongs to no beat`,
			});
			return;
		}
		if (c.cue_start < beat.start - 0.001) {
			findings.push({
				rule: 'timeline/cue-before-beat',
				severity: 'error',
				message: `cue on ${c.sentence_id} starts before its beat ${beat.beat}`,
			});
		}
		if (c.cue_end > beat.end + 0.5) {
			findings.push({
				rule: 'timeline/cue-outlives-beat',
				severity: 'error',
				message: `cue on ${c.sentence_id} outlives beat ${beat.beat} by ${(c.cue_end - beat.end).toFixed(2)}s`,
			});
		}
	});
	return findings;
};

/**
 * Re-projects every focus box through the exact transform the renderer will use.
 * A box that lands off-frame is a circle drawn around nothing.
 */
const lintFocusBoxes = (
	m: AuditReelVideoManifestV5,
	maskedChromeCssPx: number,
): LintFinding[] => {
	const findings: LintFinding[] = [];
	const beatOf = new Map<string, (typeof m.beats)[number]>();
	m.beats.forEach((b) => b.sentence_ids.forEach((sid) => beatOf.set(sid, b)));

	const space = captureSpaceOf(m, maskedChromeCssPx);

	// The camera frames the beat's declared target, not whichever box we happen to be
	// checking. Focusing on the box under test would make it trivially centred and the
	// check vacuous — every box would pass, including ones that really do drift off.
	const boxOfEvidence = new Map(
		m.cues.filter((c) => c.focus_box).map((c) => [c.evidence_id, c.focus_box!]),
	);

	m.cues.forEach((c) => {
		if (!c.focus_box) return;
		const beat = beatOf.get(c.sentence_id);
		const zoom = beat?.camera?.to_scale ?? 1;
		const targetId = beat?.camera?.target_box_id;
		const targetBox = targetId ? boxOfEvidence.get(targetId) : undefined;
		const camera =
			zoom > 1
				? focusOn(rectToCanvas(targetBox ?? c.focus_box, space), zoom)
				: {zoom: 1};
		try {
			assertBoxOnScreen(
				projectRect(c.focus_box, space, camera),
				`${c.sentence_id}/${c.attention_device}`,
			);
		} catch (err) {
			findings.push({
				rule: 'geometry/box-off-screen',
				severity: 'error',
				message: (err as Error).message,
			});
		}
	});
	return findings;
};

const lintAssets = (m: AuditReelVideoManifestV5, manifestPath: string): LintFinding[] => {
	const base = dirname(resolve(manifestPath));
	const findings: LintFinding[] = [];
	const check = (p: string | null | undefined, what: string) => {
		if (!p) return;
		const full = isAbsolute(p) ? p : resolve(base, p);
		if (!existsSync(full)) {
			findings.push({
				rule: 'assets/missing',
				severity: 'error',
				message: `${what} not found on disk: ${full}`,
			});
		}
	};

	check(m.media.raw_recording?.path, 'raw recording');
	m.media.screenshots.forEach((s) => check(s.path, `screenshot ${s.id}`));
	check(m.audio.voice_master, 'voice master');
	check(m.audio.word_timestamps, 'word timestamps');
	check(m.audio.bed?.path, 'music bed');
	m.audio.sfx.forEach((s) => check(s.path, `sfx ${s.kind}@${s.at}s`));

	const shotIds = new Set(m.media.screenshots.map((s) => s.id));
	m.beats.forEach((b) => {
		if (b.source.kind === 'plate' && !shotIds.has(b.source.ref)) {
			findings.push({
				rule: 'assets/unknown-plate',
				severity: 'error',
				message: `beat ${b.beat} references unknown screenshot ${b.source.ref}`,
			});
		}
	});
	return findings;
};

/** SOP Step 41: the URL must stay up long enough to read and type. */
const lintCta = (m: AuditReelVideoManifestV5): LintFinding[] => {
	const visible = m.cta.visible_to - m.cta.visible_from;
	if (visible < 6.0) {
		return [
			{
				rule: 'cta/legibility',
				severity: 'error',
				message: `CTA URL on screen for ${visible.toFixed(2)}s; SOP Step 41 requires at least 6s`,
			},
		];
	}
	return [];
};

/**
 * SOP Step 33: captions must not cover the evidence currently being highlighted.
 * A caption in the lower third while the highlight is also in the lower third hides
 * the exact thing the sentence is about.
 */
const lintCaptionCollisions = (
	m: AuditReelVideoManifestV5,
	maskedChromeCssPx: number,
): LintFinding[] => {
	const findings: LintFinding[] = [];
	const space = captureSpaceOf(m, maskedChromeCssPx);
	const LOWER_THIRD_TOP = 1080 * 0.72;
	const UPPER_THIRD_BOTTOM = 1080 * 0.28;

	m.cues.forEach((c) => {
		if (!c.focus_box) return;
		const box = rectToCanvas(c.focus_box, space);
		const overlapping = m.captions.filter(
			(cap) => cap.start < c.cue_end && c.cue_start < cap.end,
		);
		overlapping.forEach((cap) => {
			const inLower = box.y + box.height > LOWER_THIRD_TOP;
			const inUpper = box.y < UPPER_THIRD_BOTTOM;
			if (cap.position === 'lower_third' && inLower) {
				findings.push({
					rule: 'captions/covers-evidence',
					severity: 'error',
					message: `caption on ${cap.sentence_id} sits in the lower third over evidence ${c.evidence_id}; flip it to upper_third`,
				});
			}
			if (cap.position === 'upper_third' && inUpper) {
				findings.push({
					rule: 'captions/covers-evidence',
					severity: 'error',
					message: `caption on ${cap.sentence_id} sits in the upper third over evidence ${c.evidence_id}; flip it to lower_third`,
				});
			}
		});
	});
	return findings;
};

export const lintManifest = (
	m: AuditReelVideoManifestV5,
	opts: {manifestPath: string; maskedChromeCssPx?: number; checkAssets?: boolean},
): LintFinding[] => {
	const mask = opts.maskedChromeCssPx ?? 0;
	return [
		...lintAttentionOverlap(m),
		...lintBeatTimeline(m),
		...lintCueBinding(m),
		...lintFocusBoxes(m, mask),
		...lintCaptionCollisions(m, mask),
		...lintCta(m),
		...(opts.checkAssets === false ? [] : lintAssets(m, opts.manifestPath)),
	];
};

export class ManifestLintError extends Error {}

export const assertManifestClean = (
	m: AuditReelVideoManifestV5,
	opts: {manifestPath: string; maskedChromeCssPx?: number; checkAssets?: boolean},
): void => {
	const findings = lintManifest(m, opts);
	const errors = findings.filter((f) => f.severity === 'error');
	if (errors.length > 0) {
		throw new ManifestLintError(
			`manifest lint failed with ${errors.length} error(s):\n  - ` +
				errors.map((f) => `[${f.rule}] ${f.message}`).join('\n  - '),
		);
	}
};
