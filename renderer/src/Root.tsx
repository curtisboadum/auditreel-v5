// @status: green — composition registration
// @issues: none
// @todo: none
//
// This module is bundled for the browser, so it must not touch the filesystem. The
// manifest arrives as input props from scripts/render.ts, which validates and lints it
// Node-side BEFORE bundling — a bad manifest then fails in milliseconds rather than
// after a bundle and an encode.

import React from 'react';
import {Composition} from 'remotion';

import {AuditReel} from './AuditReel.tsx';
import type {CompareRow} from './components/SplitCompare.tsx';
import type {AuditReelVideoManifestV5} from './lib/manifest.types.ts';

export type ReelProps = {
	manifest: AuditReelVideoManifestV5 | null;
	compareRows: CompareRow[];
	maskedChromeCssPx: number;
};

export const RemotionRoot: React.FC = () => (
	<Composition
		id="AuditReel"
		component={AuditReel}
		// Placeholders; the real values come from calculateMetadata once props arrive.
		durationInFrames={300}
		fps={30}
		width={1920}
		height={1080}
		defaultProps={
			{manifest: null, compareRows: [], maskedChromeCssPx: 0} satisfies ReelProps
		}
		calculateMetadata={({props}) => {
			const m = (props as ReelProps).manifest;
			if (!m) return {};
			return {
				durationInFrames: Math.round(m.output.duration_s * m.output.fps),
				fps: m.output.fps,
				width: m.output.width,
				height: m.output.height,
			};
		}}
	/>
);
