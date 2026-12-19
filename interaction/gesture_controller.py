"""Hand gesture state machine: thumb-index pinch to cycle, one-finger tap to click/double-click."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

import numpy as np

from config.settings import InteractionSettings


class GestureEventType(str, Enum):
    NONE = "none"
    PINCH_CYCLE = "pinch_cycle"
    SINGLE_CLICK = "single_click"
    DOUBLE_CLICK = "double_click"


@dataclass(frozen=True)
class GestureEvent:
    event_type: GestureEventType
    timestamp: float
    pinch_ratio: float
    index_extended_only: bool
    debug_state: str
    move_cursor_active: bool = False


def _dist2d(a: np.ndarray, b: np.ndarray) -> float:
    return float(math.hypot(float(a[0] - b[0]), float(a[1] - b[1])))


def _is_finger_extended(landmarks: np.ndarray, tip: int, pip: int, wrist: int = 0) -> bool:
    return _dist2d(landmarks[tip], landmarks[wrist]) > _dist2d(landmarks[pip], landmarks[wrist]) * 1.12


class GestureRecognizer:
    """Distinguishes cleanly between:
    1. Thumb + Index touch (pinch)  -> ``PINCH_CYCLE`` (hops cursor onto next UI element)
    2. One-finger tap (index only)  -> ``SINGLE_CLICK`` or ``DOUBLE_CLICK``
    """

    def __init__(self, settings: InteractionSettings) -> None:
        self.settings = settings
        self._pinch_closed = False
        self._pinch_close_streak = 0
        self._last_pinch_ts = -10.0

        self._prev_tip_rel_y: float | None = None
        self._prev_ts: float | None = None
        self._tap_baseline_y: float | None = None
        self._tap_armed = True
        self._pending_single_ts: float | None = None
        self._last_click_ts = -10.0
        self._move_active = False
        self._move_on_streak = 0
        self._move_off_streak = 0
        self.last_pinch_ratio: float = 1.0
        self.last_state_label: str = "No hand"

    @property
    def move_cursor_active(self) -> bool:
        return self._move_active

    def reset(self) -> None:
        self._pinch_closed = False
        self._pinch_close_streak = 0
        self._prev_tip_rel_y = None
        self._prev_ts = None
        self._tap_baseline_y = None
        self._tap_armed = True
        self._pending_single_ts = None
        self._move_active = False
        self._move_on_streak = 0
        self._move_off_streak = 0

    def flush_timers(self, now_ts: float) -> GestureEvent | None:
        """Emit pending single-click once the double-click window elapses."""
        if self._pending_single_ts is not None:
            elapsed_ms = (float(now_ts) - self._pending_single_ts) * 1000.0
            if elapsed_ms >= float(self.settings.double_click_window_ms):
                ts = float(now_ts)
                self._pending_single_ts = None
                self._last_click_ts = ts
                self.last_state_label = "SINGLE CLICK"
                return GestureEvent(GestureEventType.SINGLE_CLICK, ts, self.last_pinch_ratio, True, "SINGLE CLICK")
        return None

    def update(self, landmarks_norm: np.ndarray | None, timestamp: float) -> GestureEvent:
        ts = float(timestamp)
        # Always check delayed single-click expiration first.
        pending = self.flush_timers(ts)
        if pending is not None:
            return pending

        if landmarks_norm is None or landmarks_norm.shape[0] < 21:
            self._pinch_closed = False
            self._pinch_close_streak = 0
            self._prev_tip_rel_y = None
            self._prev_ts = None
            self._tap_baseline_y = None
            self._tap_armed = True
            self._move_on_streak = 0
            if self._move_active:
                self._move_off_streak += 1
                if self._move_off_streak >= max(1, int(getattr(self.settings, "open_hand_release_frames", 2))):
                    self._move_active = False
                    self._move_off_streak = 0
            self.last_state_label = "No hand"
            return GestureEvent(
                GestureEventType.NONE,
                ts,
                1.0,
                False,
                "No hand",
                move_cursor_active=self._move_active,
            )

        wrist = landmarks_norm[0]
        middle_mcp = landmarks_norm[9]
        hand_scale = max(_dist2d(wrist, middle_mcp), 1e-4)

        thumb_tip = landmarks_norm[4]
        index_tip = landmarks_norm[8]
        pinch_ratio = _dist2d(thumb_tip, index_tip) / hand_scale
        self.last_pinch_ratio = pinch_ratio

        idx_ext = _is_finger_extended(landmarks_norm, 8, 6)
        mid_ext = _is_finger_extended(landmarks_norm, 12, 10)
        rng_ext = _is_finger_extended(landmarks_norm, 16, 14)
        pnk_ext = _is_finger_extended(landmarks_norm, 20, 18)
        curled_others = sum(1 for e in (mid_ext, rng_ext, pnk_ext) if not e)

        # --- Gesture 0: Full Open Hand (all 4 fingers extended, thumb separated) -> UNLOCK & MOVE ---
        # Closing into a fist or lowering the hand locks the cursor immediately at 0 px shake.
        open_hand_pose = bool(
            idx_ext
            and mid_ext
            and rng_ext
            and pnk_ext
            and pinch_ratio >= float(self.settings.pinch_open_ratio)
        )
        if open_hand_pose:
            self._move_on_streak += 1
            self._move_off_streak = 0
            if self._move_on_streak >= max(1, int(getattr(self.settings, "open_hand_hold_frames", 2))):
                self._move_active = True
        else:
            self._move_on_streak = 0
            if self._move_active:
                self._move_off_streak += 1
                if self._move_off_streak >= max(1, int(getattr(self.settings, "open_hand_release_frames", 2))):
                    self._move_active = False
                    self._move_off_streak = 0

        if self._move_active:
            # While steering with an open palm, block pinch-cycling and click taps cleanly.
            self._pinch_closed = False
            self._pinch_close_streak = 0
            self._pending_single_ts = None
            self._prev_tip_rel_y = None
            self._prev_ts = None
            self._tap_baseline_y = None
            self.last_state_label = "OPEN HAND → MOVE (EYE)"
            return GestureEvent(
                GestureEventType.NONE,
                ts,
                pinch_ratio,
                False,
                self.last_state_label,
                move_cursor_active=True,
            )

        one_finger_pose = bool(
            idx_ext
            and curled_others >= 2
            and pinch_ratio >= float(self.settings.one_finger_min_pinch_ratio)
        )

        # --- Gesture 1: Thumb + Index pinch touch -> CYCLE_NEXT (tap or hold to step) ---
        if not self._pinch_closed:
            if pinch_ratio <= float(self.settings.pinch_close_ratio):
                self._pinch_close_streak += 1
                if (
                    self._pinch_close_streak >= max(1, int(self.settings.pinch_hold_frames))
                    and (ts - self._last_pinch_ts) * 1000.0 >= float(self.settings.pinch_cooldown_ms)
                ):
                    self._pinch_closed = True
                    self._pinch_close_streak = 0
                    self._last_pinch_ts = ts
                    self._pending_single_ts = None  # Never mix pinch and pending click.
                    self.last_state_label = "PINCH → NEXT ELEMENT"
                    return GestureEvent(GestureEventType.PINCH_CYCLE, ts, pinch_ratio, False, self.last_state_label)
            else:
                self._pinch_close_streak = 0
        else:
            if pinch_ratio >= float(self.settings.pinch_open_ratio):
                self._pinch_closed = False
                self._last_pinch_ts = ts  # Start click-guard window from pinch release too.

        # Guard against accidental downward flick right after pinching/releasing thumb + index.
        click_guard_ms = float(getattr(self.settings, "post_pinch_click_guard_ms", 550.0))
        in_pinch_guard = (ts - self._last_pinch_ts) * 1000.0 < click_guard_ms

        # --- Gesture 2: One-finger downward tap -> SINGLE_CLICK / DOUBLE_CLICK ---
        tip_rel_y = float(index_tip[1] - wrist[1]) / hand_scale
        if one_finger_pose and not self._pinch_closed and not in_pinch_guard:
            if self._tap_baseline_y is None:
                self._tap_baseline_y = tip_rel_y
            else:
                # Slowly drift baseline upward/downward to adapt to natural wrist height.
                self._tap_baseline_y = self._tap_baseline_y * 0.88 + tip_rel_y * 0.12

            vel_down = 0.0
            if self._prev_tip_rel_y is not None and self._prev_ts is not None:
                dt = ts - self._prev_ts
                if 0.005 <= dt <= 0.35:
                    vel_down = (tip_rel_y - self._prev_tip_rel_y) / dt

            delta_down = tip_rel_y - self._tap_baseline_y
            self._prev_tip_rel_y = tip_rel_y
            self._prev_ts = ts

            tapped = (
                self._tap_armed
                and (ts - self._last_click_ts) * 1000.0 >= float(self.settings.click_cooldown_ms)
                and (
                    vel_down >= float(self.settings.one_finger_tap_velocity)
                    or delta_down >= float(self.settings.one_finger_tap_delta)
                )
            )
            if tapped:
                self._tap_armed = False
                if self._pending_single_ts is not None and (ts - self._pending_single_ts) * 1000.0 <= float(self.settings.double_click_window_ms):
                    self._pending_single_ts = None
                    self._last_click_ts = ts
                    self.last_state_label = "DOUBLE CLICK"
                    return GestureEvent(GestureEventType.DOUBLE_CLICK, ts, pinch_ratio, True, "DOUBLE CLICK")
                self._pending_single_ts = ts
                self.last_state_label = "TAP (awaiting 2nd…)"
                return GestureEvent(GestureEventType.NONE, ts, pinch_ratio, True, self.last_state_label)

            # Re-arm tap once finger lifts back near neutral baseline.
            if not self._tap_armed and delta_down < float(self.settings.one_finger_tap_delta) * 0.45 and vel_down < 0.35:
                self._tap_armed = True

            self.last_state_label = "1-finger ready (tap to click)"
        else:
            self._prev_tip_rel_y = None
            self._prev_ts = None
            self._tap_baseline_y = None
            self._tap_armed = True
            if self._pinch_closed:
                self.last_state_label = "Pinched (release to cycle again)"
            else:
                self.last_state_label = f"Hand visible (pinch={pinch_ratio:.2f})"

        return GestureEvent(GestureEventType.NONE, ts, pinch_ratio, one_finger_pose, self.last_state_label)
