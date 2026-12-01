# @status: green, covered by tests/test_effects.py
# @issues: none
# @todo: none

"""Screen-Studio-style motion grammar, ported from openscreen (MIT).

Constants and curves are taken from the openscreen source, not guessed:

* zoom target scales      ZOOM_DEPTH_SCALES  (types.ts:403-409) depth 3 = 1.8, depth 4 = 2.2
* zoom spring             getZoomSpringConfig (motionSmoothing.ts:141-149) k=320 c=40 m=0.92
* cursor spring-damper    cursorPathSmoothing.ts:23,80-98  symplectic Euler @ 240 Hz
* cursor spring config    getCursorSpringConfig (motionSmoothing.ts:105-120) @0.5 -> k=340 c=58 m=1.0
* composite inset/shadow  compositeLayout.ts:95-116  margin 0.02, radius<=24, shadow rgba(0,0,0,.35)/24/(0,10)

The zoom transition is applied in ffmpeg as a time-varying crop, so the spring's
overshoot-free settle is approximated by a smootherstep over the spring's settle
time (same targets/timing, analytic and expressible as one crop expr). The cursor
path runs the real openscreen spring-damper.
"""

from __future__ import annotations

from dataclasses import dataclass

# --- ported openscreen constants -------------------------------------------

ZOOM_DEPTH_SCALES = {1: 1.25, 2: 1.5, 3: 1.8, 4: 2.2, 5: 3.5, 6: 5.0}  # types.ts:403
DEFAULT_ZOOM_DEPTH = 3
ZOOM_SPRING = {"stiffness": 320.0, "damping": 40.0, "mass": 0.92}       # motionSmoothing.ts:143
CURSOR_SPRING = {"stiffness": 340.0, "damping": 58.0, "mass": 1.0}      # @smoothing 0.5
CURSOR_STEP_S = 1.0 / 240.0                                             # cursorPathSmoothing.ts:23
DEFAULT_CURSOR_CLICK_BOUNCE = 2.5                                       # types.ts
COMPOSITE_MARGIN_FRACTION = 0.02                                        # compositeLayout.ts:95
COMPOSITE_MAX_BORDER_RADIUS = 24                                        # compositeLayout.ts:96
COMPOSITE_BORDER_RADIUS_MIN = 12
COMPOSITE_BORDER_RADIUS_FRACTION = 0.12                                 # compositeLayout.ts:109
COMPOSITE_SHADOW = {"color": (0, 0, 0, 90), "blur": 24, "dx": 0, "dy": 10}  # rgba(0,0,0,0.35)


# --- easing ----------------------------------------------------------------

def smootherstep(u: float) -> float:
    """Ken Perlin's smootherstep 6u^5-15u^4+10u^3, clamped to [0,1]."""
    u = 0.0 if u < 0 else 1.0 if u > 1 else u
    return ((6 * u - 15) * u + 10) * u * u * u


# --- keyframed zoom --------------------------------------------------------

@dataclass(frozen=True)
class ZoomSpec:
    """One zoom push per scene: in over in_dur, hold, out over out_dur, toward a
    focus point (fx, fy) expressed as fractions of the frame."""
    target: float
    in_start: float
    in_dur: float
    out_start: float
    out_dur: float
    focus_x: float = 0.5
    focus_y: float = 0.5

    @classmethod
    def for_scene(cls, duration, target=None, focus=(0.5, 0.5),
                  lead_in=1.0, ramp=0.7, tail=0.8):
        """A sensible in-hold-out push sized to a scene of ``duration`` seconds."""
        target = target or ZOOM_DEPTH_SCALES[DEFAULT_ZOOM_DEPTH]
        in_start = min(lead_in, max(0.0, duration * 0.15))
        out_dur = ramp
        out_start = max(in_start + ramp + 0.4, duration - tail - out_dur)
        return cls(target, in_start, ramp, out_start, out_dur, focus[0], focus[1])


def zoom_scale_at(spec: ZoomSpec, t: float) -> float:
    """The eased zoom scale at scene-local time ``t`` (mirrors the ffmpeg expr)."""
    if t <= spec.in_start:
        return 1.0
    if t < spec.in_start + spec.in_dur:
        return 1.0 + (spec.target - 1.0) * smootherstep((t - spec.in_start) / spec.in_dur)
    if t < spec.out_start:
        return spec.target
    if t < spec.out_start + spec.out_dur:
        return spec.target + (1.0 - spec.target) * smootherstep(
            (t - spec.out_start) / spec.out_dur)
    return 1.0


def _ss_expr(u: str) -> str:
    # smootherstep of a clamped sub-expression u -> ((6u-15)u+10)u^3
    c = f"clip({u},0,1)"
    return f"(((6*{c}-15)*{c}+10)*{c}*{c}*{c})"


def zoom_factor_expr(spec: ZoomSpec) -> str:
    """ffmpeg time expression for the zoom factor z(t), matching zoom_scale_at."""
    Z = spec.target
    IS, ID = spec.in_start, spec.in_dur
    OS, OD = spec.out_start, spec.out_dur
    ramp_in = f"(1+{Z - 1:.5f}*{_ss_expr(f'(t-{IS:.4f})/{ID:.4f}')})"
    ramp_out = f"({Z:.5f}+{1 - Z:.5f}*{_ss_expr(f'(t-{OS:.4f})/{OD:.4f}')})"
    return (
        f"if(lt(t,{IS:.4f}),1,"
        f"if(lt(t,{IS + ID:.4f}),{ramp_in},"
        f"if(lt(t,{OS:.4f}),{Z:.5f},"
        f"if(lt(t,{OS + OD:.4f}),{ramp_out},1))))"
    )


def zoom_crop_filter(spec: ZoomSpec, width: int, height: int) -> str:
    """A crop+scale chain that zooms toward the focus point over time."""
    z = zoom_factor_expr(spec)
    fx, fy = spec.focus_x, spec.focus_y
    cw = f"'iw/({z})'"
    ch = f"'ih/({z})'"
    cx = f"'(iw-iw/({z}))*{fx:.4f}'"
    cy = f"'(ih-ih/({z}))*{fy:.4f}'"
    return f"crop=w={cw}:h={ch}:x={cx}:y={cy},scale={width}:{height},setsar=1"


# --- cursor spring-damper (openscreen port) --------------------------------

def spring_smooth(targets, stiffness, damping, mass, step_s=CURSOR_STEP_S):
    """Symplectic Euler spring-damper over ``targets`` (cursorPathSmoothing.ts:80-98)."""
    if not targets:
        return []
    out = [targets[0]]
    x = targets[0]
    v = 0.0
    for i in range(1, len(targets)):
        accel = (-stiffness * (x - targets[i]) - damping * v) / mass
        v += accel * step_s
        x += v * step_s
        out.append(x)
    return out


def _interp(waypoints, t):
    """Linear interpolation of (t, value) waypoints, clamped at the ends."""
    if t <= waypoints[0][0]:
        return waypoints[0][1]
    if t >= waypoints[-1][0]:
        return waypoints[-1][1]
    for (t0, v0), (t1, v1) in zip(waypoints, waypoints[1:]):
        if t0 <= t <= t1:
            span = t1 - t0
            return v0 if span <= 0 else v0 + (v1 - v0) * (t - t0) / span
    return waypoints[-1][1]


def smoothed_cursor_path(waypoints_x, waypoints_y, duration, fps,
                         config=None):
    """Resample x/y waypoints to 240 Hz, spring-smooth (openscreen), and return
    per-output-frame (x, y) at ``fps`` over ``duration`` seconds."""
    config = config or CURSOR_SPRING
    n = max(2, int(round(duration / CURSOR_STEP_S)) + 1)
    grid = [i * CURSOR_STEP_S for i in range(n)]
    rx = [_interp(waypoints_x, t) for t in grid]
    ry = [_interp(waypoints_y, t) for t in grid]
    sx = spring_smooth(rx, config["stiffness"], config["damping"], config["mass"])
    sy = spring_smooth(ry, config["stiffness"], config["damping"], config["mass"])

    def sample(t):
        idx = min(n - 1, max(0, int(round(t / CURSOR_STEP_S))))
        return sx[idx], sy[idx]

    frames = int(round(duration * fps))
    return [sample(f / fps) for f in range(frames)]


# --- synthetic cursor telemetry --------------------------------------------

def synth_cursor_waypoints(focus, duration, enter=(0.66, 0.12)):
    """Waypoints for a synthetic cursor that enters, glides to the semantic
    focus by ~35% in, then idle-drifts nearby (a human hand, not a robot).

    Returns ``(waypoints_x, waypoints_y)`` as lists of ``(t, fraction)``.
    """
    fx, fy = focus
    wx = [
        (0.0, enter[0]), (duration * 0.35, fx), (duration * 0.55, fx + 0.018),
        (duration * 0.75, fx - 0.012), (duration, fx + 0.006),
    ]
    wy = [
        (0.0, enter[1]), (duration * 0.35, fy), (duration * 0.55, fy - 0.012),
        (duration * 0.75, fy + 0.01), (duration, fy - 0.004),
    ]
    return wx, wy


# --- composite layout (openscreen port) ------------------------------------

@dataclass(frozen=True)
class CompositeLayout:
    x: int
    y: int
    width: int
    height: int
    border_radius: int
    shadow_blur: int
    shadow_dx: int
    shadow_dy: int
    shadow_color: tuple


def composite_layout(canvas_w, canvas_h, margin_fraction=COMPOSITE_MARGIN_FRACTION,
                     inset_scale=0.92):
    """Center the recording inset inside a padded canvas with a rounded corner and
    a soft drop-shadow. ``inset_scale`` shrinks the content below the margin box so
    the padded background reads (Screen Studio signature)."""
    margin = round(min(canvas_w, canvas_h) * margin_fraction)
    avail_w = canvas_w - 2 * margin
    avail_h = canvas_h - 2 * margin
    width = round(avail_w * inset_scale)
    height = round(avail_h * inset_scale)
    x = round((canvas_w - width) / 2)
    y = round((canvas_h - height) / 2)
    radius = min(COMPOSITE_MAX_BORDER_RADIUS,
                 max(COMPOSITE_BORDER_RADIUS_MIN,
                     round(min(width, height) * COMPOSITE_BORDER_RADIUS_FRACTION)))
    return CompositeLayout(
        x=x, y=y, width=width, height=height, border_radius=radius,
        shadow_blur=COMPOSITE_SHADOW["blur"], shadow_dx=COMPOSITE_SHADOW["dx"],
        shadow_dy=COMPOSITE_SHADOW["dy"], shadow_color=COMPOSITE_SHADOW["color"],
    )
