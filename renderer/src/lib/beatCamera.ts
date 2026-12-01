// @status: green — the one definition of "where the camera is on this frame"
// @issues: none
// @todo: none
//
// Stage transforms the footage with this. The overlay layer projects highlight boxes
// with this. They must be the same function or a circle drifts off the button it is
// circling — which is the failure mode SOP Step 31 and the whole focus-box chain exist
// to prevent. Do not inline either calculation at a call site.

import {focusOn, rectToCanvas, type CameraState, type CaptureSpace, type Rect} from './camera.ts';
import {MOTION} from './theme.ts';

/** Cubic ease-out across the beat: a hand moving, not a keyframe snapping. */
export const easeBeat = (frameInBeat: number, durationInFrames: number): number => {
	if (durationInFrames <= 0) return 1;
	const t = Math.min(1, Math.max(0, frameInBeat / durationInFrames));
	return 1 - Math.pow(1 - t, 3);
};

/**
 * Slow breathing applied to held stills only. Recorded footage already moves; adding
 * drift on top of real motion reads as a wobble.
 */
export const idleDrift = (frameInBeat: number, fps: number): number => {
	const t = frameInBeat / fps;
	const phase = (t / MOTION.idleDriftPeriodS) * Math.PI * 2;
	return 1 + (Math.sin(phase) * 0.5 + 0.5) * MOTION.idleDriftScale;
};

export type BeatCameraInput = {
	fromScale: number;
	toScale: number;
	targetBox: Rect | null;
	space: CaptureSpace;
	/** Stills breathe; recordings do not. */
	applyIdleDrift: boolean;
};

export const beatCameraState = (
	input: BeatCameraInput,
	frameInBeat: number,
	durationInFrames: number,
	fps: number,
): CameraState => {
	const eased = easeBeat(frameInBeat, durationInFrames);
	const base = input.fromScale + (input.toScale - input.fromScale) * eased;
	const zoom = input.applyIdleDrift ? base * idleDrift(frameInBeat, fps) : base;

	if (!input.targetBox || zoom <= 1.001) return {zoom};
	return focusOn(rectToCanvas(input.targetBox, input.space), zoom);
};
