// @status: green — runtime one-attention-device invariant
// @issues: none
// @todo: none
//
// SOP Step 32: "Only one attention device may be active at a time." Prose rules get
// skipped at 2am; this one throws. Every attention component registers itself for the
// frame it is drawing, and a second, different device on the same frame is a hard error.
//
// This is the runtime backstop behind the pre-render lint (manifestLint.ts). The lint
// reads the manifest and catches static overlaps cheaply; this catches anything that
// only becomes true once components decide, per frame, whether they are visible.

export type AttentionDevice =
	| 'spotlight'
	| 'marker_circle'
	| 'underline'
	| 'rank_label'
	| 'callout'
	| 'split_compare'
	| 'count_up';

type Registration = {device: AttentionDevice; id: string};

const byFrame = new Map<number, Registration>();

export class AttentionConflictError extends Error {}

/**
 * Registering the same id twice for a frame is a no-op, so React re-renders and
 * StrictMode double-invocation stay safe. A *different* device is the real conflict.
 */
export const registerAttentionDevice = (
	frame: number,
	device: AttentionDevice,
	id: string,
): void => {
	const existing = byFrame.get(frame);
	if (!existing) {
		byFrame.set(frame, {device, id});
		return;
	}
	if (existing.id === id) return;
	throw new AttentionConflictError(
		`two attention devices are live on frame ${frame}: ` +
			`${existing.device} (${existing.id}) and ${device} (${id}). ` +
			'SOP Step 32 permits exactly one.',
	);
};

/** Test and render-entry helper; a stale registry would leak conflicts across runs. */
export const resetAttentionRegistry = (): void => {
	byFrame.clear();
};

export const attentionDeviceOnFrame = (frame: number): Registration | undefined =>
	byFrame.get(frame);
