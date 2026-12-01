// @status: green — dim-everything-but-this attention device
// @issues: none
// @todo: none
//
// SOP Step 8: "Dim the surrounding screen." An SVG mask rather than four positioned
// scrims, so the cutout has soft corners and the edge does not shimmer as the camera
// moves underneath it.
//
// When no box is supplied this dims the whole frame evenly, which is how the reel
// marks "look at the shape of this list" without pointing at one card — the case the
// SOP calls out where the prospect is NOT visible and must not be highlighted.

import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';

import {assertBoxOnScreen, type Rect} from '../lib/camera.ts';
import {registerAttentionDevice} from '../lib/attentionGuard.ts';
import {MOTION} from '../lib/theme.ts';

export const Spotlight: React.FC<{
	box: Rect | null;
	cueId: string;
	/** Absolute timeline frame. useCurrentFrame() is Sequence-relative and would make
	 * two cues at different times look simultaneous to the guard. */
	absoluteFrame: number;
	intensity?: number;
	animateInMs?: number;
}> = ({box, cueId, absoluteFrame, intensity = 0.66, animateInMs = MOTION.dimInMs}) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();

	registerAttentionDevice(absoluteFrame, 'spotlight', cueId);
	if (box) assertBoxOnScreen(box, `spotlight/${cueId}`);

	const inFrames = Math.max(1, Math.round((animateInMs / 1000) * fps));
	const opacity = interpolate(frame, [0, inFrames], [0, intensity], {
		extrapolateLeft: 'clamp',
		extrapolateRight: 'clamp',
	});

	const maskId = `spot-${cueId.replace(/[^a-zA-Z0-9]/g, '')}`;
	const pad = 14;

	return (
		<AbsoluteFill style={{pointerEvents: 'none'}}>
			<svg width={1920} height={1080} style={{position: 'absolute', inset: 0}}>
				<defs>
					<mask id={maskId}>
						<rect x={0} y={0} width={1920} height={1080} fill="white" />
						{box ? (
							<rect
								x={box.x - pad}
								y={box.y - pad}
								width={box.width + pad * 2}
								height={box.height + pad * 2}
								rx={12}
								fill="black"
							/>
						) : null}
					</mask>
				</defs>
				<rect
					x={0}
					y={0}
					width={1920}
					height={1080}
					fill="#06080B"
					opacity={opacity}
					mask={`url(#${maskId})`}
				/>
			</svg>
		</AbsoluteFill>
	);
};
