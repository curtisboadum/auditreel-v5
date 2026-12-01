// @status: green — Node-side render entry: validate, lint, bundle, encode
// @issues: none
// @todo: none
//
// Order matters. Schema, then invariant lint, then bundle, then encode. Each stage is
// cheaper than the one after it, so the failures that are easiest to cause are also the
// ones caught fastest — and nothing renders from a manifest that has not passed both.
//
//   node scripts/render.ts <manifest.json> <out.mp4> [--chrome-mask <cssPx>]

import {bundle} from '@remotion/bundler';
import {renderMedia, selectComposition} from '@remotion/renderer';
import {dirname, resolve} from 'node:path';

import {assertManifestClean} from '../src/lib/manifestLint.ts';
import {loadManifest} from '../src/lib/validateManifest.ts';

const argv = process.argv.slice(2);
const [manifestArg, outArg] = argv.filter((a) => !a.startsWith('--'));

if (!manifestArg || !outArg) {
	console.error('usage: render.ts <manifest.json> <out.mp4> [--chrome-mask <cssPx>]');
	process.exit(2);
}

const maskFlag = argv.indexOf('--chrome-mask');
const maskedChromeCssPx = maskFlag === -1 ? 0 : Number(argv[maskFlag + 1]);

const manifestPath = resolve(manifestArg);
const outPath = resolve(outArg);
const runDir = dirname(manifestPath);

const manifest = loadManifest(manifestPath);
assertManifestClean(manifest, {manifestPath, maskedChromeCssPx});
console.log(
	`manifest ok: ${manifest.run} — ${manifest.beats.length} beats, ` +
		`${manifest.cues.length} cues, ${manifest.output.duration_s.toFixed(2)}s`,
);

const compareRows = manifest.comparison.rows.map((row) => ({
	label: row.label,
	left: row.left,
	right: row.right,
	rightIsWeaker: row.right_is_weaker,
	countUp: row.count_up,
}));

const inputProps = {manifest, compareRows, maskedChromeCssPx};

const serveUrl = await bundle({
	entryPoint: resolve(import.meta.dirname, '../src/index.ts'),
	// The run directory IS the public directory, so staticFile('screenshots/x.png')
	// resolves inside the run being rendered and nowhere else.
	publicDir: runDir,
	onProgress: (p) => {
		if (p % 25 === 0) console.log(`bundling ${p}%`);
	},
});

const composition = await selectComposition({serveUrl, id: 'AuditReel', inputProps});

let lastLogged = -1;
await renderMedia({
	composition,
	serveUrl,
	codec: 'h264',
	outputLocation: outPath,
	inputProps,
	crf: 18,
	audioCodec: 'aac',
	onProgress: ({progress}) => {
		const pct = Math.floor(progress * 100);
		if (pct >= lastLogged + 10) {
			lastLogged = pct;
			console.log(`rendering ${pct}%`);
		}
	},
});

console.log(`wrote ${outPath}`);
