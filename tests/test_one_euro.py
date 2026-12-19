"""Unit tests for One Euro Filter and GazeStabilizer."""

from __future__ import annotations

import math

import numpy as np

from config.settings import FilterSettings, ScreenInfo
from filters.one_euro import GazeStabilizer, OneEuroFilter1D, OneEuroFilter2D


def test_one_euro_1d_smooths_stationary_noise() -> None:
    rng = np.random.default_rng(1)
    # Pixel-scale One Euro defaults: low beta prevents jitter velocity from inflating cutoff.
    f = OneEuroFilter1D(min_cutoff=0.85, beta=0.005, d_cutoff=1.0)
    raw = 500.0 + rng.normal(0.0, 25.0, size=120)
    out = []
    t = 0.0
    for x in raw:
        t += 1.0 / 30.0
        y, _, _ = f.filter(float(x), t)
        out.append(y)
    # Filtered steady-state std should be substantially lower than raw noise std.
    assert np.std(out[20:]) < np.std(raw[20:]) * 0.50


def test_one_euro_2d_tracks_fast_saccade_quickly() -> None:
    f = OneEuroFilter2D(min_cutoff=0.85, beta=0.005, d_cutoff=1.0)
    t = 0.0
    for _ in range(15):
        t += 1.0 / 30.0
        f.filter(200.0, 200.0, t)
    # Rapid jump across screen; adaptive cutoff should climb rapidly.
    cutoffs = []
    pos = (0.0, 0.0)
    for _ in range(6):
        t += 1.0 / 30.0
        x, y, _, c = f.filter(1400.0, 800.0, t)
        pos = (x, y)
        cutoffs.append(c)
    assert max(cutoffs) > 10.0
    assert math.hypot(pos[0] - 1400.0, pos[1] - 800.0) < 120.0


def test_stabilizer_rejects_single_spike_but_accepts_confirmed_saccade() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    flt = FilterSettings(
        min_cutoff=1.0,
        beta=0.006,
        outlier_velocity_px_per_s=5000.0,
        outlier_confirm_frames=2,
        outlier_confirm_radius_px=200.0,
        open_hand_move_enabled=False,
        blink_to_move_enabled=False,
        fixation_lock_enabled=False,
    )
    stab = GazeStabilizer(flt, screen)
    t = 0.0
    for _ in range(10):
        t += 1.0 / 30.0
        stab.update(500.0, 500.0, 0.9, t)

    # Single-frame impossible glitch spike must be rejected.
    t += 1.0 / 30.0
    spike = stab.update(1800.0, 100.0, 0.9, t)
    assert spike.is_outlier is True
    assert math.hypot(spike.x - 500.0, spike.y - 500.0) < 5.0

    # Returning to normal stays steady.
    t += 1.0 / 30.0
    back = stab.update(502.0, 498.0, 0.9, t)
    assert back.is_outlier is False

    # Sustained real saccade (2 consecutive frames in new region) must pass through.
    t += 1.0 / 30.0
    s1 = stab.update(1500.0, 800.0, 0.9, t)
    assert s1.is_outlier is True
    t += 1.0 / 30.0
    s2 = stab.update(1510.0, 795.0, 0.9, t)
    assert s2.is_outlier is False
    assert s2.x > 700.0


def test_stabilizer_blink_freeze_and_lost_fade_and_clamping() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.0)
    flt = FilterSettings(
        freeze_on_blink=True,
        lost_fade_delay_ms=100.0,
        lost_fade_duration_ms=200.0,
        open_hand_move_enabled=False,
        blink_to_move_enabled=False,
        fixation_lock_enabled=False,
    )
    stab = GazeStabilizer(flt, screen)
    # Clamping test.
    o = stab.update(-200.0, 2000.0, 0.95, 0.0)
    assert o.x == 0.0
    assert o.y == 1079.0

    # Move to center then blink.
    stab.update(960.0, 540.0, 0.95, 0.5)
    before = stab.update(960.0, 540.0, 0.95, 0.533)
    frozen = stab.update(100.0, 100.0, 0.1, 0.566, is_blinking=True)
    assert frozen.is_frozen is True
    assert frozen.opacity == 1.0
    assert frozen.x == before.x and frozen.y == before.y

    # Lost tracking fades smoothly to 0.
    s_delay = stab.update(None, None, 0.0, 0.65, is_valid=False)
    assert s_delay.opacity == 1.0
    s_mid = stab.update(None, None, 0.0, 0.766, is_valid=False)
    assert 0.2 < s_mid.opacity < 0.8
    s_gone = stab.update(None, None, 0.0, 0.95, is_valid=False)
    assert s_gone.opacity == 0.0
    assert s_gone.valid is False


def test_confidence_adaptive_smoothing_lowers_cutoff() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.0)
    s_high = GazeStabilizer(
        FilterSettings(min_cutoff=2.0, confidence_smoothing_strength=0.8, open_hand_move_enabled=False, blink_to_move_enabled=False, fixation_lock_enabled=False),
        screen,
    )
    s_low = GazeStabilizer(
        FilterSettings(min_cutoff=2.0, confidence_smoothing_strength=0.8, open_hand_move_enabled=False, blink_to_move_enabled=False, fixation_lock_enabled=False),
        screen,
    )
    s_high.update(900.0, 500.0, 1.0, 0.0)
    s_low.update(900.0, 500.0, 0.2, 0.0)
    oh = s_high.update(920.0, 500.0, 1.0, 0.033)
    ol = s_low.update(920.0, 500.0, 0.2, 0.033)
    assert ol.effective_cutoff < oh.effective_cutoff


def test_fixation_lock_eliminates_jitter_and_unlocks_on_gaze_shift() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    flt = FilterSettings(
        open_hand_move_enabled=False,
        blink_to_move_enabled=False,
        fixation_lock_enabled=True,
        fixation_lock_radius_px=120.0,
        fixation_break_ms=200.0,
        fixation_median_window=7,
        fixation_glide_ms=160.0,
    )
    stab = GazeStabilizer(flt, screen)
    rng = np.random.default_rng(9)
    t = 0.0
    anchor = stab.update(800.0, 500.0, 0.9, t)
    assert anchor.is_locked is True

    # Heavy +-130 px raw webcam noise AND occasional wild spikes must produce ZERO (0.00 px) shake!
    for i in range(40):
        t += 0.033
        if i in (5, 18, 29):
            out = stab.update(1300.0, 200.0, 0.9, t)  # isolated spike
        else:
            out = stab.update(800.0 + rng.uniform(-110, 110), 500.0 + rng.uniform(-110, 110), 0.9, t)
        assert out.is_locked is True
        assert out.x == anchor.x and out.y == anchor.y

    # Look clearly away to (1500, 300) and hold: cursor glides cleanly once and re-locks dead-still!
    saw_glide = False
    for _ in range(35):
        t += 0.033
        out = stab.update(1500.0 + rng.uniform(-18, 18), 300.0 + rng.uniform(-18, 18), 0.9, t)
        if not out.is_locked:
            saw_glide = True
    assert saw_glide is True
    assert out.is_locked is True
    assert math.hypot(out.x - 1500.0, out.y - 300.0) < 25.0

    # Once parked at (1500, 300), confirm 0.00 px shake for 10 more noisy frames.
    parked = (out.x, out.y)
    for _ in range(10):
        t += 0.033
        out2 = stab.update(1500.0 + rng.uniform(-75, 75), 300.0 + rng.uniform(-75, 75), 0.9, t)
        assert out2.is_locked is True
        assert (out2.x, out2.y) == parked

    # Snap to UI element holds exact element center with stronger break resistance.
    snapped = stab.snap_to_element(1520.0, 310.0, t)
    assert snapped.is_element_locked is True
    assert (snapped.x, snapped.y) == (1520.0, 310.0)
    t += 0.033
    held = stab.update(1690.0, 310.0, 0.9, t)  # 170 px away (< 1.85 * 120 = 222 px)
    assert held.is_element_locked is True
    assert (held.x, held.y) == (1520.0, 310.0)


def test_ring_hold_prevents_post_scan_cursor_jump() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    flt = FilterSettings(
        open_hand_move_enabled=False,
        blink_to_move_enabled=False,
        fixation_lock_enabled=True,
        fixation_lock_radius_px=120.0,
        fixation_break_ms=200.0,
        fixation_median_window=7,
        fixation_glide_ms=160.0,
    )
    stab = GazeStabilizer(flt, screen)
    t = 0.0
    stab.update(900.0, 500.0, 0.9, t)
    # Activate discovery ring hold (radius 140 px -> hold threshold max(222, 215) = 222 px, hold 380 ms).
    stab.hold_ring_anchor(900.0, 500.0, 140.0, t)

    # User looks around at element boxes near the edge of the 140 px ring (180 px away!).
    # Cursor MUST stay pinned at (900, 500) and NOT jump away after scanning!
    for _ in range(25):
        t += 0.033
        out = stab.update(1080.0, 500.0, 0.9, t)
        assert out.is_locked is True
        assert (out.x, out.y) == (900.0, 500.0)

    # Looking far outside the ring (500 px away) and holding > 380 ms unlocks & glides smoothly.
    unlocked = False
    for _ in range(30):
        t += 0.033
        out = stab.update(1400.0, 500.0, 0.9, t)
        if not out.is_locked:
            unlocked = True
    assert unlocked is True
    assert out.x > 1300.0


def test_blink_to_move_stays_locked_and_jumps_only_on_blink() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    flt = FilterSettings(
        open_hand_move_enabled=False,
        blink_to_move_enabled=True,
        blink_move_min_distance_px=80.0,
        blink_settle_frames=4,
        fixation_glide_ms=150.0,
        freeze_on_blink=True,
    )
    stab = GazeStabilizer(flt, screen)
    t = 0.0
    start = stab.update(400.0, 300.0, 0.9, t)
    assert start.is_locked is True
    assert (start.x, start.y) == (400.0, 300.0)

    # Looking completely across the screen WITHOUT blinking must NOT move the cursor at all!
    for _ in range(40):
        t += 0.033
        out = stab.update(1500.0, 800.0, 0.9, t)
        assert out.is_locked is True
        assert (out.x, out.y) == (400.0, 300.0)

    # Now blink while looking at (1500, 800)!
    t += 0.033
    b = stab.update(1500.0, 800.0, 0.0, t, is_blinking=True)
    assert b.is_frozen is True
    assert (b.x, b.y) == (400.0, 300.0)

    # Reopen eyes: cursor glides smoothly straight to (1500, 800) and parks dead-still!
    saw_glide = False
    for _ in range(18):
        t += 0.033
        out = stab.update(1500.0, 800.0, 0.9, t)
        if not out.is_locked:
            saw_glide = True
    assert saw_glide is True
    assert out.is_locked is True
    assert math.hypot(out.x - 1500.0, out.y - 800.0) < 2.0

    # Blinking right at the same spot (< 80 px away) does NOT disturb the locked cursor or element.
    stab.snap_to_element(1510.0, 805.0, t)
    t += 0.033
    stab.update(1510.0, 805.0, 0.0, t, is_blinking=True)
    for _ in range(10):
        t += 0.033
        same = stab.update(1530.0, 815.0, 0.9, t)
        assert same.is_element_locked is True
        assert (same.x, same.y) == (1510.0, 805.0)


def test_open_hand_move_gates_eye_tracking_and_locks_on_fist() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    flt = FilterSettings(open_hand_move_enabled=True, blink_to_move_enabled=False)
    stab = GazeStabilizer(flt, screen)
    t = 0.0
    p0 = stab.update(400.0, 300.0, 0.9, t)
    assert p0.is_locked is True

    # Without open hand: looking elsewhere AND blinking MUST NOT move cursor at all!
    for _ in range(15):
        t += 0.033
        out = stab.update(1600.0, 850.0, 0.9, t)
        assert out.is_locked is True and (out.x, out.y) == (400.0, 300.0)
    t += 0.033
    stab.update(1600.0, 850.0, 0.0, t, is_blinking=True)
    for _ in range(10):
        t += 0.033
        out = stab.update(1600.0, 850.0, 0.9, t)
        assert out.is_locked is True and (out.x, out.y) == (400.0, 300.0)

    # Open full hand: cursor follows eyes smoothly straight to (1600, 850), filtering ONCE per frame!
    stab.set_gaze_move_active(True, t)
    orig_filter = stab._filter.filter
    call_count = 0

    def _counting_filter(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return orig_filter(*args, **kwargs)

    stab._filter.filter = _counting_filter  # type: ignore[method-assign]
    t += 0.033
    stab.update(1600.0, 850.0, 0.9, t)  # frame 1: outlier confirmation buffer
    t += 0.033
    stab.update(1600.0, 850.0, 0.9, t)  # frame 2: confirmed move -> filtered EXACTLY once
    assert call_count == 1
    stab._filter.filter = orig_filter  # type: ignore[method-assign]
    for _ in range(20):
        t += 0.033
        moving = stab.update(1600.0, 850.0, 0.9, t)
        assert moving.is_locked is False
    assert math.hypot(moving.x - 1600.0, moving.y - 850.0) < 30.0

    # Close fist / drop hand: cursor locks dead-still (0.00 px shake) right where eyes were looking!
    stab.set_gaze_move_active(False, t)
    parked = stab.update(200.0, 200.0, 0.9, t + 0.033)
    assert parked.is_locked is True
    assert math.hypot(parked.x - 1600.0, parked.y - 850.0) < 30.0
    for _ in range(15):
        t += 0.033
        still = stab.update(100.0, 900.0, 0.9, t)
        assert still.is_locked is True
        assert (still.x, still.y) == (parked.x, parked.y)
