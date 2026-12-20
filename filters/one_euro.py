"""One Euro Filter and zero-shake Jump-and-Park gaze cursor stabilization.

Implements Casiez, Roussel, and Vogel (CHI 2012), "1€ Filter: A Simple Speed-based
Low-pass Filter for Noisy Input in Interactive Systems", wrapped with:
- Outlier rejection with multi-frame confirmation.
- Confidence-adaptive smoothing.
- Blink freezing & tracking-loss fading.
- Zero-shake **Fixation-Lock (Jump-and-Park)**: holds the virtual cursor 100% still
  at its anchor pixel until the *rolling median* gaze (immune to raw frame spikes!)
  deliberately moves outside the lock radius for ``fixation_break_ms``, then performs
  a single smooth cubic ease-out glide straight to the new median position and locks.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from config.settings import FilterSettings, ScreenInfo


def _smoothing_factor(dt: float, cutoff: float) -> float:
    r = 2.0 * math.pi * max(cutoff, 1e-4) * dt
    return r / (r + 1.0)


def _exponential_smoothing(alpha: float, x: float, x_prev: float) -> float:
    return alpha * x + (1.0 - alpha) * x_prev


def _median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return 0.5 * (s[mid - 1] + s[mid])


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
    """Stabilizes physical-pixel gaze coordinates into a rock-solid virtual cursor."""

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
        self._anchor: tuple[float, float] = self._last_output
        self._last_accepted = self._last_output
        self._last_valid_ts: float | None = None
        self._last_sample_ts: float | None = None
        self._pending_outlier: tuple[float, float] | None = None
        self._pending_outlier_count: int = 0
        self._was_lost: bool = True
        self._was_blinking: bool = False
        self._current_opacity: float = 0.0

        # Zero-shake Jump-and-Park state using a rolling median window immune to jitter spikes.
        win = max(3, int(getattr(settings, "fixation_median_window", 7)))
        self._median_buf: deque[tuple[float, float]] = deque(maxlen=win)
        self._is_locked: bool = False
        self._is_element_locked: bool = False
        self._ring_hold_radius_px: float = 0.0
        self._locked_since_ts: float | None = None
        self._break_start_ts: float | None = None

        # Blink-to-Move state: cursor moves only after a blink.
        self._awaiting_post_blink: bool = False
        self._post_blink_buf: list[tuple[float, float]] = []

        # Open-Hand Move state: cursor tracks eyes ONLY while full hand is open,
        # and locks dead-still (0.00 px shake) when closed into a fist or lowered.
        self._move_gesture_active: bool = False
        self._move_recent_buf: deque[tuple[float, float]] = deque(maxlen=5)

        # Deterministic cubic ease-out glide state (zero wobble during transitions!).
        self._gliding: bool = False
        self._glide_start_ts: float = 0.0
        self._glide_from: tuple[float, float] = self._last_output
        self._glide_to: tuple[float, float] = self._last_output

    def update_settings(self, settings: FilterSettings, screen: ScreenInfo | None = None) -> None:
        self.settings = settings
        self._filter.min_cutoff = float(settings.min_cutoff)
        self._filter.beta = float(settings.beta)
        self._filter.d_cutoff = float(settings.d_cutoff)
        win = max(3, int(getattr(settings, "fixation_median_window", 7)))
        if self._median_buf.maxlen != win:
            old = list(self._median_buf)
            self._median_buf = deque(old[-win:], maxlen=win)
        if not settings.fixation_lock_enabled:
            self._is_locked = False
            self._gliding = False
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
        self._median_buf.clear()
        self._is_locked = False
        self._is_element_locked = False
        self._ring_hold_radius_px = 0.0
        self._locked_since_ts = None
        self._break_start_ts = None
        self._awaiting_post_blink = False
        self._post_blink_buf.clear()
        self._move_gesture_active = False
        self._move_recent_buf.clear()
        self._gliding = False

    def set_gaze_move_active(self, active: bool, timestamp: float) -> None:
        """Gate eye-cursor movement behind the open-hand gesture."""
        tf = float(timestamp)
        new_active = bool(active)
        if new_active == self._move_gesture_active:
            return
        self._move_gesture_active = new_active
        if new_active:
            self._last_accepted = self._last_output
            self._pending_outlier = None
            self._pending_outlier_count = 0
            # Entering open-hand move: unlock & clear old element/ring hold immediately.
            self._is_locked = False
            self._is_element_locked = False
            self._ring_hold_radius_px = 0.0
            self._locked_since_ts = None
            self._break_start_ts = None
            self._gliding = False
            self._move_recent_buf.clear()
            self._filter.reset(self._last_output[0], self._last_output[1], tf)
        else:
            # Exiting open-hand move: lock cleanly at median of final steering frames (0 px shake!).
            if self._move_recent_buf:
                xs = [p[0] for p in self._move_recent_buf]
                ys = [p[1] for p in self._move_recent_buf]
                parked = self.screen.clamp_physical(_median(xs), _median(ys))
            else:
                parked = self._last_output
            self._move_recent_buf.clear()
            self._anchor = parked
            self._last_output = parked
            self._gliding = False
            self._is_locked = True
            self._locked_since_ts = tf
            self._break_start_ts = None

    def hold_ring_anchor(
        self,
        phys_x: float,
        phys_y: float,
        ring_radius_px: float,
        timestamp: float,
    ) -> StabilizedGaze:
        """Pin cursor firmly at the ring center while scanning or choosing inside the ring.

        Expands the break radius past the entire discovery ring so looking at detected
        element boxes/labels inside the ring cannot knock the cursor away or dismiss it.
        """
        clamped = self.screen.clamp_physical(float(phys_x), float(phys_y))
        tf = float(timestamp)
        self._anchor = clamped
        self._last_output = clamped
        self._last_accepted = clamped
        self._is_locked = True
        self._gliding = False
        self._break_start_ts = None
        self._ring_hold_radius_px = max(float(self.settings.fixation_lock_radius_px) * 1.85, float(ring_radius_px) + 75.0)
        if self._locked_since_ts is None:
            self._locked_since_ts = tf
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
            is_element_locked=self._is_element_locked,
            locked_duration_ms=self._locked_ms(tf),
        )

    def release_ring_hold(self) -> None:
        self._ring_hold_radius_px = 0.0

    def snap_to_element(self, phys_x: float, phys_y: float, timestamp: float) -> StabilizedGaze:
        """Seat the virtual cursor dead-center on a selected UI element with zero shaking."""
        clamped = self.screen.clamp_physical(float(phys_x), float(phys_y))
        tf = float(timestamp)
        self._last_output = clamped
        self._last_accepted = clamped
        self._anchor = clamped
        self._filter.reset(clamped[0], clamped[1], tf)
        self._median_buf.clear()
        self._median_buf.append(clamped)
        self._is_locked = True
        self._is_element_locked = True
        self._gliding = False
        if self._locked_since_ts is None:
            self._locked_since_ts = tf
        self._break_start_ts = None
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
            locked_duration_ms=self._locked_ms(tf),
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

    def _advance_glide(self, timestamp: float) -> tuple[float, float, float]:
        """Advance smooth cubic ease-out glide at full UI refresh rate (60 FPS)."""
        dur_s = max(0.06, float(getattr(self.settings, "fixation_glide_ms", 160.0)) / 1000.0)
        t = min(1.0, max(0.0, (timestamp - self._glide_start_ts) / dur_s))
        eased = 1.0 - (1.0 - t) ** 3
        gx = self._glide_from[0] + (self._glide_to[0] - self._glide_from[0]) * eased
        gy = self._glide_from[1] + (self._glide_to[1] - self._glide_from[1]) * eased
        dist_total = math.hypot(self._glide_to[0] - self._glide_from[0], self._glide_to[1] - self._glide_from[1])
        speed = (dist_total / dur_s) * 3.0 * ((1.0 - t) ** 2)
        if t >= 1.0:
            gx, gy = self._glide_to
            self._gliding = False
            self._anchor = self._glide_to
            self._is_locked = True
            self._locked_since_ts = timestamp
            self._break_start_ts = None
            speed = 0.0
        self._last_output = (gx, gy)
        return gx, gy, speed

    def _median_gaze(self) -> tuple[float, float]:
        xs = [p[0] for p in self._median_buf]
        ys = [p[1] for p in self._median_buf]
        return (_median(xs), _median(ys))

    def tick_fade(self, timestamp: float) -> StabilizedGaze:
        """Advance smooth glide animation & tracking-loss opacity between camera frames."""
        tf = float(timestamp)
        if self._last_valid_ts is None:
            return StabilizedGaze(
                x=self._last_output[0],
                y=self._last_output[1],
                raw_x=None,
                raw_y=None,
                opacity=0.0,
                valid=False,
                is_frozen=False,
                is_outlier=False,
                velocity_px_per_s=0.0,
                effective_cutoff=self.settings.min_cutoff,
            )

        op = self._compute_lost_opacity(tf)
        self._current_opacity = op
        speed = 0.0
        if op <= 0.0:
            self._was_lost = True
            self._gliding = False
            self._is_element_locked = False
        if self._gliding and op > 0.0 and not self._was_blinking and not self._was_lost:
            gx, gy, speed = self._advance_glide(tf)
            self._last_output = self.screen.clamp_physical(gx, gy)

        return StabilizedGaze(
            x=self._last_output[0],
            y=self._last_output[1],
            raw_x=None,
            raw_y=None,
            opacity=op,
            valid=op > 0.0,
            is_frozen=self._was_blinking,
            is_outlier=False,
            velocity_px_per_s=speed,
            effective_cutoff=self.settings.min_cutoff,
            is_locked=self._is_locked and op > 0.0,
            is_element_locked=self._is_element_locked and op > 0.0,
            locked_duration_ms=self._locked_ms(tf) if op > 0.0 else 0.0,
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

        # Blink handling: freeze cursor cleanly without fading; arm Blink-to-Move jump on reopen.
        if is_blinking and self.settings.freeze_on_blink and self._last_valid_ts is not None:
            if not self._was_blinking:
                self._blink_start = tf
            self._was_blinking = True
            if getattr(self.settings, "blink_to_move_enabled", False):
                self._awaiting_post_blink = True
                self._post_blink_buf.clear()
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
            self._break_start_ts = None
            self._was_lost = True
            self._was_blinking = False
            op = self._compute_lost_opacity(tf)
            self._current_opacity = op
            if op <= 0.0:
                self._is_locked = False
                self._is_element_locked = False
                self._ring_hold_radius_px = 0.0
                self._gliding = False
                self._locked_since_ts = None
                self._median_buf.clear()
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

        pad_x = self.screen.physical_width * 0.08
        pad_y = self.screen.physical_height * 0.08
        cx = min(max(float(raw_x), -pad_x), self.screen.physical_width + pad_x)
        cy = min(max(float(raw_y), -pad_y), self.screen.physical_height + pad_y)
        clamped_in = self.screen.clamp_physical(cx, cy)

        # Initial lock or recovery after a full fade-out: seed cleanly and park immediately.
        lost_gap = (tf - self._last_valid_ts) if self._last_valid_ts is not None else 999.0
        if self._last_valid_ts is None or (self._was_lost and lost_gap > 0.55):
            # In Blink-to-Move mode, keep the existing anchor on brief dropouts so cursor doesn't jump.
            keep_existing = (
                self._last_valid_ts is not None
                and (
                    getattr(self.settings, "blink_to_move_enabled", False)
                    or (
                        getattr(self.settings, "open_hand_move_enabled", False)
                        and not self._move_gesture_active
                    )
                )
            )
            anchor_pt = self._anchor if keep_existing else clamped_in
            self._filter.reset(anchor_pt[0], anchor_pt[1], tf)
            self._median_buf.clear()
            self._median_buf.append(anchor_pt)
            self._last_output = anchor_pt
            self._last_accepted = clamped_in
            self._anchor = anchor_pt
            self._last_valid_ts = tf
            self._last_sample_ts = tf
            self._was_lost = False
            self._was_blinking = False
            self._gliding = False
            self._is_locked = bool(
                self.settings.fixation_lock_enabled
                or getattr(self.settings, "blink_to_move_enabled", False)
                or (getattr(self.settings, "open_hand_move_enabled", False) and not self._move_gesture_active)
            )
            self._is_element_locked = self._is_element_locked if keep_existing else False
            self._ring_hold_radius_px = self._ring_hold_radius_px if keep_existing else 0.0
            self._locked_since_ts = tf if self._is_locked else None
            self._break_start_ts = None
            self._current_opacity = 1.0
            return StabilizedGaze(
                x=anchor_pt[0],
                y=anchor_pt[1],
                raw_x=float(raw_x),
                raw_y=float(raw_y),
                opacity=1.0,
                valid=True,
                is_frozen=False,
                is_outlier=False,
                velocity_px_per_s=0.0,
                effective_cutoff=self.settings.min_cutoff,
                is_locked=self._is_locked,
                is_element_locked=self._is_element_locked,
                locked_duration_ms=0.0,
            )

        if self._was_blinking:
            if self._gliding:
                self._glide_start_ts += tf - self._blink_start
            self._filter.reset(self._last_output[0], self._last_output[1], tf)
            self._was_blinking = False

        # Outlier rejection with multi-frame confirmation (prevents wild single-frame jumps).
        is_outlier = False
        confirmed_jump = False
        dt = (tf - self._last_sample_ts) if self._last_sample_ts is not None else (1.0 / 30.0)
        dt = max(dt, 1.0 / 120.0)
        if self.settings.outlier_velocity_px_per_s > 0.0:
            # Compare successive observations. A stationary lock or a lagging
            # filter must not repeatedly reject the same confirmed saccade.
            dist = math.hypot(cx - self._last_accepted[0], cy - self._last_accepted[1])
            speed_raw = dist / dt
            if speed_raw > self.settings.outlier_velocity_px_per_s and dist > min(
                self.settings.outlier_confirm_radius_px, self.settings.outlier_velocity_px_per_s / 30.0
            ):
                confirm_req = max(1, int(self.settings.outlier_confirm_frames))
                if self._pending_outlier is not None:
                    if math.hypot(cx - self._pending_outlier[0], cy - self._pending_outlier[1]) <= self.settings.outlier_confirm_radius_px:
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
                confirmed_jump = True
                self._pending_outlier = None
                self._pending_outlier_count = 0
            else:
                self._pending_outlier = None
                self._pending_outlier_count = 0

        self._last_accepted = (cx, cy)
        # Confidence-adaptive One Euro filter (computed strictly ONCE per frame so dt &
        # derivative velocity stay accurate in every tracking mode).
        conf = min(max(float(confidence), 0.0), 1.0)
        strength = min(max(float(self.settings.confidence_smoothing_strength), 0.0), 1.0)
        floor_factor = 1.0 - strength * 0.80
        conf_scale = floor_factor + (1.0 - floor_factor) * (conf ** 1.5)
        min_cutoff_eff = max(0.15, self.settings.min_cutoff * conf_scale)
        beta_eff = self.settings.beta * (0.45 + 0.55 * conf)

        open_hand_mode = bool(getattr(self.settings, "open_hand_move_enabled", False))
        if open_hand_mode and self._move_gesture_active:
            # Calm, predictable steering while user holds an open hand (prevents whipping across cells).
            min_cutoff_eff = max(min_cutoff_eff, max(0.55, self.settings.min_cutoff * 1.15))
            beta_eff = max(beta_eff, max(0.004, self.settings.beta * 1.2))

        continuous = (not open_hand_mode and not self.settings.blink_to_move_enabled
                      and not self.settings.fixation_lock_enabled)
        if continuous or (open_hand_mode and self._move_gesture_active):
            # Small random excursions should not open up the speed-dependent
            # cutoff. Estimate movement from the median of the latest three
            # observations while still passing the current sample to the filter.
            if confirmed_jump:
                self._median_buf.clear()
            elif len(self._median_buf) >= 2:
                a, b = self._median_buf[-2], self._median_buf[-1]
                center = (_median([a[0], b[0], cx]), _median([a[1], b[1], cy]))
                scale = math.hypot(self.screen.physical_width, self.screen.physical_height)
                movement = min(1.0, math.dist(center, self._last_output) / (0.055 * scale))
                beta_eff *= 0.08 + 0.92 * movement ** 2

        fx, fy, speed, eff_cutoff = self._filter.filter(
            cx,
            cy,
            tf,
            min_cutoff_override=min_cutoff_eff,
            beta_override=beta_eff,
        )

        # Update rolling median buffer with clamped raw gaze (immune to isolated spikes).
        self._median_buf.append(clamped_in)
        mx, my = self._median_gaze()
        self._last_valid_ts = tf
        self._last_sample_ts = tf
        self._was_lost = False
        self._current_opacity = 1.0

        # --- Open-Hand Move mode: follow eyes ONLY while full hand is open; else lock dead-still ---
        if open_hand_mode:
            if self._move_gesture_active:
                self._move_recent_buf.append(clamped_in)
                out = self.screen.clamp_physical(fx, fy)
                self._last_output = out
                self._anchor = out
                self._is_locked = False
                self._is_element_locked = False
                self._locked_since_ts = None
                return StabilizedGaze(
                    x=out[0],
                    y=out[1],
                    raw_x=float(raw_x),
                    raw_y=float(raw_y),
                    opacity=1.0,
                    valid=True,
                    is_frozen=False,
                    is_outlier=is_outlier,
                    velocity_px_per_s=speed,
                    effective_cutoff=eff_cutoff,
                    is_locked=False,
                    is_element_locked=False,
                    locked_duration_ms=0.0,
                )

            # Hand not open: ALWAYS hold exact anchor pixel (0.00 px shake forever!).
            self._is_locked = True
            if self._locked_since_ts is None:
                self._locked_since_ts = tf
            self._last_output = self._anchor
            return StabilizedGaze(
                x=self._anchor[0],
                y=self._anchor[1],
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

        # --- Blink-to-Move mode: cursor stays 100% locked until user blinks to jump ---
        if getattr(self.settings, "blink_to_move_enabled", False):
            # Advance any active smooth ease-out glide triggered by the previous blink.
            if self._gliding:
                gx, gy, gspeed = self._advance_glide(tf)
                out = self.screen.clamp_physical(gx, gy)
                self._last_output = out
                return StabilizedGaze(
                    x=out[0],
                    y=out[1],
                    raw_x=float(raw_x),
                    raw_y=float(raw_y),
                    opacity=1.0,
                    valid=True,
                    is_frozen=False,
                    is_outlier=False,
                    velocity_px_per_s=gspeed,
                    effective_cutoff=eff_cutoff,
                    is_locked=self._is_locked,
                    is_element_locked=False,
                    locked_duration_ms=self._locked_ms(tf),
                )

            # After a blink finishes, collect a few clean post-blink frames and jump straight there!
            if self._awaiting_post_blink:
                self._post_blink_buf.append(clamped_in)
                need = max(2, int(getattr(self.settings, "blink_settle_frames", 4)))
                if len(self._post_blink_buf) >= need:
                    xs = [p[0] for p in self._post_blink_buf]
                    ys = [p[1] for p in self._post_blink_buf]
                    dest = self.screen.clamp_physical(_median(xs), _median(ys))
                    self._post_blink_buf.clear()
                    self._awaiting_post_blink = False
                    min_dist = max(0.0, float(getattr(self.settings, "blink_move_min_distance_px", 80.0)))
                    if math.hypot(dest[0] - self._anchor[0], dest[1] - self._anchor[1]) >= min_dist:
                        self._glide_from = self._anchor
                        self._glide_to = dest
                        self._glide_start_ts = tf
                        self._gliding = True
                        self._is_locked = False
                        self._is_element_locked = False
                        self._ring_hold_radius_px = 0.0
                        self._locked_since_ts = None
                        self._break_start_ts = None
                        self._filter.reset(dest[0], dest[1], tf)
                        gx, gy, gspeed = self._advance_glide(tf)
                        out = self.screen.clamp_physical(gx, gy)
                        self._last_output = out
                        return StabilizedGaze(
                            x=out[0],
                            y=out[1],
                            raw_x=float(raw_x),
                            raw_y=float(raw_y),
                            opacity=1.0,
                            valid=True,
                            is_frozen=False,
                            is_outlier=False,
                            velocity_px_per_s=gspeed,
                            effective_cutoff=eff_cutoff,
                            is_locked=False,
                            is_element_locked=False,
                            locked_duration_ms=0.0,
                        )

            # Eyes open and not gliding: ALWAYS hold exact anchor pixel (0.00 px drift/shake)!
            self._is_locked = True
            if self._locked_since_ts is None:
                self._locked_since_ts = tf
            self._last_output = self._anchor
            return StabilizedGaze(
                x=self._anchor[0],
                y=self._anchor[1],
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

        # --- Zero-shake Jump-and-Park Fixation-Lock mode ---
        if self.settings.fixation_lock_enabled:
            if self._gliding:
                gx, gy, gspeed = self._advance_glide(tf)
                out = self.screen.clamp_physical(gx, gy)
                self._last_output = out
                return StabilizedGaze(
                    x=out[0],
                    y=out[1],
                    raw_x=float(raw_x),
                    raw_y=float(raw_y),
                    opacity=1.0,
                    valid=True,
                    is_frozen=False,
                    is_outlier=False,
                    velocity_px_per_s=gspeed,
                    effective_cutoff=eff_cutoff,
                    is_locked=self._is_locked,
                    is_element_locked=False,
                    locked_duration_ms=self._locked_ms(tf),
                )

            # While LOCKED: ONLY compare rolling median (never a noisy single frame!) to anchor.
            # When the discovery ring is active or an element is snapped, expand the hold radius
            # past the entire ring so glancing at numbered buttons inside the ring never moves
            # the cursor or dismisses the ring prematurely.
            mult = self.settings.element_break_multiplier if self._is_element_locked else 1.0
            base_radius = max(20.0, float(self.settings.fixation_lock_radius_px) * mult)
            ring_active_hold = self._ring_hold_radius_px > 0.0
            break_radius = max(base_radius, self._ring_hold_radius_px)
            if ring_active_hold or self._is_element_locked:
                break_ms = max(float(self.settings.fixation_break_ms) * 1.9, 380.0)
            else:
                break_ms = float(self.settings.fixation_break_ms)
            med_dist = math.hypot(mx - self._anchor[0], my - self._anchor[1])

            if len(self._median_buf) >= 3 and med_dist > break_radius:
                if self._break_start_ts is None:
                    self._break_start_ts = tf
                elif (tf - self._break_start_ts) * 1000.0 >= break_ms:
                    # Deliberate new fixation confirmed: glide smoothly straight to the median spot & lock!
                    dest = self.screen.clamp_physical(mx, my)
                    self._glide_from = self._anchor
                    self._glide_to = dest
                    self._glide_start_ts = tf
                    self._gliding = True
                    self._is_locked = False
                    self._is_element_locked = False
                    self._ring_hold_radius_px = 0.0
                    self._locked_since_ts = None
                    self._break_start_ts = None
                    self._filter.reset(dest[0], dest[1], tf)
                    gx, gy, gspeed = self._advance_glide(tf)
                    out = self.screen.clamp_physical(gx, gy)
                    self._last_output = out
                    return StabilizedGaze(
                        x=out[0],
                        y=out[1],
                        raw_x=float(raw_x),
                        raw_y=float(raw_y),
                        opacity=1.0,
                        valid=True,
                        is_frozen=False,
                        is_outlier=False,
                        velocity_px_per_s=gspeed,
                        effective_cutoff=eff_cutoff,
                        is_locked=False,
                        is_element_locked=False,
                        locked_duration_ms=0.0,
                    )
            else:
                self._break_start_ts = None

            # Hold the EXACT anchor pixel — 0.00 px shake guaranteed!
            self._is_locked = True
            if self._locked_since_ts is None:
                self._locked_since_ts = tf
            self._last_output = self._anchor
            return StabilizedGaze(
                x=self._anchor[0],
                y=self._anchor[1],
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

        # An explicit selection still overrides free tracking until gaze
        # leaves the discovery area. Ordinary free movement has no lock.
        if self._is_element_locked or self._ring_hold_radius_px:
            radius = max(self._ring_hold_radius_px, self.settings.fixation_lock_radius_px)
            if math.dist((mx, my), self._anchor) <= radius:
                self._break_start_ts = None
            elif self._break_start_ts is None:
                self._break_start_ts = tf
            elif (tf - self._break_start_ts) * 1000 >= self.settings.fixation_break_ms:
                self.release_element_lock()
                self.release_ring_hold()
                self._break_start_ts = None
            if self._is_element_locked or self._ring_hold_radius_px:
                self._is_locked = True
                return self.tick_fade(tf)
        self._is_locked = False
        self._locked_since_ts = None
        # --- Continuous One Euro Filter mode (when fixation lock is disabled) ---
        deadzone = max(0.0, float(self.settings.fixation_deadzone_px))
        if deadzone > 0.0 and math.hypot(fx - self._last_output[0], fy - self._last_output[1]) < deadzone:
            fx, fy = self._last_output

        clamped_out = self.screen.clamp_physical(fx, fy)
        self._last_output = clamped_out
        self._anchor = clamped_out
        return StabilizedGaze(
            x=clamped_out[0],
            y=clamped_out[1],
            raw_x=float(raw_x),
            raw_y=float(raw_y),
            opacity=1.0,
            valid=True,
            is_frozen=False,
            is_outlier=is_outlier,
            velocity_px_per_s=speed,
            effective_cutoff=eff_cutoff,
            is_locked=False,
            is_element_locked=False,
            locked_duration_ms=0.0,
        )
