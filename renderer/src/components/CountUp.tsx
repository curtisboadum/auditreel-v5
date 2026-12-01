// @status: green — numbers that climb, so a gap is felt rather than read
// @issues: none
// @todo: none
//
// 32 and 554 on a slide are two facts. 32 arriving almost immediately while 554 is
// still climbing is the same two facts with the distance between them made physical.
// Both counters run for the same duration, which is what makes the difference in rate
// legible — the small number finishes early and waits.

import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';

import {registerAttentionDevice} from '../lib/attentionGuard.ts';
import {COLOR, FONT, TYPE} from '../lib/theme.ts';

export const useCountValue = (target: number, durationMs: number): number => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();
	const frames = Math.max(1, Math.round((durationMs / 1000) * fps));
	return Math.round(
		interpolate(frame, [0, frames], [0, target], {
			extrapolateLeft: 'clamp',
			extrapolateRight: 'clamp',
			// Decelerating: fast off the line, settling onto the true number.
			easing: (t) => 1 - Math.pow(1 - t, 2.4),
		}),
	);
};

export const CountUp: React.FC<{
	value: number;
	label: string;
	cueId?: string;
	tone?: 'neutral' | 'warm';
	durationMs?: number;
	align?: 'left' | 'center';
}> = ({value, label, cueId, tone = 'neutral', durationMs = 1600, align = 'center'}) => {
	const frame = useCurrentFrame();
	if (cueId) registerAttentionDevice(frame, 'count_up', cueId);

	const shown = useCountValue(value, durationMs);

	return (
		<div style={{textAlign: align, fontFamily: FONT.sans}}>
			<div
				style={{
					fontSize: TYPE.stat.size,
					fontWeight: TYPE.stat.weight,
					letterSpacing: TYPE.stat.tracking,
					lineHeight: 1,
					color: tone === 'warm' ? COLOR.accentWarm : COLOR.ink,
					// Tabular figures stop the number jittering horizontally as it climbs.
					fontVariantNumeric: 'tabular-nums',
				}}
			>
				{shown.toLocaleString('en-US')}
			</div>
			<div
				style={{
					marginTop: 14,
					fontSize: TYPE.statLabel.size,
					fontWeight: TYPE.statLabel.weight,
					letterSpacing: TYPE.statLabel.tracking,
					textTransform: 'uppercase',
					color: COLOR.inkDim,
				}}
			>
				{label}
			</div>
		</div>
	);
};
