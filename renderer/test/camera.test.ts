// @status: green — projection and camera transform tests
// @issues: none
// @todo: none
//
// A highlight that has slid off its evidence is a circle drawn around nothing, so the
// interesting assertions here are the ones that prove the box still lands on the thing
// it was measured from, and that assertBoxOnScreen actually throws when it does not.

import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {
	applyCamera,
	assertBoxOnScreen,
	BoxOffScreenError,
	CANVAS,
	cameraTransform,
	fitCaptureToCanvas,
	focusOn,
	projectRect,
	rectToCanvas,
	type CaptureSpace,
} from '../src/lib/camera.ts';

const space: CaptureSpace = {
	viewport: {width: 1512, height: 858},
	deviceScaleFactor: 2,
	maskedChromeCssPx: 55,
};

describe('fitCaptureToCanvas', () => {
	it('contains the capture inside the canvas without cropping', () => {
		const fit = fitCaptureToCanvas(space);
		assert.ok(fit.srcW * fit.scale <= CANVAS.width + 0.001);
		assert.ok(fit.srcH * fit.scale <= CANVAS.height + 0.001);
	});

	it('centres the letterboxing', () => {
		const fit = fitCaptureToCanvas(space);
		assert.ok(fit.offsetX >= 0);
		assert.ok(fit.offsetY >= 0);
	});

	it('excludes the masked browser chrome from the source height', () => {
		const masked = fitCaptureToCanvas(space);
		const unmasked = fitCaptureToCanvas({...space, maskedChromeCssPx: 0});
		assert.ok(masked.srcH < unmasked.srcH, 'masking must shrink the source frame');
	});
});

describe('rectToCanvas', () => {
	it('shifts a rect up by exactly the masked chrome height', () => {
		const atTop = rectToCanvas({x: 0, y: 55, width: 10, height: 10}, space);
		const fit = fitCaptureToCanvas(space);
		assert.ok(
			Math.abs(atTop.y - fit.offsetY) < 0.001,
			'a rect at the mask boundary must land at the top of the fitted frame',
		);
	});

	it('scales width and height by dpr and fit together', () => {
		const r = rectToCanvas({x: 100, y: 155, width: 200, height: 50}, space);
		const fit = fitCaptureToCanvas(space);
		assert.ok(Math.abs(r.width - 200 * 2 * fit.scale) < 0.001);
		assert.ok(Math.abs(r.height - 50 * 2 * fit.scale) < 0.001);
	});
});

describe('applyCamera', () => {
	it('is the identity at zoom 1 with a centred focus', () => {
		const rect = {x: 100, y: 200, width: 50, height: 40};
		const out = applyCamera(rect, {zoom: 1});
		assert.deepEqual(out, rect);
	});

	it('centres a focused rect that the frame can reach', () => {
		const canvasRect = {x: 870, y: 512, width: 180, height: 56};
		const out = applyCamera(canvasRect, focusOn(canvasRect, 1.3));
		assert.ok(Math.abs(out.x + out.width / 2 - CANVAS.width / 2) < 0.001);
		assert.ok(Math.abs(out.y + out.height / 2 - CANVAS.height / 2) < 0.001);
	});
});

describe('focusOn never pans past the edge of its own footage', () => {
	// The evidence this reel is built on sits at the edges: a website row 72px from the
	// left of a Maps panel, an action row near the bottom. Centring those literally, at
	// any zoom, walks the frame off its own picture and fills the gap with background —
	// which reads as a broken render, on the one shot the whole reel is about.
	const edgeCases = [
		{name: 'a box against the left edge', rect: {x: 72, y: 602, width: 402, height: 40}},
		{name: 'a box against the right edge', rect: {x: 1840, y: 540, width: 60, height: 40}},
		{name: 'a box against the top', rect: {x: 900, y: 4, width: 200, height: 40}},
		{name: 'a box against the bottom', rect: {x: 900, y: 1030, width: 200, height: 46}},
	];

	for (const {name, rect} of edgeCases) {
		it(`keeps the frame filled for ${name}`, () => {
			const zoom = 1.18;
			const camera = focusOn(rect, zoom);
			// The whole capture frame, projected. Any edge inside the canvas is background.
			const frame = applyCamera({x: 0, y: 0, width: CANVAS.width, height: CANVAS.height}, camera);

			assert.ok(frame.x <= 0.001, `left edge exposed by ${(-frame.x).toFixed(1)}px`);
			assert.ok(frame.y <= 0.001, `top edge exposed by ${(-frame.y).toFixed(1)}px`);
			assert.ok(frame.x + frame.width >= CANVAS.width - 0.001, 'right edge exposed');
			assert.ok(frame.y + frame.height >= CANVAS.height - 0.001, 'bottom edge exposed');
		});

		it(`still brings ${name} inside the frame`, () => {
			const projected = applyCamera(rect, focusOn(rect, 1.18));
			assert.doesNotThrow(() => assertBoxOnScreen(projected, name));
		});
	}

	it('is unconstrained at zoom 1, where there is no slack to spend', () => {
		const rect = {x: 72, y: 602, width: 402, height: 40};
		const frame = applyCamera(
			{x: 0, y: 0, width: CANVAS.width, height: CANVAS.height},
			focusOn(rect, 1),
		);
		assert.deepEqual(
			{x: frame.x, y: frame.y},
			{x: 0, y: 0},
			'at zoom 1 the only camera that fills the frame is the centred one',
		);
	});
});

describe('cameraTransform agrees with applyCamera', () => {
	// If these two drift apart, every highlight drifts away from its pixels. This is
	// the single most load-bearing assertion in the renderer.
	it('maps a point identically for a range of zooms and focal points', () => {
		const cases = [
			{zoom: 1.0, focus: {x: 960, y: 540}},
			{zoom: 1.15, focus: {x: 400, y: 300}},
			{zoom: 1.35, focus: {x: 1500, y: 900}},
			{zoom: 1.6, focus: {x: 100, y: 100}},
		];
		for (const camera of cases) {
			const point = {x: 640, y: 480, width: 0, height: 0};
			const viaMatrix = applyCamera(point, camera);

			// Reconstruct what the CSS transform does: translate(tx,ty) scale(z)
			const t = cameraTransform(camera);
			const [, tx, ty, z] = t.match(
				/translate\((-?[\d.]+)px, (-?[\d.]+)px\) scale\(([\d.]+)\)/,
			)!.map(Number) as unknown as [string, number, number, number];
			const viaCss = {x: point.x * z + tx, y: point.y * z + ty};

			assert.ok(
				Math.abs(viaMatrix.x - viaCss.x) < 0.001 &&
					Math.abs(viaMatrix.y - viaCss.y) < 0.001,
				`transform disagreement at zoom ${camera.zoom}: ` +
					`matrix=(${viaMatrix.x}, ${viaMatrix.y}) css=(${viaCss.x}, ${viaCss.y})`,
			);
		}
	});
});

describe('assertBoxOnScreen', () => {
	it('accepts a box fully inside the frame', () => {
		assert.doesNotThrow(() =>
			assertBoxOnScreen({x: 100, y: 100, width: 200, height: 100}, 'ok'),
		);
	});

	it('THROWS on a box pushed off frame by the camera', () => {
		// A real drift: an element near the right edge, zoomed toward a focal point on
		// the left, ends up outside the canvas.
		const rect = {x: 1400, y: 300, width: 180, height: 56};
		const camera = focusOn({x: 100, y: 300, width: 100, height: 50}, 1.35);
		const projected = applyCamera(rect, camera);
		assert.throws(
			() => assertBoxOnScreen(projected, 'drifted'),
			BoxOffScreenError,
			'a box outside the canvas must stop the render, not be silently clipped',
		);
	});

	it('THROWS on each edge independently', () => {
		const cases = [
			{x: -10, y: 100, width: 50, height: 50},
			{x: 100, y: -10, width: 50, height: 50},
			{x: 1900, y: 100, width: 50, height: 50},
			{x: 100, y: 1050, width: 50, height: 50},
		];
		for (const rect of cases) {
			assert.throws(() => assertBoxOnScreen(rect, 'edge'), BoxOffScreenError);
		}
	});

	it('respects a safety margin', () => {
		const rect = {x: 5, y: 100, width: 50, height: 50};
		assert.doesNotThrow(() => assertBoxOnScreen(rect, 'no-margin'));
		assert.throws(() => assertBoxOnScreen(rect, 'margin', CANVAS, 40), BoxOffScreenError);
	});
});

describe('projectRect end to end', () => {
	it('keeps a mid-frame element on screen at the grammar maximum zoom', () => {
		const domRect = {x: 400, y: 300, width: 200, height: 60};
		const canvasRect = rectToCanvas(domRect, space);
		const projected = projectRect(domRect, space, focusOn(canvasRect, 1.35));
		assert.doesNotThrow(() => assertBoxOnScreen(projected, 'mid-frame'));
	});
});
