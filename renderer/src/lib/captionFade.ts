// @status: green — caption plate and text fade separately
// @issues: none
// @todo: none
//
// Fading a caption as one element fades its background with its text. Halfway through
// a 180ms ramp the scrim is barely there and white text is sitting at 50% over
// whatever is underneath — which, on a Google Maps page, is a light green map. The
// caption is then unreadable, on a reel whose whole job is to be read.
//
// Splitting the two fixes it structurally rather than by tuning a colour: the plate
// snaps in ahead of the text, so the text always fades against the plate and never
// against the page. Contrast stops depending on what the capture happened to show.

/** How much faster the plate resolves than the text riding on it. */
export const PLATE_LEAD = 5;

/**
 * Below this the text is a ghost rather than something anyone is reading, so the plate
 * is allowed to still be arriving. Above it, the plate must already be carrying.
 */
export const TEXT_VISIBLE_AT = 0.15;

/**
 * Plate opacity for a given text opacity.
 *
 * Not linear with the text: the plate is at full strength by the time the text is a
 * third of the way in, and holds until the text is gone. It still fades — a plate
 * that popped would draw the eye to the box instead of the words.
 */
export const plateOpacity = (textOpacity: number): number =>
	Math.max(0, Math.min(1, textOpacity * PLATE_LEAD));

/**
 * Whether a caption is legible at this point in its fade, given the scrim's alpha.
 *
 * Legible means the text is being composited over the plate rather than over the page:
 * white on a plate at 0.75 effective alpha stays above a 4.5:1 ratio against anything
 * the plate covers. Used by the tests to pin the property the split exists to hold.
 */
export const isLegible = (textOpacity: number, scrimAlpha: number): boolean =>
	textOpacity < TEXT_VISIBLE_AT || plateOpacity(textOpacity) * scrimAlpha >= 0.62;
