// @status: green — rank label, callout and underline attention devices
// @issues: none
// @todo: none
//
// The quiet devices. Each registers with the attention guard exactly like the loud
// ones do, because "it's only a small label" is precisely how two things end up
// competing for the same eye at the same moment.

import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';

import {assertBoxOnScreen, type Rect} from '../lib/camera.ts';
import {registerAttentionDevice} from '../lib/attentionGuard.ts';
import {COLOR, FONT, MOTION, TYPE} from '../lib/theme.ts';

const useRise = (durationMs: number) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();
	const s = spring({
		frame,
		fps,
		durationInFrames: Math.max(1, Math.round((durationMs / 1000) * fps)),
		config: {damping: 200, mass: 0.6, stiffness: 90},
	});
	return {opacity: s, translateY: (1 - s) * 14};
};

/** SOP Step 8 step 5: "Display a small rank label, such as #8". Small, not a title card. */
export const RankLabel: React.FC<{
	box: Rect;
	cueId: string;
	/** Absolute timeline frame; see Spotlight for why this is not useCurrentFrame(). */
	absoluteFrame: number;
	text: string;
}> = ({box, cueId, absoluteFrame, text}) => {
	registerAttentionDevice(absoluteFrame, 'rank_label', cueId);
	assertBoxOnScreen(box, `rank_label/${cueId}`);
	const {opacity, translateY} = useRise(MOTION.deviceInMs);

	return (
		<AbsoluteFill style={{pointerEvents: 'none'}}>
			<div
				style={{
					position: 'absolute',
					left: box.x + box.width + 28,
					top: box.y + box.height / 2 - 44,
					opacity,
					transform: `translateY(${translateY}px)`,
					fontFamily: FONT.sans,
					fontSize: TYPE.rank.size,
					fontWeight: TYPE.rank.weight,
					letterSpacing: TYPE.rank.tracking,
					color: COLOR.accent,
					textShadow: '0 4px 24px rgba(0,0,0,0.55)',
				}}
			>
				{text}
			</div>
		</AbsoluteFill>
	);
};

export const Callout: React.FC<{
	box: Rect | null;
	cueId: string;
	/** Absolute timeline frame; see Spotlight for why this is not useCurrentFrame(). */
	absoluteFrame: number;
	text: string;
	placement?: 'above' | 'below';
}> = ({box, cueId, absoluteFrame, text, placement = 'above'}) => {
	registerAttentionDevice(absoluteFrame, 'callout', cueId);
	if (box) assertBoxOnScreen(box, `callout/${cueId}`);
	const {opacity, translateY} = useRise(MOTION.deviceInMs);

	const left = box ? box.x : 1920 / 2 - 260;
	const top = box
		? placement === 'above'
			? Math.max(16, box.y - 74)
			: Math.min(1080 - 74, box.y + box.height + 20)
		: 140;

	return (
		<AbsoluteFill style={{pointerEvents: 'none'}}>
			<div
				style={{
					position: 'absolute',
					left,
					top,
					opacity,
					transform: `translateY(${translateY}px)`,
					padding: '10px 18px',
					borderRadius: 10,
					border: `1px solid ${COLOR.hairline}`,
					backgroundColor: 'rgba(21, 26, 33, 0.94)',
					color: COLOR.ink,
					fontFamily: FONT.sans,
					fontSize: TYPE.badge.size,
					fontWeight: TYPE.badge.weight,
					letterSpacing: TYPE.badge.tracking,
					maxWidth: 620,
				}}
			>
				{text}
			</div>
		</AbsoluteFill>
	);
};

/** A stroke that travels along the bottom edge of an element, for "read this line". */
export const Underline: React.FC<{
	box: Rect;
	cueId: string;
	/** Absolute timeline frame; see Spotlight for why this is not useCurrentFrame(). */
	absoluteFrame: number;
	animateInMs?: number;
}> = ({box, cueId, absoluteFrame, animateInMs = MOTION.deviceInMs}) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();
	registerAttentionDevice(absoluteFrame, 'underline', cueId);
	assertBoxOnScreen(box, `underline/${cueId}`);

	const inFrames = Math.max(1, Math.round((animateInMs / 1000) * fps));
	const progress = interpolate(frame, [0, inFrames], [0, 1], {
		extrapolateLeft: 'clamp',
		extrapolateRight: 'clamp',
		easing: (t) => 1 - Math.pow(1 - t, 3),
	});

	return (
		<AbsoluteFill style={{pointerEvents: 'none'}}>
			<div
				style={{
					position: 'absolute',
					left: box.x,
					top: box.y + box.height + 8,
					width: box.width * progress,
					height: 5,
					borderRadius: 3,
					backgroundColor: COLOR.accent,
				}}
			/>
		</AbsoluteFill>
	);
};
