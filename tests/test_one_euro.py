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
        FilterSettings(min_cutoff=2.0, confidence_smoothing_strength=0.8, fixation_lock_enabled=False),
        screen,
    )
    s_low = GazeStabilizer(
        FilterSettings(min_cutoff=2.0, confidence_smoothing_strength=0.8, fixation_lock_enabled=False),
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
        fixation_lock_enabled=True,
        fixation_lock_radius_px=95.0,
        fixation_break_ms=120.0,
        fixation_settle_radius_px=40.0,
        fixation_settle_ms=180.0,
    )
    stab = GazeStabilizer(flt, screen)
    rng = np.random.default_rng(9)
    t = 0.0
    anchor = stab.update(800.0, 500.0, 0.9, t)
    assert anchor.is_locked is True

    # Heavy +-45 px jitter inside lock radius must yield ZERO cursor shake (0.00 px movement!).
    for _ in range(25):
        t += 0.033
        out = stab.update(800.0 + rng.uniform(-45, 45), 500.0 + rng.uniform(-45, 45), 0.9, t)
        assert out.is_locked is True
        assert out.x == anchor.x and out.y == anchor.y

    # Look clearly away to (1500, 300) and hold: cursor unlocks, glides, and re-locks steadily.
    moved = False
    for _ in range(30):
        t += 0.033
        out = stab.update(1500.0 + rng.uniform(-8, 8), 300.0 + rng.uniform(-8, 8), 0.9, t)
        if not out.is_locked:
            moved = True
    assert moved is True
    assert out.is_locked is True
    assert math.hypot(out.x - 1500.0, out.y - 300.0) < 35.0

    # Snap to UI element holds exact element center with stronger break resistance.
    snapped = stab.snap_to_element(1520.0, 310.0, t)
    assert snapped.is_element_locked is True
    assert (snapped.x, snapped.y) == (1520.0, 310.0)
    t += 0.033
    held = stab.update(1640.0, 310.0, 0.9, t)  # 120 px away (< 1.85 * 95 = 175 px)
    assert held.is_element_locked is True
    assert (held.x, held.y) == (1520.0, 310.0)
