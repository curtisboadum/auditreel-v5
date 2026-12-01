// @status: green — brand tokens and motion constants
// @issues: none
// @todo: none
//
// Values mirror config/settings.yaml `brand`. Dark editorial, muted teal, warm gold
// for the "them" side of a comparison. Deliberately not red-vs-green: SOP Step 40 asks
// for a professional audit, not public shaming, and an owner who feels attacked stops
// watching before the CTA.

export const COLOR = {
	bg: '#0E1116',
	bgAlt: '#151A21',
	ink: '#F4F6F8',
	inkDim: '#9AA7B4',
	accent: '#37D0A6',
	accentWarm: '#E7B75F',
	// Strong enough that white text clears 4.5:1 over the brightest page a capture can
	// show. 0.72 was tuned against a dark screenshot and washed out over a Maps page.
	scrim: 'rgba(6, 8, 11, 0.86)',
	hairline: 'rgba(244, 246, 248, 0.10)',
} as const;

// SF Pro on macOS. No webfont fetch: a render that depends on the network is a render
// that produces different frames on a bad day.
export const FONT = {
	sans: '-apple-system, BlinkMacSystemFont, "SF Pro Display", "Helvetica Neue", Arial, sans-serif',
	mono: '"SF Mono", ui-monospace, Menlo, monospace',
} as const;

export const TYPE = {
	caption: {size: 42, weight: 600, tracking: -0.4, lineHeight: 1.28},
	badge: {size: 24, weight: 600, tracking: 0.2},
	rank: {size: 64, weight: 700, tracking: -1},
	stat: {size: 132, weight: 700, tracking: -3},
	statLabel: {size: 26, weight: 600, tracking: 1.4},
	cardTitle: {size: 52, weight: 700, tracking: -1},
	cardLine: {size: 34, weight: 500, tracking: -0.2},
	url: {size: 58, weight: 700, tracking: -0.6},
} as const;

/** SOP Step 32 timings. Callouts animate in over 150-300ms; nothing snaps, nothing bounces. */
export const MOTION = {
	deviceInMs: 260,
	deviceOutMs: 200,
	dimInMs: 220,
	captionInMs: 180,
	/** Continuous drift applied to held frames so a static plate never looks frozen. */
	idleDriftScale: 0.012,
	idleDriftPeriodS: 14,
} as const;

export const SAFE = {
	marginX: 96,
	marginBottom: 84,
	marginTop: 72,
	captionMaxWidth: 1360,
} as const;

/** Spring shared by every camera move, so the whole reel moves with one hand. */
export const CAMERA_SPRING = {
	damping: 200,
	mass: 1.1,
	stiffness: 62,
} as const;
