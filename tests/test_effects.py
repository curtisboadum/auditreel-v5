# @status: green, exercises auditreel/effects.py
# @issues: none
# @todo: none

"""effects.py, openscreen-ported zoom/cursor/composite math."""

from auditreel import effects


def test_smootherstep_endpoints_and_monotonic():
    assert effects.smootherstep(0) == 0.0
    assert effects.smootherstep(1) == 1.0
    assert effects.smootherstep(0.5) == 0.5
    assert effects.smootherstep(-1) == 0.0 and effects.smootherstep(2) == 1.0
    vals = [effects.smootherstep(i / 20) for i in range(21)]
    assert all(b >= a for a, b in zip(vals, vals[1:]))


def test_ported_zoom_scales_match_openscreen():
    assert effects.ZOOM_DEPTH_SCALES[3] == 1.8
    assert effects.ZOOM_DEPTH_SCALES[4] == 2.2
    assert effects.ZOOM_SPRING == {"stiffness": 320.0, "damping": 40.0, "mass": 0.92}


def test_zoom_scale_in_hold_out():
    spec = effects.ZoomSpec(target=1.8, in_start=1.0, in_dur=0.7,
                            out_start=5.0, out_dur=0.7)
    assert effects.zoom_scale_at(spec, 0.5) == 1.0          # before
    assert effects.zoom_scale_at(spec, 1.0) == 1.0          # at in_start
    mid = effects.zoom_scale_at(spec, 1.35)                 # mid ramp-in
    assert 1.0 < mid < 1.8
    assert abs(effects.zoom_scale_at(spec, 3.0) - 1.8) < 1e-9   # hold
    assert abs(effects.zoom_scale_at(spec, 10.0) - 1.0) < 1e-9  # after out


def test_zoom_scale_ramp_is_monotonic():
    spec = effects.ZoomSpec(1.8, 1.0, 0.7, 5.0, 0.7)
    ramp = [effects.zoom_scale_at(spec, 1.0 + i * 0.05) for i in range(15)]
    assert all(b >= a - 1e-9 for a, b in zip(ramp, ramp[1:]))


def test_for_scene_produces_valid_ordering():
    spec = effects.ZoomSpec.for_scene(18.0, target=2.2, focus=(0.3, 0.25))
    assert spec.target == 2.2
    assert 0 <= spec.in_start < spec.out_start < 18.0
    assert spec.focus_x == 0.3 and spec.focus_y == 0.25


def test_zoom_factor_expr_is_ffmpeg_shaped():
    spec = effects.ZoomSpec(1.8, 1.0, 0.7, 5.0, 0.7)
    expr = effects.zoom_factor_expr(spec)
    assert "if(lt(t," in expr and "1.8" in expr


def test_spring_smooth_converges_to_constant_target():
    targets = [0.0] + [1.0] * 400
    out = effects.spring_smooth(targets, **effects.CURSOR_SPRING)
    assert out[0] == 0.0
    assert abs(out[-1] - 1.0) < 0.02          # settled onto the target
    assert all(v <= 1.25 for v in out)        # damped, no wild overshoot


def test_smoothed_cursor_path_frame_count_and_trailing():
    # Cursor moves to a target by 0.6s then dwells (a realistic move-then-hold).
    wx = [(0.0, 0.1), (0.6, 0.8), (1.5, 0.8)]
    wy = [(0.0, 0.9), (0.6, 0.2), (1.5, 0.2)]
    path = effects.smoothed_cursor_path(wx, wy, duration=1.5, fps=30)
    assert len(path) == 45
    # Spring trails the target, so it hasn't fully arrived at the very first frame.
    assert path[0][0] < 0.5
    # After the dwell it settles onto the final waypoint.
    assert abs(path[-1][0] - 0.8) < 0.05 and abs(path[-1][1] - 0.2) < 0.05


def test_synth_cursor_waypoints_start_and_arrive():
    wx, wy = effects.synth_cursor_waypoints((0.3, 0.4), duration=10.0)
    assert wx[0][0] == 0.0 and wy[0][0] == 0.0        # start at t=0
    assert wx[-1][0] == 10.0 and wy[-1][0] == 10.0    # span the duration
    # Arrives near the focus by ~35% in.
    arrive_x = [v for t, v in wx if abs(t - 3.5) < 1e-6][0]
    assert abs(arrive_x - 0.3) < 1e-6


def test_composite_layout_centered_with_clamped_radius_and_shadow():
    lay = effects.composite_layout(1920, 1080)
    assert lay.width < 1920 and lay.height < 1080
    assert abs((lay.x + lay.width / 2) - 960) <= 1     # horizontally centered
    assert abs((lay.y + lay.height / 2) - 540) <= 1
    assert 12 <= lay.border_radius <= 24
    assert lay.shadow_blur == 24 and lay.shadow_dy == 10
    assert lay.shadow_color == (0, 0, 0, 90)
