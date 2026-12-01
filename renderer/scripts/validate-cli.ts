// @status: green — schema-only validation CLI, used by the cross-language contract test
// @issues: none
// @todo: none
//
// Prints one JSON verdict per input path so the Python contract test can compare
// TypeScript's accept/reject decisions against its own, file for file.
//
//   node renderer/scripts/validate-cli.ts a.json b.json

import {readFileSync} from 'node:fs';

import {validateManifest} from '../src/lib/validateManifest.ts';

const paths = process.argv.slice(2);
if (paths.length === 0) {
	console.error('usage: validate-cli.ts <manifest.json> [...]');
	process.exit(2);
}

const verdicts = paths.map((path) => {
	try {
		const parsed = JSON.parse(readFileSync(path, 'utf8'));
		const {ok, errors} = validateManifest(parsed);
		return {path, ok, errors};
	} catch (err) {
		return {path, ok: false, errors: [`unreadable: ${(err as Error).message}`]};
	}
});

console.log(JSON.stringify(verdicts, null, 2));
