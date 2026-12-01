// @status: green — comparison-row number formatting
// @issues: none
// @todo: none
//
// The comparison card is the moment the reel asks to be read as a measurement. A row
// showing "5" against "4.7" undoes that in a single glance, and it is exactly what
// stringifying each side independently produces from a rating of 5.0.

import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {formatCompareValue, rowDecimals} from '../src/lib/compareFormat.ts';

describe('rowDecimals aligns both sides of a row', () => {
	it('gives a whole rating the decimal its neighbour has', () => {
		assert.equal(rowDecimals({left: 5.0, right: 4.7}), 1);
	});

	it('keeps counts whole when neither side has a fraction', () => {
		assert.equal(rowDecimals({left: 371, right: 32}), 0);
	});

	it('follows the more precise side', () => {
		assert.equal(rowDecimals({left: 4.75, right: 4.7}), 2);
	});

	it('leaves string rows alone', () => {
		assert.equal(rowDecimals({left: 'Present', right: 'Absent'}), 0);
	});
});

describe('formatCompareValue prints at the row precision', () => {
	it('pads a whole rating to match its neighbour', () => {
		assert.equal(formatCompareValue(5, 1), '5.0');
	});

	it('groups large counts', () => {
		assert.equal(formatCompareValue(1371, 0), '1,371');
	});

	it('passes strings through untouched', () => {
		assert.equal(formatCompareValue('Absent', 1), 'Absent');
	});
})
