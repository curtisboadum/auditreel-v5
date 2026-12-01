// @status: green — like-for-like side-by-side comparison
// @issues: none
// @todo: none
//
// SOP Step 40. Left is the higher-ranking comparable business, right is the prospect,
// and only like-for-like fields appear: rating against rating, reviews against reviews.
// Cherry-picking different fields on each side to make the prospect look worse is
// explicitly forbidden, and the row model here makes it awkward to do by accident —
// a row needs both values or it does not render.
//
// Styling is warm gold on the prospect side, never red. Step 40: "The design should
// feel like a professional audit, not public shaming."

import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';

import {registerAttentionDevice} from '../lib/attentionGuard.ts';
import {formatCompareValue, rowDecimals} from '../lib/compareFormat.ts';
import {COLOR, FONT, SAFE, TYPE} from '../lib/theme.ts';
import {useCountValue} from './CountUp.tsx';

export type CompareRow = {
	label: string;
	left: string | number;
	right: string | number;
	/** Marks the prospect side as the weaker one, which tints it warm. Never inferred. */
	rightIsWeaker?: boolean;
	countUp?: boolean;
};

const Value: React.FC<{
	value: string | number;
	weak: boolean;
	countUp: boolean;
	delayFrames: number;
	decimals?: number;
}> = ({value, weak, countUp, delayFrames, decimals = 0}) => {
	const frame = useCurrentFrame();
	const numeric = typeof value === 'number';
	const counted = useCountValue(numeric ? (value as number) : 0, 1500);
	const visible = frame >= delayFrames;

	const shown = formatCompareValue(
		numeric && countUp ? counted : value,
		decimals,
	);

	return (
		<div
			style={{
				fontSize: numeric ? 68 : 40,
				fontWeight: 700,
				letterSpacing: -1,
				fontVariantNumeric: 'tabular-nums',
				color: weak ? COLOR.accentWarm : COLOR.ink,
				opacity: visible ? 1 : 0,
			}}
		>
			{shown}
		</div>
	);
};

export const SplitCompare: React.FC<{
	cueId: string;
	leftTitle: string;
	rightTitle: string;
	leftSubtitle?: string;
	rightSubtitle?: string;
	rows: CompareRow[];
	sourceNote?: string;
}> = ({cueId, leftTitle, rightTitle, leftSubtitle, rightSubtitle, rows, sourceNote}) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();
	registerAttentionDevice(frame, 'split_compare', cueId);

	const enter = spring({
		frame,
		fps,
		durationInFrames: Math.round(fps * 0.5),
		config: {damping: 200, mass: 0.8, stiffness: 80},
	});

	const col = (title: string, subtitle: string | undefined, side: 'left' | 'right') => (
		<div
			style={{
				flex: 1,
				padding: '38px 44px',
				backgroundColor: COLOR.bgAlt,
				borderRadius: 18,
				border: `1px solid ${COLOR.hairline}`,
				transform: `translateX(${(1 - enter) * (side === 'left' ? -46 : 46)}px)`,
				opacity: enter,
			}}
		>
			<div
				style={{
					fontSize: 32,
					fontWeight: 700,
					letterSpacing: -0.5,
					color: COLOR.ink,
					marginBottom: 6,
				}}
			>
				{title}
			</div>
			<div style={{fontSize: 22, color: COLOR.inkDim, minHeight: 28}}>{subtitle ?? ''}</div>
		</div>
	);

	return (
		<AbsoluteFill
			style={{
				backgroundColor: COLOR.bg,
				fontFamily: FONT.sans,
				padding: `${SAFE.marginTop}px ${SAFE.marginX}px ${SAFE.marginBottom}px`,
				justifyContent: 'center',
			}}
		>
			<div style={{display: 'flex', gap: 28, marginBottom: 30}}>
				{col(leftTitle, leftSubtitle, 'left')}
				{col(rightTitle, rightSubtitle, 'right')}
			</div>

			{rows.map((row, i) => {
				const delay = Math.round(fps * (0.35 + i * 0.28));
				const rowIn = interpolate(frame, [delay, delay + Math.round(fps * 0.3)], [0, 1], {
					extrapolateLeft: 'clamp',
					extrapolateRight: 'clamp',
				});
				return (
					<div
						key={row.label}
						style={{
							display: 'flex',
							alignItems: 'center',
							gap: 28,
							padding: '20px 0',
							borderTop: `1px solid ${COLOR.hairline}`,
							opacity: rowIn,
							transform: `translateY(${(1 - rowIn) * 12}px)`,
						}}
					>
						<div style={{flex: 1, paddingLeft: 44}}>
							<Value
								value={row.left}
								weak={false}
								countUp={Boolean(row.countUp)}
								delayFrames={delay}
								decimals={rowDecimals(row)}
							/>
						</div>
						<div
							style={{
								width: 300,
								textAlign: 'center',
								fontSize: TYPE.statLabel.size,
								fontWeight: 600,
								letterSpacing: 1.4,
								textTransform: 'uppercase',
								color: COLOR.inkDim,
							}}
						>
							{row.label}
						</div>
						<div style={{flex: 1, paddingLeft: 44}}>
							<Value
								value={row.right}
								weak={Boolean(row.rightIsWeaker)}
								countUp={Boolean(row.countUp)}
								delayFrames={delay}
								decimals={rowDecimals(row)}
							/>
						</div>
					</div>
				);
			})}

			{sourceNote ? (
				<div style={{marginTop: 26, fontSize: 20, color: COLOR.inkDim, opacity: 0.8}}>
					{sourceNote}
				</div>
			) : null}
		</AbsoluteFill>
	);
};
