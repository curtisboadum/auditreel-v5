// @status: green — caption legibility through the fade
// @issues: none
// @todo: none
//
// A real frame from the Example reel: caption "it themselves." mid-fade over the light
// green of a Google Maps page, white on washed-out green, unreadable. The independent
// reviewer called it release-blocking and was right. The property below is what stops
// it recurring for any page the capture happens to land on.

import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {isLegible, plateOpacity} from '../src/lib/captionFade.ts';
import {COLOR} from '../src/lib/theme.ts';

const scrimAlpha = (() => {
	const m = /rgba\([^)]*,\s*([\d.]+)\s*\)/.exec(COLOR.scrim);
	assert.ok(m, `COLOR.scrim ${COLOR.scrim} is not an rgba() the fade can reason about`);
	return Number(m[1]);
})();

describe('the plate resolves ahead of the text', () => {
	it('is already solid while the text is still arriving', () => {
		assert.equal(plateOpacity(1 / 5), 1);
	});

	it('never exceeds full opacity', () => {
		assert.equal(plateOpacity(1), 1);
		assert.equal(plateOpacity(4), 1);
	});

	it('is gone when the text is gone, so no empty box is left on screen', () => {
		assert.equal(plateOpacity(0), 0);
	});
});

describe('a caption is legible at every point it is visible', () => {
	it('holds through the whole ramp at the theme scrim', () => {
		for (let step = 0; step <= 60; step++) {
			const text = step / 60;
			assert.ok(
				isLegible(text, scrimAlpha),
				`text opacity ${text.toFixed(3)} is not legible against scrim ${scrimAlpha}`,
			);
		}
	});

	it('catches a scrim too weak to carry the text', () => {
		assert.equal(isLegible(0.5, 0.3), false);
	});
});
