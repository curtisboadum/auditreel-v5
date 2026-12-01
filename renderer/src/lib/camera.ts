// @status: green — DOM-rect to screen-space projection and camera transform
// @issues: none
// @todo: none
//
// SOP Step 31: "Do not estimate highlight positions manually when DOM data exists."
// Every highlight position in this renderer is derived here, from a rect measured in
// the same instant as the pixels underneath it. Nothing downstream is allowed to
// nudge a box by hand — if a circle lands wrong, the bug is in this file or in the
// capture, and both are testable.
//
// Coordinate chain:
//   CSS px (DOM rect, viewport-relative)
//     -> capture px      : * device_scale_factor, minus masked browser chrome
//     -> canvas px       : contain-fit of the capture frame into 1920x1080
//     -> screen px       : camera zoom about a focal point

export type Rect = {x: number; y: number; width: number; height: number};

export type CaptureSpace = {
	/** Viewport in CSS px, as recorded at capture time. */
	viewport: {width: number; height: number};
	deviceScaleFactor: number;
	/**
	 * Rows of browser chrome (tab strip, omnibox, bookmark bar, debugging infobar)
	 * cropped from the top of every frame, in CSS px. Capture and render must agree
	 * on this number or every box shifts vertically by exactly this amount.
	 */
	maskedChromeCssPx: number;
};

export type Canvas = {width: number; height: number};

export type CameraState = {
	/** 1.0 = no zoom. Clamped by the schema to 1.6. */
	zoom: number;
	/** Focal point in canvas space. Undefined focuses the canvas centre. */
	focus?: {x: number; y: number};
};

export const CANVAS: Canvas = {width: 1920, height: 1080};

/**
 * How the capture frame is laid into the canvas: contain-fit, centred.
 * Returned separately so tests can assert the fit independently of the camera.
 */
export const fitCaptureToCanvas = (space: CaptureSpace, canvas: Canvas = CANVAS) => {
	const srcW = space.viewport.width * space.deviceScaleFactor;
	const srcH =
		(space.viewport.height - space.maskedChromeCssPx) * space.deviceScaleFactor;
	const scale = Math.min(canvas.width / srcW, canvas.height / srcH);
	return {
		scale,
		offsetX: (canvas.width - srcW * scale) / 2,
		offsetY: (canvas.height - srcH * scale) / 2,
		srcW,
		srcH,
	};
};

/** CSS-px DOM rect -> canvas-space rect, before any camera movement. */
export const rectToCanvas = (
	rect: Rect,
	space: CaptureSpace,
	canvas: Canvas = CANVAS,
): Rect => {
	const fit = fitCaptureToCanvas(space, canvas);
	const dpr = space.deviceScaleFactor;
	const capturedX = rect.x * dpr;
	const capturedY = (rect.y - space.maskedChromeCssPx) * dpr;
	return {
		x: capturedX * fit.scale + fit.offsetX,
		y: capturedY * fit.scale + fit.offsetY,
		width: rect.width * dpr * fit.scale,
		height: rect.height * dpr * fit.scale,
	};
};

/** Canvas-space -> screen-space under the current camera. */
export const applyCamera = (
	rect: Rect,
	camera: CameraState,
	canvas: Canvas = CANVAS,
): Rect => {
	const focus = camera.focus ?? {x: canvas.width / 2, y: canvas.height / 2};
	const cx = canvas.width / 2;
	const cy = canvas.height / 2;
	const z = camera.zoom;
	return {
		x: (rect.x - focus.x) * z + cx,
		y: (rect.y - focus.y) * z + cy,
		width: rect.width * z,
		height: rect.height * z,
	};
};

/**
 * The CSS transform that puts the capture frame on screen for a given camera.
 * Kept in lockstep with applyCamera: if these two disagree, highlights drift away
 * from the pixels they describe, which is the exact failure this module exists to
 * prevent. The contract is asserted in the camera tests.
 */
export const cameraTransform = (camera: CameraState, canvas: Canvas = CANVAS): string => {
	const focus = camera.focus ?? {x: canvas.width / 2, y: canvas.height / 2};
	const cx = canvas.width / 2;
	const cy = canvas.height / 2;
	const tx = cx - focus.x * camera.zoom;
	const ty = cy - focus.y * camera.zoom;
	return `translate(${tx}px, ${ty}px) scale(${camera.zoom})`;
};

export const projectRect = (
	rect: Rect,
	space: CaptureSpace,
	camera: CameraState,
	canvas: Canvas = CANVAS,
): Rect => applyCamera(rectToCanvas(rect, space, canvas), camera, canvas);

/**
 * A camera that frames the given canvas-space rect at the requested zoom, as closely
 * as the footage allows.
 *
 * The pan is clamped so the frame always covers the canvas. The evidence this reel is
 * built on sits at the edges — a website row 72px in from the left of a Maps panel,
 * an action row near the bottom — and centring those literally walks the frame off its
 * own picture, filling the gap with background. On screen that reads as a broken
 * render, on the one shot the whole reel is about. Getting as close as the slack
 * allows is the right trade: assertBoxOnScreen still proves the box is visible, and a
 * highlight slightly off-centre is a highlight, while a black bar is a defect.
 */
export const focusOn = (canvasRect: Rect, zoom: number, canvas: Canvas = CANVAS): CameraState => {
	// Half the visible extent in canvas units. At zoom 1 this is the full half-canvas,
	// so the only focus that fills the frame is the centre — and the clamp says so.
	const halfW = canvas.width / (2 * zoom);
	const halfH = canvas.height / (2 * zoom);
	const clamp = (value: number, half: number, extent: number) =>
		Math.min(Math.max(value, half), extent - half);

	return {
		zoom,
		focus: {
			x: clamp(canvasRect.x + canvasRect.width / 2, halfW, canvas.width),
			y: clamp(canvasRect.y + canvasRect.height / 2, halfH, canvas.height),
		},
	};
};

export class BoxOffScreenError extends Error {}

/**
 * SOP Step 31: "Validate that each box still surrounds the evidence after scaling
 * and camera movement." Throwing is deliberate — a highlight that has slid off its
 * evidence is a false claim pointing at nothing, and shipping that is worse than
 * failing the render.
 */
export const assertBoxOnScreen = (
	screenRect: Rect,
	label: string,
	canvas: Canvas = CANVAS,
	marginPx = 0,
): void => {
	const {x, y, width, height} = screenRect;
	const offLeft = x < marginPx;
	const offTop = y < marginPx;
	const offRight = x + width > canvas.width - marginPx;
	const offBottom = y + height > canvas.height - marginPx;
	if (offLeft || offTop || offRight || offBottom) {
		throw new BoxOffScreenError(
			`focus box ${label} is outside the frame after camera transform: ` +
				`[${x.toFixed(1)}, ${y.toFixed(1)}, ${width.toFixed(1)}x${height.toFixed(1)}] ` +
				`against ${canvas.width}x${canvas.height}`,
		);
	}
};
