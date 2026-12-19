"""Hand gesture state machine: open hand to move, pinch to cycle, 1-finger click, 2-finger double-click."""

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
    1. Full open hand (4 fingers + thumb open) -> unlock & move cursor with eyes
    2. Thumb + Index touch (pinch)              -> ``PINCH_CYCLE`` (strictly 1 step per pinch)
    3. Show 1 finger (index only)               -> ``SINGLE_CLICK`` once per hold
    4. Show 2 fingers (index + middle only)     -> ``DOUBLE_CLICK`` once per hold
    """

    def __init__(self, settings: InteractionSettings) -> None:
        self.settings = settings
        self._pinch_closed = False
        self._pinch_close_streak = 0
        self._last_pinch_ts = -10.0

        self._one_finger_streak = 0
        self._two_finger_streak = 0
        self._neutral_streak = 0
        self._click_latched = False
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
        self._one_finger_streak = 0
        self._two_finger_streak = 0
        self._neutral_streak = 0
        self._click_latched = False
        self._move_active = False
        self._move_on_streak = 0
        self._move_off_streak = 0

    def flush_timers(self, now_ts: float) -> GestureEvent | None:
        """No delayed timers needed now that 1-finger = click and 2-finger = double-click."""
        _ = now_ts
        return None

    def _clear_click_streaks(self) -> None:
        self._one_finger_streak = 0
        self._two_finger_streak = 0

    def update(self, landmarks_norm: np.ndarray | None, timestamp: float) -> GestureEvent:
        ts = float(timestamp)

        if landmarks_norm is None or landmarks_norm.shape[0] < 21:
            self._pinch_closed = False
            self._pinch_close_streak = 0
            self._clear_click_streaks()
            self._neutral_streak = 0
            self._click_latched = False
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
            # While steering with an open palm, block pinch-cycling and click poses cleanly.
            self._pinch_closed = False
            self._pinch_close_streak = 0
            self._clear_click_streaks()
            self._neutral_streak = 0
            self._click_latched = True
            self.last_state_label = "OPEN HAND → MOVE (EYE)"
            return GestureEvent(
                GestureEventType.NONE,
                ts,
                pinch_ratio,
                False,
                self.last_state_label,
                move_cursor_active=True,
            )

        min_open_ratio = float(self.settings.one_finger_min_pinch_ratio)
        one_finger_pose = bool(idx_ext and not mid_ext and not rng_ext and not pnk_ext and pinch_ratio >= min_open_ratio)
        two_finger_pose = bool(idx_ext and mid_ext and not rng_ext and not pnk_ext and pinch_ratio >= min_open_ratio)

        # --- Gesture 1: Thumb + Index pinch touch -> CYCLE_NEXT (strictly 1 step per pinch) ---
        if not self._pinch_closed:
            if pinch_ratio <= float(self.settings.pinch_close_ratio):
                self._pinch_close_streak += 1
                self._clear_click_streaks()
                if (
                    self._pinch_close_streak >= max(1, int(self.settings.pinch_hold_frames))
                    and (ts - self._last_pinch_ts) * 1000.0 >= float(self.settings.pinch_cooldown_ms)
                ):
                    self._pinch_closed = True
                    self._pinch_close_streak = 0
                    self._last_pinch_ts = ts
                    self._click_latched = True
                    self.last_state_label = "PINCH → NEXT ELEMENT"
                    return GestureEvent(GestureEventType.PINCH_CYCLE, ts, pinch_ratio, False, self.last_state_label)
            else:
                self._pinch_close_streak = 0
        else:
            if pinch_ratio >= float(self.settings.pinch_open_ratio):
                self._pinch_closed = False
                self._last_pinch_ts = ts  # Start click-guard window from pinch release too.

        # Guard against accidental 1-finger detection right after pinching/releasing thumb + index.
        click_guard_ms = float(getattr(self.settings, "post_pinch_click_guard_ms", 550.0))
        in_pinch_guard = (ts - self._last_pinch_ts) * 1000.0 < click_guard_ms
        hold_req = max(2, int(getattr(self.settings, "finger_click_hold_frames", 5)))
        release_req = max(1, int(getattr(self.settings, "finger_click_release_frames", 3)))
        cooldown_ok = (ts - self._last_click_ts) * 1000.0 >= float(self.settings.click_cooldown_ms)

        # --- Gesture 2 & 3: 1 finger = SINGLE CLICK once, 2 fingers = DOUBLE CLICK once ---
        if open_hand_pose:
            # Guard mid-transition open palm from triggering 1- or 2-finger clicks.
            self._clear_click_streaks()
            self._neutral_streak = 0
            self.last_state_label = "OPEN HAND (hold to move)"
        elif not self._pinch_closed and not in_pinch_guard and two_finger_pose:
            self._one_finger_streak = 0
            self._neutral_streak = 0
            self._two_finger_streak += 1
            if not self._click_latched and cooldown_ok and self._two_finger_streak >= hold_req:
                self._click_latched = True
                self._last_click_ts = ts
                self.last_state_label = "2-FINGER → DOUBLE CLICK"
                return GestureEvent(GestureEventType.DOUBLE_CLICK, ts, pinch_ratio, False, self.last_state_label)
            self.last_state_label = (
                "2-finger clicked (lower hand to reset)"
                if self._click_latched
                else f"2-finger double-click ({self._two_finger_streak}/{hold_req})"
            )
        elif not self._pinch_closed and not in_pinch_guard and one_finger_pose:
            self._two_finger_streak = 0
            self._neutral_streak = 0
            self._one_finger_streak += 1
            if not self._click_latched and cooldown_ok and self._one_finger_streak >= hold_req:
                self._click_latched = True
                self._last_click_ts = ts
                self.last_state_label = "1-FINGER → SINGLE CLICK"
                return GestureEvent(GestureEventType.SINGLE_CLICK, ts, pinch_ratio, True, self.last_state_label)
            self.last_state_label = (
                "1-finger clicked (lower hand to reset)"
                if self._click_latched
                else f"1-finger click ({self._one_finger_streak}/{hold_req})"
            )
        else:
            self._clear_click_streaks()
            if not self._pinch_closed and not in_pinch_guard:
                self._neutral_streak += 1
                if self._neutral_streak >= release_req:
                    self._click_latched = False
            else:
                self._neutral_streak = 0
            if self._pinch_closed:
                self.last_state_label = "Pinched (release to cycle again)"
            else:
                self.last_state_label = f"Hand visible (pinch={pinch_ratio:.2f})"

        return GestureEvent(GestureEventType.NONE, ts, pinch_ratio, one_finger_pose, self.last_state_label)
