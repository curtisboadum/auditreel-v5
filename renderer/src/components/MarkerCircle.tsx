// @status: green — hand-drawn marker circle attention device
// @issues: none
// @todo: none
//
// SOP Step 8: "Draw an animated marker circle around the card." Drawn as a stroke that
// travels, not a shape that fades in, because a circle that appears whole reads as a
// graphic overlay while one that draws reads as someone pointing at the screen.
//
// The ellipse is deliberately imperfect and overshoots where it closes, the way a real
// marker does. That irregularity is deterministic — derived from the box geometry, not
// random — so the frame is identical on every render.

import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';

import {assertBoxOnScreen, type Rect} from '../lib/camera.ts';
import {registerAttentionDevice} from '../lib/attentionGuard.ts';
import {COLOR, MOTION} from '../lib/theme.ts';

/** A closed, slightly lopsided ellipse with a marker-like overshoot at the join. */
const ellipsePath = (r: Rect): string => {
	const padX = Math.max(14, r.width * 0.07);
	const padY = Math.max(12, r.height * 0.22);
	const cx = r.x + r.width / 2;
	const cy = r.y + r.height / 2;
	const rx = r.width / 2 + padX;
	const ry = r.height / 2 + padY;

	// Wobble scales with the box, so a big card gets a big loose loop and a small
	// button gets a tight one. Same box in, same path out.
	const w = Math.min(rx, ry) * 0.06;

	const start = `${cx + rx} ${cy}`;
	return [
		`M ${start}`,
		`C ${cx + rx} ${cy + ry * 0.62 + w}, ${cx + rx * 0.6} ${cy + ry}, ${cx} ${cy + ry}`,
		`C ${cx - rx * 0.62} ${cy + ry}, ${cx - rx} ${cy + ry * 0.6 - w}, ${cx - rx} ${cy}`,
		`C ${cx - rx} ${cy - ry * 0.6 - w}, ${cx - rx * 0.6} ${cy - ry}, ${cx} ${cy - ry}`,
		`C ${cx + rx * 0.62} ${cy - ry}, ${cx + rx} ${cy - ry * 0.62 + w}, ${cx + rx} ${cy}`,
		// Overshoot past the join, like a hand that keeps going.
		`C ${cx + rx} ${cy + ry * 0.2}, ${cx + rx * 0.94} ${cy + ry * 0.34}, ${cx + rx * 0.8} ${cy + ry * 0.42}`,
	].join(' ');
};

export const MarkerCircle: React.FC<{
	/** Screen-space rect, already projected through the camera. */
	box: Rect;
	cueId: string;
	/** Absolute timeline frame; see Spotlight for why this is not useCurrentFrame(). */
	absoluteFrame: number;
	label?: string;
	animateInMs?: number;
}> = ({box, cueId, absoluteFrame, label, animateInMs = MOTION.deviceInMs}) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();

	registerAttentionDevice(absoluteFrame, 'marker_circle', cueId);
	assertBoxOnScreen(box, `marker_circle/${cueId}`);

	const drawFrames = Math.max(1, Math.round((animateInMs / 1000) * fps));
	const progress = interpolate(frame, [0, drawFrames], [0, 1], {
		extrapolateLeft: 'clamp',
		extrapolateRight: 'clamp',
		easing: (t) => 1 - Math.pow(1 - t, 2),
	});

	const path = ellipsePath(box);
	const LENGTH = 4000; // comfortably longer than any path we draw at 1920x1080

	return (
		<AbsoluteFill>
			<svg width={1920} height={1080} style={{position: 'absolute', inset: 0}}>
				<path
					d={path}
					fill="none"
					stroke={COLOR.accent}
					strokeWidth={7}
					strokeLinecap="round"
					strokeDasharray={LENGTH}
					strokeDashoffset={LENGTH * (1 - progress)}
					opacity={0.96}
				/>
			</svg>
			{label ? (
				<div
					style={{
						position: 'absolute',
						left: box.x,
						top: Math.max(12, box.y - 58),
						padding: '8px 16px',
						borderRadius: 8,
						backgroundColor: COLOR.accent,
						color: COLOR.bg,
						fontWeight: 700,
						fontSize: 24,
						letterSpacing: 0.2,
						opacity: interpolate(progress, [0.55, 1], [0, 1], {
							extrapolateLeft: 'clamp',
							extrapolateRight: 'clamp',
						}),
					}}
				>
					{label}
				</div>
			) : null}
		</AbsoluteFill>
	);
};
