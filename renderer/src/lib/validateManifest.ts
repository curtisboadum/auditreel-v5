// @status: green — canonical manifest validation, TypeScript side
// @issues: none
// @todo: none
//
// This loads ../../schema/video-manifest.v5.json — the exact file the Python lane
// validates against (auditreel/manifest_schema.py). There is no generated mirror and
// no hand-written Zod restatement, because a second copy is a second thing to drift.
// The cross-language contract test asserts both validators agree.

// The schema is draft 2020-12, so it needs Ajv's 2020 build; the default export
// only understands draft-07 and fails with an unresolved $schema ref.
import Ajv2020 from 'ajv/dist/2020.js';
import type {ErrorObject, ValidateFunction} from 'ajv';
import addFormats from 'ajv-formats';
import {readFileSync} from 'node:fs';
import {dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

import type {AuditReelVideoManifestV5} from './manifest.types.ts';

const here = dirname(fileURLToPath(import.meta.url));
export const SCHEMA_PATH = resolve(here, '../../../schema/video-manifest.v5.json');

let cached: ValidateFunction | null = null;

const compile = (): ValidateFunction => {
	if (cached) return cached;
	const schema = JSON.parse(readFileSync(SCHEMA_PATH, 'utf8'));
	const ajv = new Ajv2020({allErrors: true, strict: false});
	addFormats(ajv);
	cached = ajv.compile(schema);
	return cached;
};

const format = (errors: ErrorObject[] | null | undefined): string[] =>
	(errors ?? []).map((e) => {
		const where = e.instancePath || '<root>';
		return `schema: ${where.replace(/^\//, '')}: ${e.message ?? 'invalid'}`;
	});

export type ValidationResult = {
	ok: boolean;
	errors: string[];
};

/** Schema-only validation. Mirrors `validate(..., invariants=False)` in Python. */
export const validateManifest = (input: unknown): ValidationResult => {
	const validate = compile();
	const ok = validate(input) as boolean;
	return {ok, errors: ok ? [] : format(validate.errors)};
};

/**
 * Validate and narrow. Throws rather than rendering something unverified — a render
 * that proceeds on a bad manifest is how a wrong claim reaches a prospect.
 */
export const parseManifest = (input: unknown): AuditReelVideoManifestV5 => {
	const {ok, errors} = validateManifest(input);
	if (!ok) {
		throw new Error(
			`Manifest failed v5 schema (${errors.length} violation(s)):\n  - ${errors.join('\n  - ')}`,
		);
	}
	return input as AuditReelVideoManifestV5;
};

export const loadManifest = (path: string): AuditReelVideoManifestV5 =>
	parseManifest(JSON.parse(readFileSync(path, 'utf8')));
