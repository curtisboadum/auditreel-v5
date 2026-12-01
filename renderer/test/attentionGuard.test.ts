// @status: green — one-attention-device invariant tests
// @issues: none
// @todo: none

import assert from 'node:assert/strict';
import {beforeEach, describe, it} from 'node:test';

import {
	AttentionConflictError,
	attentionDeviceOnFrame,
	registerAttentionDevice,
	resetAttentionRegistry,
} from '../src/lib/attentionGuard.ts';

describe('attention guard', () => {
	beforeEach(() => resetAttentionRegistry());

	it('accepts a single device on a frame', () => {
		assert.doesNotThrow(() => registerAttentionDevice(10, 'marker_circle', 'cue-1'));
		assert.equal(attentionDeviceOnFrame(10)?.device, 'marker_circle');
	});

	it('THROWS when a second device appears on the same frame', () => {
		registerAttentionDevice(10, 'marker_circle', 'cue-1');
		assert.throws(
			() => registerAttentionDevice(10, 'spotlight', 'cue-2'),
			AttentionConflictError,
			'SOP Step 32 permits exactly one attention device at a time',
		);
	});

	it('THROWS even when the two devices are the same kind from different cues', () => {
		// Two circles at once is still two attention devices; the viewer does not know
		// which one to look at, which is the whole point of the rule.
		registerAttentionDevice(10, 'marker_circle', 'cue-1');
		assert.throws(
			() => registerAttentionDevice(10, 'marker_circle', 'cue-2'),
			AttentionConflictError,
		);
	});

	it('is idempotent for the same cue re-rendering the same frame', () => {
		// React re-renders and StrictMode double-invocation must not trip the guard.
		registerAttentionDevice(10, 'marker_circle', 'cue-1');
		assert.doesNotThrow(() => registerAttentionDevice(10, 'marker_circle', 'cue-1'));
		assert.doesNotThrow(() => registerAttentionDevice(10, 'marker_circle', 'cue-1'));
	});

	it('allows different devices on different frames', () => {
		assert.doesNotThrow(() => {
			registerAttentionDevice(10, 'marker_circle', 'cue-1');
			registerAttentionDevice(11, 'spotlight', 'cue-2');
			registerAttentionDevice(12, 'rank_label', 'cue-3');
		});
	});

	it('clears between runs so a stale frame cannot poison the next render', () => {
		registerAttentionDevice(10, 'marker_circle', 'cue-1');
		resetAttentionRegistry();
		assert.equal(attentionDeviceOnFrame(10), undefined);
		assert.doesNotThrow(() => registerAttentionDevice(10, 'spotlight', 'cue-2'));
	});
});
