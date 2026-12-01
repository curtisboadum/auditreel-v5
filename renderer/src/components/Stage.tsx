// @status: green — the frame under everything: real footage or a real screenshot
// @issues: none
// @todo: none
//
// Every pixel of evidence in the reel passes through here. Two source kinds only:
// a real recording (OffthreadVideo, frame-accurate) or a real screenshot. There is no
// third kind that draws a fake browser, because a reconstructed result page is a
// fabricated record — the one thing this reel exists not to be.

import React from 'react';
import {AbsoluteFill, Img, OffthreadVideo, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';

import {beatCameraState, type BeatCameraInput} from '../lib/beatCamera.ts';
import {cameraTransform} from '../lib/camera.ts';
import {COLOR} from '../lib/theme.ts';

export type StageSource =
	| {kind: 'recording'; src: string; rawStart: number}
	| {kind: 'plate'; src: string};

export const Stage: React.FC<{
	source: StageSource;
	camera: Omit<BeatCameraInput, 'applyIdleDrift'>;
	beatDurationInFrames: number;
}> = ({source, camera, beatDurationInFrames}) => {
	const frame = useCurrentFrame();
	const {fps} = useVideoConfig();

	const state = beatCameraState(
		{...camera, applyIdleDrift: source.kind === 'plate'},
		frame,
		beatDurationInFrames,
		fps,
	);

	return (
		<AbsoluteFill style={{backgroundColor: COLOR.bg, overflow: 'hidden'}}>
			<AbsoluteFill
				style={{
					transform: cameraTransform(state),
					transformOrigin: '0 0',
				}}
			>
				{source.kind === 'recording' ? (
					<OffthreadVideo
						src={staticFile(source.src)}
						startFrom={Math.round(source.rawStart * fps)}
						style={{width: '100%', height: '100%', objectFit: 'contain'}}
						// The recording carries whatever the machine was playing; narration is
						// the only voice in this reel.
						muted
					/>
				) : (
					<Img
						src={staticFile(source.src)}
						style={{width: '100%', height: '100%', objectFit: 'contain'}}
					/>
				)}
			</AbsoluteFill>
		</AbsoluteFill>
	);
};
