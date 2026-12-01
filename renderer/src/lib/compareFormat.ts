// @status: green — comparison-row number formatting
// @issues: none
// @todo: none
//
// Lives in lib rather than beside the component because it is the testable half: node's
// built-in TypeScript runner reads .ts but not .tsx, so logic that stays in a component
// file is logic no test can reach.

/** Value as it appears on one side of a comparison row. */
export type CompareValue = string | number;

/**
 * Decimal places for BOTH sides of a row, decided by the row rather than by each value.
 *
 * A rating of 5.0 stringifies to "5" and lands beside "4.7". On a card whose entire job
 * is to be read as a measurement, that single glance reads as a rounding slip, and it
 * costs the reel exactly the credibility the card exists to build. Counts stay whole,
 * because neither side of that row carries a fraction.
 */
export const rowDecimals = (row: {left: CompareValue; right: CompareValue}): number => {
	const places = (v: CompareValue) => {
		if (typeof v !== 'number' || Number.isInteger(v)) return 0;
		return (String(v).split('.')[1] ?? '').length;
	};
	return Math.max(places(row.left), places(row.right));
};

/** A row value as it should be printed, with the row's shared precision. */
export const formatCompareValue = (value: CompareValue, decimals: number): string =>
	typeof value === 'number'
		? value.toLocaleString('en-US', {
				minimumFractionDigits: decimals,
				maximumFractionDigits: decimals,
			})
		: String(value);
