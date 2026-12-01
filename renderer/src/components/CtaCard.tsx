// @status: green — personalised summary and the contrarian close
// @issues: none
// @todo: none
//
// SOP Step 41. The summary lists only what was captured, in the prospect's own terms,
// then the close removes pressure instead of applying it: run the search yourself, and
// if you are comfortable with what you see, ignore this. No pricing, no packages, no
// guarantees — Step 41 forbids all three, and they would undercut the audit anyway.

import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';

import {COLOR, FONT, SAFE, TYPE} from '../lib/theme.ts';

const Line: React.FC<{text: string; index: number; accent?: boolean}> = ({
	text,
	index,
	accent,
}) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();
	const delay = Math.round(fps * (0.25 + index * 0.3));
	const s = spring({
		frame: frame - delay,
		fps,
		durationInFrames: Math.round(fps * 0.4),
		config: {damping: 200, mass: 0.7, stiffness: 84},
	});

	return (
		<div
			style={{
				display: 'flex',
				alignItems: 'baseline',
				gap: 18,
				marginBottom: 18,
				opacity: s,
				transform: `translateY(${(1 - s) * 12}px)`,
			}}
		>
			<div
				style={{
					width: 10,
					height: 10,
					borderRadius: 5,
					backgroundColor: accent ? COLOR.accent : COLOR.accentWarm,
					flexShrink: 0,
				}}
			/>
			<div
				style={{
					fontSize: TYPE.cardLine.size,
					fontWeight: TYPE.cardLine.weight,
					letterSpacing: TYPE.cardLine.tracking,
					color: COLOR.ink,
				}}
			>
				{text}
			</div>
		</div>
	);
};

export const SummaryCard: React.FC<{businessName: string; findings: string[]}> = ({
	businessName,
	findings,
}) => (
	<AbsoluteFill
		style={{
			backgroundColor: COLOR.bg,
			fontFamily: FONT.sans,
			padding: `${SAFE.marginTop}px ${SAFE.marginX}px`,
			justifyContent: 'center',
		}}
	>
		<div
			style={{
				fontSize: TYPE.cardTitle.size,
				fontWeight: TYPE.cardTitle.weight,
				letterSpacing: TYPE.cardTitle.tracking,
				color: COLOR.ink,
				marginBottom: 10,
			}}
		>
			{businessName}
		</div>
		<div style={{fontSize: 28, color: COLOR.inkDim, marginBottom: 40}}>
			What customers currently see
		</div>
		{findings.map((f, i) => (
			<Line key={f} text={f} index={i} />
		))}
	</AbsoluteFill>
);

export const CtaCard: React.FC<{lines: string[]; url: string}> = ({lines, url}) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();

	const urlDelay = Math.round(fps * (0.25 + lines.length * 0.3));
	const urlIn = spring({
		frame: frame - urlDelay,
		fps,
		durationInFrames: Math.round(fps * 0.45),
		config: {damping: 200, mass: 0.7, stiffness: 80},
	});

	// The underline draws under the URL rather than appearing: it earns a beat of
	// attention on the one thing the viewer is meant to type.
	const ruleWidth = interpolate(
		frame - urlDelay - Math.round(fps * 0.2),
		[0, Math.round(fps * 0.5)],
		[0, 1],
		{extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: (t) => 1 - Math.pow(1 - t, 3)},
	);

	return (
		<AbsoluteFill
			style={{
				backgroundColor: COLOR.bg,
				fontFamily: FONT.sans,
				padding: `${SAFE.marginTop}px ${SAFE.marginX}px`,
				justifyContent: 'center',
			}}
		>
			{lines.map((l, i) => (
				<Line key={l} text={l} index={i} accent={i === 0} />
			))}

			<div
				style={{
					marginTop: 54,
					opacity: urlIn,
					transform: `translateY(${(1 - urlIn) * 14}px)`,
				}}
			>
				<div
					style={{
						fontSize: TYPE.url.size,
						fontWeight: TYPE.url.weight,
						letterSpacing: TYPE.url.tracking,
						color: COLOR.accent,
						fontFamily: FONT.mono,
					}}
				>
					{url}
				</div>
				<div
					style={{
						marginTop: 14,
						height: 4,
						borderRadius: 2,
						width: `${ruleWidth * 62}%`,
						backgroundColor: COLOR.accent,
						opacity: 0.7,
					}}
				/>
			</div>
		</AbsoluteFill>
	);
};
