// @status: green — caption track bound to real word timestamps
// @issues: none
// @todo: none
//
// SOP Step 33. Captions match the narration exactly, sit in short readable phrases,
// stay inside safe margins, and flip to the opposite third when the evidence they
// describe is where they would otherwise sit. The position is decided upstream in the
// manifest (and lint-checked) rather than guessed here, so the renderer only obeys.

import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';

import {plateOpacity} from '../lib/captionFade.ts';
import {COLOR, FONT, MOTION, SAFE, TYPE} from '../lib/theme.ts';

export type CaptionEvent = {
	sentence_id: string;
	text: string;
	start: number;
	end: number;
	position: 'lower_third' | 'upper_third';
};

export const Captions: React.FC<{events: CaptionEvent[]}> = ({events}) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();
	const t = frame / fps;

	const active = events.find((e) => t >= e.start && t < e.end);
	if (!active) return null;

	const inFrames = Math.max(1, Math.round((MOTION.captionInMs / 1000) * fps));
	const sinceStart = frame - active.start * fps;
	const appear = interpolate(sinceStart, [0, inFrames], [0, 1], {
		extrapolateLeft: 'clamp',
		extrapolateRight: 'clamp',
	});

	// Fade the last beats of a caption so the cut to the next one is not a blink.
	const untilEnd = active.end * fps - frame;
	const leave = interpolate(untilEnd, [0, inFrames], [0, 1], {
		extrapolateLeft: 'clamp',
		extrapolateRight: 'clamp',
	});
	const opacity = Math.min(appear, leave);

	const vertical =
		active.position === 'lower_third'
			? {bottom: SAFE.marginBottom, top: undefined}
			: {top: SAFE.marginTop, bottom: undefined};

	return (
		<AbsoluteFill style={{pointerEvents: 'none'}}>
			<div
				style={{
					position: 'absolute',
					left: 0,
					right: 0,
					...vertical,
					display: 'flex',
					justifyContent: 'center',
					padding: `0 ${SAFE.marginX}px`,
				}}
			>
				<div
					style={{
						maxWidth: SAFE.captionMaxWidth,
						textAlign: 'center',
						fontFamily: FONT.sans,
						fontSize: TYPE.caption.size,
						fontWeight: TYPE.caption.weight,
						letterSpacing: TYPE.caption.tracking,
						lineHeight: TYPE.caption.lineHeight,
						color: COLOR.ink,
						// The plate resolves ahead of the text so the text always fades
						// against the plate, never against the page. Fading the two together
						// put white words at 50% over a light Maps page, which is not a
						// caption anyone can read.
						opacity: plateOpacity(opacity),
						transform: `translateY(${(1 - appear) * 10}px)`,
						padding: '18px 30px',
						borderRadius: 14,
						// A scrim rather than a hard plate: legible over a bright Google page
						// without hiding the page underneath it.
						backgroundColor: COLOR.scrim,
						backdropFilter: 'blur(6px)',
						textWrap: 'balance',
					}}
				>
					<span style={{opacity}}>{active.text}</span>
				</div>
			</div>
		</AbsoluteFill>
	);
};
