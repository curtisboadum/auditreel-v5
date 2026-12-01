// @status: green — one beat: its footage, its camera, its single attention device
// @issues: none
// @todo: none
//
// Overlays are projected through the SAME camera state the Stage uses on that frame
// (lib/beatCamera.ts), so a highlight cannot slide off the pixels it describes. The
// projection is asserted per frame inside each device component; a drift throws rather
// than shipping a circle around empty space.

import React from 'react';
import {AbsoluteFill, Sequence, useCurrentFrame, useVideoConfig} from 'remotion';

import {applyCamera, rectToCanvas, type CaptureSpace, type Rect} from '../lib/camera.ts';
import {beatCameraState} from '../lib/beatCamera.ts';
import type {AuditReelVideoManifestV5} from '../lib/manifest.types.ts';
import {Callout, RankLabel, Underline} from './Labels.tsx';
import {MarkerCircle} from './MarkerCircle.tsx';
import {Spotlight} from './Spotlight.tsx';
import {Stage} from './Stage.tsx';

type Beat = AuditReelVideoManifestV5['beats'][number];
type Cue = AuditReelVideoManifestV5['cues'][number];

const boxOf = (cue: Cue): Rect | null =>
	cue.focus_box
		? {x: cue.focus_box.x, y: cue.focus_box.y, width: cue.focus_box.width, height: cue.focus_box.height}
		: null;

/** Renders exactly one attention device, already projected into screen space. */
const Device: React.FC<{cue: Cue; screenBox: Rect | null; absoluteFrame: number}> = ({
	cue,
	screenBox,
	absoluteFrame,
}) => {
	const id = `${cue.sentence_id}-${cue.attention_device}`;

	switch (cue.attention_device) {
		case 'spotlight':
			return (
				<Spotlight
					box={screenBox}
					cueId={id}
					absoluteFrame={absoluteFrame}
					animateInMs={cue.animate_in_ms}
				/>
			);
		case 'marker_circle':
			return screenBox ? (
				<MarkerCircle
					box={screenBox}
					cueId={id}
					absoluteFrame={absoluteFrame}
					label={cue.display_label}
					animateInMs={cue.animate_in_ms}
				/>
			) : null;
		case 'rank_label':
			return screenBox ? (
				<RankLabel
					box={screenBox}
					cueId={id}
					absoluteFrame={absoluteFrame}
					text={cue.display_label}
				/>
			) : null;
		case 'underline':
			return screenBox ? (
				<Underline
					box={screenBox}
					cueId={id}
					absoluteFrame={absoluteFrame}
					animateInMs={cue.animate_in_ms}
				/>
			) : null;
		case 'callout':
			return (
				<Callout
					box={screenBox}
					cueId={id}
					absoluteFrame={absoluteFrame}
					text={cue.display_label}
				/>
			);
		default:
			// split_compare and count_up are whole-frame beats, composed upstream rather
			// than layered over footage.
			return null;
	}
};

const CueOverlay: React.FC<{
	cue: Cue;
	beat: Beat;
	space: CaptureSpace;
	targetBox: Rect | null;
	beatDurationInFrames: number;
	beatStartFrame: number;
}> = ({cue, beat, space, targetBox, beatDurationInFrames, beatStartFrame}) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();

	// The cue sits inside a Sequence, so `frame` is cue-relative; the camera needs the
	// beat-relative frame to match what Stage is doing underneath.
	const cueStartFrame = Math.round(cue.cue_start * fps);
	const frameInBeat = cueStartFrame - beatStartFrame + frame;

	const camera = beatCameraState(
		{
			fromScale: beat.camera?.from_scale ?? 1,
			toScale: beat.camera?.to_scale ?? 1,
			targetBox,
			space,
			applyIdleDrift: beat.source.kind === 'plate',
		},
		frameInBeat,
		beatDurationInFrames,
		fps,
	);

	const raw = boxOf(cue);
	const screenBox = raw ? applyCamera(rectToCanvas(raw, space), camera) : null;

	return (
		<Device cue={cue} screenBox={screenBox} absoluteFrame={cueStartFrame + frame} />
	);
};

export const BeatLayer: React.FC<{
	beat: Beat;
	cues: Cue[];
	manifest: AuditReelVideoManifestV5;
	maskedChromeCssPx: number;
}> = ({beat, cues, manifest, maskedChromeCssPx}) => {
	const {fps} = useVideoConfig();

	const space: CaptureSpace = {
		viewport: manifest.capture.viewport,
		deviceScaleFactor: manifest.capture.device_scale_factor,
		maskedChromeCssPx,
	};

	const beatStartFrame = Math.round(beat.start * fps);
	const beatDurationInFrames = Math.max(1, Math.round((beat.end - beat.start) * fps));

	// The camera frames the beat's declared target, resolved from whichever cue carries
	// that evidence id. Never the box we happen to be drawing.
	const targetBox =
		beat.camera?.target_box_id
			? boxOf(manifest.cues.find((c) => c.evidence_id === beat.camera!.target_box_id) ?? ({} as Cue))
			: null;

	const shot = manifest.media.screenshots.find((s) => s.id === beat.source.ref);
	const source =
		beat.source.kind === 'recording'
			? ({kind: 'recording', src: beat.source.ref, rawStart: beat.source.raw_start ?? 0} as const)
			: ({kind: 'plate', src: shot?.path ?? beat.source.ref} as const);

	return (
		<AbsoluteFill>
			<Stage
				source={source}
				camera={{
					fromScale: beat.camera?.from_scale ?? 1,
					toScale: beat.camera?.to_scale ?? 1,
					targetBox,
					space,
				}}
				beatDurationInFrames={beatDurationInFrames}
			/>

			{cues.map((cue) => (
				<Sequence
					key={`${cue.sentence_id}-${cue.attention_device}-${cue.cue_start}`}
					from={Math.round(cue.cue_start * fps) - beatStartFrame}
					durationInFrames={Math.max(1, Math.round((cue.cue_end - cue.cue_start) * fps))}
					layout="none"
				>
					<CueOverlay
						cue={cue}
						beat={beat}
						space={space}
						targetBox={targetBox}
						beatDurationInFrames={beatDurationInFrames}
						beatStartFrame={beatStartFrame}
					/>
				</Sequence>
			))}
		</AbsoluteFill>
	);
};
