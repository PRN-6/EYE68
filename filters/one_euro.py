"""One Euro Filter and adaptive gaze cursor stabilization.

Implements Casiez, Roussel, and Vogel (CHI 2012), "1€ Filter: A Simple Speed-based
Low-pass Filter for Noisy Input in Interactive Systems", wrapped with outlier
rejection, confidence-adaptive smoothing, blink freezing, tracking-loss fading,
and screen boundary clamping.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from config.settings import FilterSettings, ScreenInfo


def _smoothing_factor(dt: float, cutoff: float) -> float:
    r = 2.0 * math.pi * max(cutoff, 1e-4) * dt
    return r / (r + 1.0)


def _exponential_smoothing(alpha: float, x: float, x_prev: float) -> float:
    return alpha * x + (1.0 - alpha) * x_prev


class OneEuroFilter1D:
    """Scalar One Euro Filter."""

    def __init__(
        self,
        min_cutoff: float = 1.0,
        beta: float = 0.04,
        d_cutoff: float = 1.0,
    ) -> None:
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self._x_prev: float | None = None
        self._dx_prev: float = 0.0
        self._t_prev: float | None = None

    def reset(self, value: float | None = None, timestamp: float | None = None) -> None:
        self._x_prev = value
        self._dx_prev = 0.0
        self._t_prev = timestamp

    def filter(
        self,
        x: float,
        timestamp: float,
        min_cutoff_override: float | None = None,
        beta_override: float | None = None,
    ) -> tuple[float, float, float]:
        """Filter a scalar sample.

        Returns ``(filtered_x, smoothed_velocity, effective_cutoff)``.
        """
        if self._x_prev is None or self._t_prev is None:
            self._x_prev = float(x)
            self._dx_prev = 0.0
            self._t_prev = float(timestamp)
            eff = self.min_cutoff if min_cutoff_override is None else float(min_cutoff_override)
            return float(x), 0.0, eff

        dt = float(timestamp) - self._t_prev
        if dt <= 0.0:
            dt = 1.0 / 60.0
        elif dt > 0.75:
            # Long discontinuity: re-anchor cleanly instead of pulling through stale velocity.
            self.reset(float(x), float(timestamp))
            eff = self.min_cutoff if min_cutoff_override is None else float(min_cutoff_override)
            return float(x), 0.0, eff

        dx = (float(x) - self._x_prev) / dt
        a_d = _smoothing_factor(dt, self.d_cutoff)
        dx_hat = _exponential_smoothing(a_d, dx, self._dx_prev)

        min_c = self.min_cutoff if min_cutoff_override is None else max(0.05, float(min_cutoff_override))
        beta = self.beta if beta_override is None else max(0.0, float(beta_override))
        cutoff = min_c + beta * abs(dx_hat)
        a = _smoothing_factor(dt, cutoff)
        x_hat = _exponential_smoothing(a, float(x), self._x_prev)

        self._x_prev = x_hat
        self._dx_prev = dx_hat
        self._t_prev = float(timestamp)
        return x_hat, dx_hat, cutoff


class OneEuroFilter2D:
    """Isotropic 2D One Euro Filter driven by Euclidean speed."""

    def __init__(
        self,
        min_cutoff: float = 1.0,
        beta: float = 0.04,
        d_cutoff: float = 1.0,
    ) -> None:
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self._x_prev: float | None = None
        self._y_prev: float | None = None
        self._vx_prev: float = 0.0
        self._vy_prev: float = 0.0
        self._t_prev: float | None = None

    @property
    def last_value(self) -> tuple[float, float] | None:
        if self._x_prev is None or self._y_prev is None:
            return None
        return (self._x_prev, self._y_prev)

    def reset(
        self,
        x: float | None = None,
        y: float | None = None,
        timestamp: float | None = None,
    ) -> None:
        self._x_prev = None if x is None else float(x)
        self._y_prev = None if y is None else float(y)
        self._vx_prev = 0.0
        self._vy_prev = 0.0
        self._t_prev = None if timestamp is None else float(timestamp)

    def filter(
        self,
        x: float,
        y: float,
        timestamp: float,
        min_cutoff_override: float | None = None,
        beta_override: float | None = None,
    ) -> tuple[float, float, float, float]:
        """Filter a 2D point.

        Returns ``(filtered_x, filtered_y, speed_units_per_s, effective_cutoff)``.
        Using Euclidean speed ensures diagonal saccades smooth identically to axis-aligned ones.
        """
        xf, yf, tf = float(x), float(y), float(timestamp)
        min_c = self.min_cutoff if min_cutoff_override is None else max(0.05, float(min_cutoff_override))
        beta = self.beta if beta_override is None else max(0.0, float(beta_override))

        if self._x_prev is None or self._y_prev is None or self._t_prev is None:
            self.reset(xf, yf, tf)
            return xf, yf, 0.0, min_c

        dt = tf - self._t_prev
        if dt <= 0.0:
            dt = 1.0 / 60.0
        elif dt > 0.75:
            self.reset(xf, yf, tf)
            return xf, yf, 0.0, min_c

        vx = (xf - self._x_prev) / dt
        vy = (yf - self._y_prev) / dt
        a_d = _smoothing_factor(dt, self.d_cutoff)
        vx_hat = _exponential_smoothing(a_d, vx, self._vx_prev)
        vy_hat = _exponential_smoothing(a_d, vy, self._vy_prev)
        speed = math.hypot(vx_hat, vy_hat)

        cutoff = min_c + beta * speed
        a = _smoothing_factor(dt, cutoff)
        x_hat = _exponential_smoothing(a, xf, self._x_prev)
        y_hat = _exponential_smoothing(a, yf, self._y_prev)

        self._x_prev = x_hat
        self._y_prev = y_hat
        self._vx_prev = vx_hat
        self._vy_prev = vy_hat
        self._t_prev = tf
        return x_hat, y_hat, speed, cutoff


@dataclass(frozen=True)
class StabilizedGaze:
    """Output state produced by GazeStabilizer for overlay rendering and diagnostics."""

    x: float
    y: float
    raw_x: float | None
    raw_y: float | None
    opacity: float
    valid: bool
    is_frozen: bool
    is_outlier: bool
    velocity_px_per_s: float
    effective_cutoff: float
    is_locked: bool = False
    is_element_locked: bool = False
    locked_duration_ms: float = 0.0


class GazeStabilizer:
    """Stabilizes physical-pixel gaze coordinates into a smooth virtual cursor trajectory."""

    def __init__(self, settings: FilterSettings, screen: ScreenInfo) -> None:
        self.settings = settings
        self.screen = screen
        self._filter = OneEuroFilter2D(
            min_cutoff=settings.min_cutoff,
            beta=settings.beta,
            d_cutoff=settings.d_cutoff,
        )
        self._last_output: tuple[float, float] = (
            screen.physical_width * 0.5,
            screen.physical_height * 0.5,
        )
        self._last_valid_ts: float | None = None
        self._last_sample_ts: float | None = None
        self._pending_outlier: tuple[float, float] | None = None
        self._pending_outlier_count: int = 0
        self._was_lost: bool = True
        self._was_blinking: bool = False
        self._current_opacity: float = 0.0

        # Fixation-lock state ("move to a position and stay dead-still there").
        self._is_locked: bool = False
        self._is_element_locked: bool = False
        self._locked_since_ts: float | None = None
        self._break_start_ts: float | None = None
        self._settle_anchor: tuple[float, float] | None = None
        self._settle_start_ts: float | None = None
        self._settle_samples: list[tuple[float, float]] = []

    def update_settings(self, settings: FilterSettings, screen: ScreenInfo | None = None) -> None:
        self.settings = settings
        self._filter.min_cutoff = float(settings.min_cutoff)
        self._filter.beta = float(settings.beta)
        self._filter.d_cutoff = float(settings.d_cutoff)
        if not settings.fixation_lock_enabled:
            self._is_locked = False
            self._locked_since_ts = None
        if screen is not None:
            self.screen = screen

    def reset(self) -> None:
        self._filter.reset()
        self._pending_outlier = None
        self._pending_outlier_count = 0
        self._last_valid_ts = None
        self._last_sample_ts = None
        self._was_lost = True
        self._was_blinking = False
        self._current_opacity = 0.0
        self._is_locked = False
        self._is_element_locked = False
        self._locked_since_ts = None
        self._break_start_ts = None
        self._settle_anchor = None
        self._settle_start_ts = None
        self._settle_samples.clear()

    def snap_to_element(self, phys_x: float, phys_y: float, timestamp: float) -> StabilizedGaze:
        """Seat the virtual cursor dead-center on a selected UI element without shaking."""
        clamped = self.screen.clamp_physical(float(phys_x), float(phys_y))
        tf = float(timestamp)
        self._last_output = clamped
        self._filter.reset(clamped[0], clamped[1], tf)
        self._is_locked = True
        self._is_element_locked = True
        if self._locked_since_ts is None:
            self._locked_since_ts = tf
        self._break_start_ts = None
        self._settle_anchor = None
        self._settle_start_ts = None
        self._settle_samples.clear()
        self._last_valid_ts = tf
        self._last_sample_ts = tf
        self._was_lost = False
        self._current_opacity = 1.0
        return StabilizedGaze(
            x=clamped[0],
            y=clamped[1],
            raw_x=None,
            raw_y=None,
            opacity=1.0,
            valid=True,
            is_frozen=False,
            is_outlier=False,
            velocity_px_per_s=0.0,
            effective_cutoff=self.settings.min_cutoff,
            is_locked=True,
            is_element_locked=True,
            locked_duration_ms=max(0.0, (tf - self._locked_since_ts) * 1000.0),
        )

    def release_element_lock(self) -> None:
        self._is_element_locked = False

    def _compute_lost_opacity(self, timestamp: float) -> float:
        if self._last_valid_ts is None:
            return 0.0
        lost_ms = max(0.0, (timestamp - self._last_valid_ts) * 1000.0)
        delay = max(0.0, float(self.settings.lost_fade_delay_ms))
        dur = max(1.0, float(self.settings.lost_fade_duration_ms))
        if lost_ms <= delay:
            return 1.0
        progress = min(1.0, (lost_ms - delay) / dur)
        return max(0.0, 1.0 - progress)

    def _locked_ms(self, timestamp: float) -> float:
        if not self._is_locked or self._locked_since_ts is None:
            return 0.0
        return max(0.0, (timestamp - self._locked_since_ts) * 1000.0)

    def tick_fade(self, timestamp: float) -> StabilizedGaze:
        """Update only tracking-loss opacity when no new gaze frame arrived."""
        if self._last_valid_ts is None:
            op = 0.0
        else:
            op = self._compute_lost_opacity(timestamp)
        self._current_opacity = op
        return StabilizedGaze(
            x=self._last_output[0],
            y=self._last_output[1],
            raw_x=None,
            raw_y=None,
            opacity=op,
            valid=op > 0.0,
            is_frozen=self._was_blinking,
            is_outlier=False,
            velocity_px_per_s=0.0,
            effective_cutoff=self.settings.min_cutoff,
            is_locked=self._is_locked and op > 0.0,
            is_element_locked=self._is_element_locked and op > 0.0,
            locked_duration_ms=self._locked_ms(timestamp) if op > 0.0 else 0.0,
        )

    def update(
        self,
        raw_x: float | None,
        raw_y: float | None,
        confidence: float,
        timestamp: float,
        is_blinking: bool = False,
        is_valid: bool = True,
    ) -> StabilizedGaze:
        """Process one gaze estimate in physical screen pixels."""
        tf = float(timestamp)

        # Blink handling: freeze cursor cleanly without fading it out or corrupting velocity.
        if is_blinking and self.settings.freeze_on_blink and self._last_valid_ts is not None:
            self._was_blinking = True
            self._last_valid_ts = tf
            self._pending_outlier = None
            self._pending_outlier_count = 0
            self._break_start_ts = None
            self._current_opacity = 1.0
            return StabilizedGaze(
                x=self._last_output[0],
                y=self._last_output[1],
                raw_x=raw_x,
                raw_y=raw_y,
                opacity=1.0,
                valid=True,
                is_frozen=True,
                is_outlier=False,
                velocity_px_per_s=0.0,
                effective_cutoff=self.settings.min_cutoff,
                is_locked=self._is_locked,
                is_element_locked=self._is_element_locked,
                locked_duration_ms=self._locked_ms(tf),
            )

        # Invalid tracking handling: hold last position and fade opacity smoothly.
        if not is_valid or raw_x is None or raw_y is None or not (math.isfinite(raw_x) and math.isfinite(raw_y)):
            self._pending_outlier = None
            self._pending_outlier_count = 0
            self._was_lost = True
            op = self._compute_lost_opacity(tf)
            self._current_opacity = op
            if op <= 0.0:
                self._is_locked = False
                self._is_element_locked = False
                self._locked_since_ts = None
            return StabilizedGaze(
                x=self._last_output[0],
                y=self._last_output[1],
                raw_x=None,
                raw_y=None,
                opacity=op,
                valid=op > 0.0,
                is_frozen=False,
                is_outlier=False,
                velocity_px_per_s=0.0,
                effective_cutoff=self.settings.min_cutoff,
                is_locked=self._is_locked and op > 0.0,
                is_element_locked=self._is_element_locked and op > 0.0,
                locked_duration_ms=self._locked_ms(tf) if op > 0.0 else 0.0,
            )

        # Clamp incoming raw prediction gently (allow small overshoot before clamping output so
        # edge-of-screen targets remain easily reachable even with noise around 0 / max).
        pad_x = self.screen.physical_width * 0.08
        pad_y = self.screen.physical_height * 0.08
        cx = min(max(float(raw_x), -pad_x), self.screen.physical_width + pad_x)
        cy = min(max(float(raw_y), -pad_y), self.screen.physical_height + pad_y)

        # Re-anchor cleanly after long tracking loss or blink recovery to avoid velocity spikes.
        lost_gap = (tf - self._last_valid_ts) if self._last_valid_ts is not None else 999.0
        if self._was_lost and lost_gap > 0.30:
            clamped = self.screen.clamp_physical(cx, cy)
            self._filter.reset(clamped[0], clamped[1], tf)
            self._last_output = clamped
            self._last_valid_ts = tf
            self._last_sample_ts = tf
            self._was_lost = False
            self._was_blinking = False
            self._is_locked = bool(self.settings.fixation_lock_enabled)
            self._is_element_locked = False
            self._locked_since_ts = tf if self._is_locked else None
            self._break_start_ts = None
            self._settle_anchor = None
            self._settle_samples.clear()
            self._current_opacity = 1.0
            return StabilizedGaze(
                x=clamped[0],
                y=clamped[1],
                raw_x=float(raw_x),
                raw_y=float(raw_y),
                opacity=1.0,
                valid=True,
                is_frozen=False,
                is_outlier=False,
                velocity_px_per_s=0.0,
                effective_cutoff=self.settings.min_cutoff,
                is_locked=self._is_locked,
                is_element_locked=False,
                locked_duration_ms=0.0,
            )

        if self._was_blinking:
            self._filter.reset(self._last_output[0], self._last_output[1], tf)
            self._was_blinking = False

        # Outlier rejection with multi-frame confirmation so real saccades still land quickly.
        is_outlier = False
        dt = (tf - self._last_sample_ts) if self._last_sample_ts is not None else (1.0 / 30.0)
        dt = max(dt, 1.0 / 120.0)
        if self._last_valid_ts is not None and self.settings.outlier_velocity_px_per_s > 0.0:
            dist = math.hypot(cx - self._last_output[0], cy - self._last_output[1])
            speed_raw = dist / dt
            if speed_raw > self.settings.outlier_velocity_px_per_s:
                confirm_req = max(1, int(self.settings.outlier_confirm_frames))
                if self._pending_outlier is not None:
                    pend_dist = math.hypot(cx - self._pending_outlier[0], cy - self._pending_outlier[1])
                    if pend_dist <= self.settings.outlier_confirm_radius_px:
                        self._pending_outlier_count += 1
                    else:
                        self._pending_outlier = (cx, cy)
                        self._pending_outlier_count = 1
                else:
                    self._pending_outlier = (cx, cy)
                    self._pending_outlier_count = 1

                if self._pending_outlier_count < confirm_req:
                    is_outlier = True
                    self._last_sample_ts = tf
                    self._last_valid_ts = tf
                    self._current_opacity = 1.0
                    return StabilizedGaze(
                        x=self._last_output[0],
                        y=self._last_output[1],
                        raw_x=float(raw_x),
                        raw_y=float(raw_y),
                        opacity=1.0,
                        valid=True,
                        is_frozen=False,
                        is_outlier=True,
                        velocity_px_per_s=0.0,
                        effective_cutoff=self.settings.min_cutoff,
                        is_locked=self._is_locked,
                        is_element_locked=self._is_element_locked,
                        locked_duration_ms=self._locked_ms(tf),
                    )
                else:
                    self._pending_outlier = None
                    self._pending_outlier_count = 0
            else:
                self._pending_outlier = None
                self._pending_outlier_count = 0

        # Confidence-adaptive smoothing: lower confidence lowers base cutoff (stronger damping).
        conf = min(max(float(confidence), 0.0), 1.0)
        strength = min(max(float(self.settings.confidence_smoothing_strength), 0.0), 1.0)
        floor_factor = 1.0 - strength * 0.80
        conf_scale = floor_factor + (1.0 - floor_factor) * (conf ** 1.5)
        min_cutoff_eff = max(0.15, self.settings.min_cutoff * conf_scale)
        beta_eff = self.settings.beta * (0.45 + 0.55 * conf)

        fx, fy, speed, eff_cutoff = self._filter.filter(
            cx,
            cy,
            tf,
            min_cutoff_override=min_cutoff_eff,
            beta_override=beta_eff,
        )

        # Fixation-Lock mode: zero shaking once parked at a spot; only move on deliberate gaze shift.
        if self.settings.fixation_lock_enabled:
            cand_dist = math.hypot(fx - self._last_output[0], fy - self._last_output[1])
            raw_dist = math.hypot(cx - self._last_output[0], cy - self._last_output[1])
            if self._is_locked:
                mult = self.settings.element_break_multiplier if self._is_element_locked else 1.0
                break_radius = max(12.0, float(self.settings.fixation_lock_radius_px) * mult)
                break_ms = float(self.settings.fixation_break_ms) * (1.8 if self._is_element_locked else 1.0)
                if max(cand_dist, raw_dist * 0.85) > break_radius:
                    if self._break_start_ts is None:
                        self._break_start_ts = tf
                    elif (tf - self._break_start_ts) * 1000.0 >= break_ms:
                        # Intentional shift to a new spot: unlock and move smoothly there.
                        self._is_locked = False
                        self._is_element_locked = False
                        self._locked_since_ts = None
                        self._break_start_ts = None
                        self._settle_anchor = (fx, fy)
                        self._settle_start_ts = tf
                        self._settle_samples = [(fx, fy)]
                else:
                    self._break_start_ts = None

                if self._is_locked:
                    # Hold the EXACT anchor pixel — 0.00 px shake!
                    self._last_valid_ts = tf
                    self._last_sample_ts = tf
                    self._was_lost = False
                    self._current_opacity = 1.0
                    return StabilizedGaze(
                        x=self._last_output[0],
                        y=self._last_output[1],
                        raw_x=float(raw_x),
                        raw_y=float(raw_y),
                        opacity=1.0,
                        valid=True,
                        is_frozen=False,
                        is_outlier=False,
                        velocity_px_per_s=0.0,
                        effective_cutoff=eff_cutoff,
                        is_locked=True,
                        is_element_locked=self._is_element_locked,
                        locked_duration_ms=self._locked_ms(tf),
                    )
            else:
                # MOVING state: track smoothly until gaze settles into a steady fixation, then lock!
                settle_r = max(8.0, float(self.settings.fixation_settle_radius_px))
                if self._settle_anchor is None or math.hypot(fx - self._settle_anchor[0], fy - self._settle_anchor[1]) > settle_r:
                    self._settle_anchor = (fx, fy)
                    self._settle_start_ts = tf
                    self._settle_samples = [(fx, fy)]
                else:
                    self._settle_samples.append((fx, fy))
                    if self._settle_start_ts is not None and (tf - self._settle_start_ts) * 1000.0 >= float(self.settings.fixation_settle_ms):
                        # Lock cleanly at the median position of settled samples.
                        xs = sorted(p[0] for p in self._settle_samples)
                        ys = sorted(p[1] for p in self._settle_samples)
                        mid = len(xs) // 2
                        fx, fy = xs[mid], ys[mid]
                        self._is_locked = True
                        self._locked_since_ts = tf
                        self._settle_anchor = None
                        self._settle_start_ts = None
                        self._settle_samples.clear()
        else:
            deadzone = max(0.0, float(self.settings.fixation_deadzone_px))
            if deadzone > 0.0 and self._last_valid_ts is not None:
                if math.hypot(fx - self._last_output[0], fy - self._last_output[1]) < deadzone:
                    fx, fy = self._last_output

        clamped_out = self.screen.clamp_physical(fx, fy)
        self._last_output = clamped_out
        self._last_valid_ts = tf
        self._last_sample_ts = tf
        self._was_lost = False
        self._current_opacity = 1.0

        return StabilizedGaze(
            x=clamped_out[0],
            y=clamped_out[1],
            raw_x=float(raw_x),
            raw_y=float(raw_y),
            opacity=1.0,
            valid=True,
            is_frozen=False,
            is_outlier=is_outlier,
            velocity_px_per_s=0.0 if self._is_locked else speed,
            effective_cutoff=eff_cutoff,
            is_locked=self._is_locked,
            is_element_locked=self._is_element_locked,
            locked_duration_ms=self._locked_ms(tf),
        )
