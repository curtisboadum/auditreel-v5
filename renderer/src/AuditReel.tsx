// @status: green — the reel
// @issues: none
// @todo: none
//
// Everything on screen and in the mix comes from the manifest. There are no literals
// here describing a business, a number, or a claim, which is what makes "every frame
// traces to captured evidence" a structural property rather than a promise.

import React from 'react';
import {AbsoluteFill, Audio, Sequence, staticFile, useVideoConfig} from 'remotion';

import {BeatLayer} from './components/BeatLayer.tsx';
import {Captions} from './components/Captions.tsx';
import {CtaCard, SummaryCard} from './components/CtaCard.tsx';
import {SplitCompare, type CompareRow} from './components/SplitCompare.tsx';
import {resetAttentionRegistry} from './lib/attentionGuard.ts';
import type {AuditReelVideoManifestV5} from './lib/manifest.types.ts';
import {COLOR} from './lib/theme.ts';

const dbToLinear = (db: number): number => Math.pow(10, db / 20);

/** Beats whose visual is a composed card rather than captured pixels. */
const Composed: React.FC<{
	ref_: string;
	manifest: AuditReelVideoManifestV5;
	compareRows: CompareRow[];
}> = ({ref_, manifest, compareRows}) => {
	if (ref_ === 'cta') {
		return <CtaCard lines={manifest.cta.lines} url={manifest.cta.url} />;
	}
	if (ref_ === 'summary') {
		return (
			<SummaryCard
				businessName={manifest.business.name}
				findings={manifest.issues.map((i) => i.customer_impact)}
			/>
		);
	}
	if (ref_ === 'split_compare') {
		return (
			<SplitCompare
				cueId="split-compare"
				leftTitle={manifest.competitor.name}
				leftSubtitle={`Organic position ${manifest.competitor.organic_position}`}
				rightTitle={manifest.business.name}
				rightSubtitle="Your profile"
				rows={compareRows}
				sourceNote={`Captured ${new Date(manifest.capture.captured_at)
					.toISOString()
					.slice(0, 10)} from ${manifest.capture.egress.region}`}
			/>
		);
	}
	return <AbsoluteFill style={{backgroundColor: COLOR.bg}} />;
};

export const AuditReel: React.FC<{
	manifest: AuditReelVideoManifestV5 | null;
	compareRows?: CompareRow[];
	maskedChromeCssPx?: number;
}> = ({manifest, compareRows = [], maskedChromeCssPx = 0}) => {
	const {fps} = useVideoConfig();

	// Only reachable in the Studio before props are supplied. A render always has a
	// manifest, because scripts/render.ts refuses to start without a valid one.
	if (!manifest) {
		return (
			<AbsoluteFill
				style={{
					backgroundColor: COLOR.bg,
					color: COLOR.inkDim,
					alignItems: 'center',
					justifyContent: 'center',
					fontSize: 32,
				}}
			>
				No manifest supplied. Render via scripts/render.ts.
			</AbsoluteFill>
		);
	}

	// A registry left over from a previous render would report conflicts that are not
	// in this reel, and hide ones that are.
	resetAttentionRegistry();

	const cuesOf = (sentenceIds: string[]) =>
		manifest.cues.filter((c) => sentenceIds.includes(c.sentence_id));

	return (
		<AbsoluteFill style={{backgroundColor: COLOR.bg}}>
			{manifest.beats.map((beat) => {
				const from = Math.round(beat.start * fps);
				const durationInFrames = Math.max(1, Math.round((beat.end - beat.start) * fps));
				return (
					<Sequence
						key={`${beat.beat}-${beat.start}`}
						from={from}
						durationInFrames={durationInFrames}
						layout="none"
					>
						{beat.source.kind === 'composed' ? (
							<Composed ref_={beat.source.ref} manifest={manifest} compareRows={compareRows} />
						) : (
							<BeatLayer
								beat={beat}
								cues={cuesOf(beat.sentence_ids)}
								manifest={manifest}
								maskedChromeCssPx={maskedChromeCssPx}
							/>
						)}
					</Sequence>
				);
			})}

			<Captions events={manifest.captions} />

			<Audio src={staticFile(manifest.audio.voice_master)} />

			{manifest.audio.bed ? (
				<Audio
					src={staticFile(manifest.audio.bed.path)}
					volume={dbToLinear(manifest.audio.bed.gain_db)}
					loop
				/>
			) : null}

			{manifest.audio.sfx.map((s) => (
				<Sequence key={`${s.kind}-${s.at}`} from={Math.round(s.at * fps)} layout="none">
					<Audio src={staticFile(s.path)} volume={dbToLinear(s.gain_db)} />
				</Sequence>
			))}
		</AbsoluteFill>
	);
};
