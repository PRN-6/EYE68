"""Hand gesture state machine: open hand to move, 3-finger pinch to cycle, index pinch / 1-finger click, 2-finger double-click."""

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


def _is_finger_extended(landmarks: np.ndarray, tip: int, pip: int, mcp: int, wrist: int = 0) -> bool:
    """True only when a finger is clearly opened straight away from palm and wrist."""
    return (
        _dist2d(landmarks[tip], landmarks[wrist]) > _dist2d(landmarks[pip], landmarks[wrist]) * 1.12
        and _dist2d(landmarks[tip], landmarks[mcp]) > _dist2d(landmarks[pip], landmarks[mcp]) * 1.20
    )


def _is_finger_closed(landmarks: np.ndarray, tip: int, pip: int, mcp: int, wrist: int = 0) -> bool:
    """True only when a finger is curled closed toward the palm (rejects half-open fingers)."""
    return (
        _dist2d(landmarks[tip], landmarks[wrist]) <= _dist2d(landmarks[pip], landmarks[wrist]) * 1.05
        and _dist2d(landmarks[tip], landmarks[mcp]) <= _dist2d(landmarks[pip], landmarks[mcp]) * 1.30
    )


def _is_thumb_closed(landmarks: np.ndarray, hand_scale: float) -> bool:
    """True when the thumb is tucked/closed against the palm rather than splayed outward."""
    thumb_ip = landmarks[3]
    thumb_tip = landmarks[4]
    middle_mcp = landmarks[9]
    pinky_mcp = landmarks[17]
    ip_to_pinky = _dist2d(thumb_ip, pinky_mcp)
    tip_to_pinky = _dist2d(thumb_tip, pinky_mcp)
    tip_to_middle = _dist2d(thumb_tip, middle_mcp) / hand_scale
    return tip_to_pinky <= ip_to_pinky * 1.08 and tip_to_middle <= 0.72


def is_open_hand_pose(landmarks: np.ndarray, pinch_open_ratio: float) -> bool:
    """True when all four fingers are extended and the thumb is separated."""
    if landmarks is None or landmarks.shape[0] < 21:
        return False
    hand_scale = max(_dist2d(landmarks[0], landmarks[9]), 1e-4)
    pinch_ratio = _dist2d(landmarks[4], landmarks[8]) / hand_scale
    return bool(
        _is_finger_extended(landmarks, 8, 6, 5)
        and _is_finger_extended(landmarks, 12, 10, 9)
        and _is_finger_extended(landmarks, 16, 14, 13)
        and _is_finger_extended(landmarks, 20, 18, 17)
        and pinch_ratio >= float(pinch_open_ratio)
    )


class TwoHandStartDetector:
    """Triggers once when 2+ hands remain visible for ``hold_frames`` (and ``min_hold_sec``)."""

    def __init__(self, hold_frames: int = 4, min_hold_sec: float = 0.0) -> None:
        self.hold_frames = max(1, int(hold_frames))
        self.min_hold_sec = max(0.0, float(min_hold_sec))
        self._streak = 0
        self._streak_start_ts = 0.0
        self._latched = False
        self._disarmed_until_ts = -1.0

    def reset(self) -> None:
        self._streak = 0
        self._streak_start_ts = 0.0
        self._latched = False
        self._disarmed_until_ts = -1.0

    def disarm_until(self, timestamp: float, *, require_release: bool = False) -> None:
        self._streak = 0
        self._streak_start_ts = 0.0
        self._latched = bool(require_release)
        self._disarmed_until_ts = float(timestamp)

    def update(self, hand_count: int, timestamp: float) -> bool:
        ts = float(timestamp)
        if int(hand_count) < 2:
            self._streak = 0
            self._streak_start_ts = 0.0
            self._latched = False
            return False
        if ts < self._disarmed_until_ts:
            self._streak = 0
            self._streak_start_ts = 0.0
            return False
        if self._streak == 0:
            self._streak_start_ts = ts
        self._streak += 1
        held_long_enough = (ts - self._streak_start_ts) >= self.min_hold_sec
        if not self._latched and self._streak >= self.hold_frames and held_long_enough:
            self._latched = True
            self._streak = 0
            self._streak_start_ts = 0.0
            return True
        return False


class GestureRecognizer:
    """Distinguishes cleanly between:
    1. Full open hand (4 fingers + thumb open) -> unlock & move cursor with eyes
    2. Thumb + Index + Middle pinch (3-finger) -> ``PINCH_CYCLE`` (strictly 1 step per pinch)
    3. Thumb + Index pinch ONLY (middle apart) -> ``SINGLE_CLICK`` (strictly 1 click per pinch)
    4. Show 1 finger (index open; thumb, middle, ring, pinky ALL closed)
       -> ``SINGLE_CLICK`` once per hold
    5. Show 2 fingers (index + middle open; thumb, ring, pinky ALL closed)
       -> ``DOUBLE_CLICK`` once per hold
    """

    def __init__(self, settings: InteractionSettings) -> None:
        self.settings = settings
        self._pinch_closed = False
        self._pinch_close_streak = 0
        self._last_pinch_ts = -10.0

        self._middle_pinch_closed = False
        self._middle_pinch_close_streak = 0
        self._last_middle_pinch_ts = -10.0

        self._one_finger_streak = 0
        self._two_finger_streak = 0
        self._neutral_streak = 0
        self._click_latched = False
        self._last_click_ts = -10.0
        self._move_active = False
        self._move_on_streak = 0
        self._move_off_streak = 0
        self.last_pinch_ratio: float = 1.0
        self.last_middle_pinch_ratio: float = 1.0
        self.last_state_label: str = "No hand"

    @property
    def move_cursor_active(self) -> bool:
        return self._move_active

    def reset(self) -> None:
        self._pinch_closed = False
        self._pinch_close_streak = 0
        self._middle_pinch_closed = False
        self._middle_pinch_close_streak = 0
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
            self._middle_pinch_closed = False
            self._middle_pinch_close_streak = 0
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
        middle_tip = landmarks_norm[12]
        pinch_ratio = _dist2d(thumb_tip, index_tip) / hand_scale
        middle_pinch_ratio = _dist2d(thumb_tip, middle_tip) / hand_scale
        self.last_pinch_ratio = pinch_ratio
        self.last_middle_pinch_ratio = middle_pinch_ratio

        idx_ext = _is_finger_extended(landmarks_norm, 8, 6, 5)
        mid_ext = _is_finger_extended(landmarks_norm, 12, 10, 9)
        rng_ext = _is_finger_extended(landmarks_norm, 16, 14, 13)
        pnk_ext = _is_finger_extended(landmarks_norm, 20, 18, 17)

        idx_closed = _is_finger_closed(landmarks_norm, 8, 6, 5)
        mid_closed = _is_finger_closed(landmarks_norm, 12, 10, 9)
        rng_closed = _is_finger_closed(landmarks_norm, 16, 14, 13)
        pnk_closed = _is_finger_closed(landmarks_norm, 20, 18, 17)
        thumb_closed = _is_thumb_closed(landmarks_norm, hand_scale)
        fist_pose = bool(idx_closed and mid_closed and rng_closed and pnk_closed)

        # --- Gesture 0: Full Open Hand (all 4 fingers extended, thumb separated) -> UNLOCK & MOVE ---
        # Closing into a fist or lowering the hand locks the cursor immediately at 0 px shake.
        open_hand_pose = is_open_hand_pose(landmarks_norm, float(self.settings.pinch_open_ratio))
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
            self._middle_pinch_closed = False
            self._middle_pinch_close_streak = 0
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
        # Strict click poses: only the required finger(s) open and EVERY other finger + thumb closed.
        one_finger_pose = bool(
            idx_ext
            and mid_closed
            and rng_closed
            and pnk_closed
            and thumb_closed
            and pinch_ratio >= min_open_ratio
        )
        two_finger_pose = bool(
            idx_ext
            and mid_ext
            and rng_closed
            and pnk_closed
            and thumb_closed
            and pinch_ratio >= min_open_ratio
        )

        close_ratio = float(self.settings.pinch_close_ratio)
        open_ratio = float(self.settings.pinch_open_ratio)
        pinch_hold_req = max(1, int(self.settings.pinch_hold_frames))
        # Require a slightly longer hold for 2-finger click so a staggered 3-finger pinch
        # (index arriving 1-2 frames before middle) never fires an accidental click.
        index_click_hold_req = max(4, pinch_hold_req + 2)
        middle_apart_ratio = max(open_ratio, close_ratio + 0.14)
        click_guard_ms = float(getattr(self.settings, "post_pinch_click_guard_ms", 550.0))
        hold_req = max(2, int(getattr(self.settings, "finger_click_hold_frames", 5)))
        release_req = max(1, int(getattr(self.settings, "finger_click_release_frames", 3)))
        cooldown_ok = (ts - self._last_click_ts) * 1000.0 >= float(self.settings.click_cooldown_ms)

        triple_pinch_pose = bool(
            not fist_pose
            and not (idx_closed and mid_closed)
            and pinch_ratio <= close_ratio
            and middle_pinch_ratio <= close_ratio
        )
        index_only_pinch_pose = bool(
            not fist_pose
            and pinch_ratio <= close_ratio
            and middle_pinch_ratio >= middle_apart_ratio
        )

        # --- Gesture 1: Thumb + Index + Middle pinch -> CYCLE_NEXT (strictly 1 step per pinch) ---
        in_pinch_guard = (ts - self._last_pinch_ts) * 1000.0 < click_guard_ms
        if not self._middle_pinch_closed:
            if not self._pinch_closed and not in_pinch_guard and triple_pinch_pose:
                self._middle_pinch_close_streak += 1
                self._pinch_close_streak = 0
                self._clear_click_streaks()
                self._neutral_streak = 0
                if (
                    self._middle_pinch_close_streak >= pinch_hold_req
                    and (ts - self._last_middle_pinch_ts) * 1000.0 >= float(self.settings.pinch_cooldown_ms)
                ):
                    self._middle_pinch_closed = True
                    self._middle_pinch_close_streak = 0
                    self._last_middle_pinch_ts = ts
                    self._click_latched = True
                    self.last_state_label = "3-FINGER PINCH → NEXT ELEMENT"
                    return GestureEvent(
                        GestureEventType.PINCH_CYCLE,
                        ts,
                        max(pinch_ratio, middle_pinch_ratio),
                        False,
                        self.last_state_label,
                    )
                self.last_state_label = f"3-finger pinch cycle ({self._middle_pinch_close_streak}/{pinch_hold_req})"
                return GestureEvent(
                    GestureEventType.NONE,
                    ts,
                    max(pinch_ratio, middle_pinch_ratio),
                    False,
                    self.last_state_label,
                )
            self._middle_pinch_close_streak = 0
        else:
            # Stay latched until BOTH index and middle separate so lifting middle first cannot click.
            if pinch_ratio >= open_ratio and middle_pinch_ratio >= open_ratio:
                self._middle_pinch_closed = False
                self._last_middle_pinch_ts = ts  # Start click-guard window from full release too.

        in_middle_pinch_guard = (ts - self._last_middle_pinch_ts) * 1000.0 < click_guard_ms

        # --- Gesture 2: Thumb + Index pinch ONLY (middle apart) -> SINGLE CLICK ---
        if not self._pinch_closed:
            if not self._middle_pinch_closed and not in_middle_pinch_guard and index_only_pinch_pose:
                self._pinch_close_streak += 1
                self._clear_click_streaks()
                self._neutral_streak = 0
                if cooldown_ok and self._pinch_close_streak >= index_click_hold_req:
                    self._pinch_closed = True
                    self._pinch_close_streak = 0
                    self._last_pinch_ts = ts
                    self._last_click_ts = ts
                    self._click_latched = True
                    self.last_state_label = "INDEX PINCH → SINGLE CLICK"
                    return GestureEvent(GestureEventType.SINGLE_CLICK, ts, pinch_ratio, False, self.last_state_label)
                self.last_state_label = f"Index pinch click ({self._pinch_close_streak}/{index_click_hold_req})"
                return GestureEvent(GestureEventType.NONE, ts, pinch_ratio, False, self.last_state_label)
            self._pinch_close_streak = 0
        else:
            if pinch_ratio >= open_ratio:
                self._pinch_closed = False
                self._last_pinch_ts = ts  # Start post-pinch guard window from release too.

        in_pinch_guard = (ts - self._last_pinch_ts) * 1000.0 < click_guard_ms
        any_pinch_closed = self._pinch_closed or self._middle_pinch_closed
        any_pinch_guard = in_pinch_guard or in_middle_pinch_guard

        # --- Gesture 3 & 4: 1 finger = SINGLE CLICK once, 2 fingers = DOUBLE CLICK once ---
        if open_hand_pose:
            # Guard mid-transition open palm from triggering 1- or 2-finger clicks.
            self._clear_click_streaks()
            self._neutral_streak = 0
            self.last_state_label = "OPEN HAND (hold to move)"
        elif not any_pinch_closed and not any_pinch_guard and two_finger_pose:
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
        elif not any_pinch_closed and not any_pinch_guard and one_finger_pose:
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
            if not any_pinch_closed and not any_pinch_guard:
                self._neutral_streak += 1
                if self._neutral_streak >= release_req:
                    self._click_latched = False
            else:
                self._neutral_streak = 0
            if self._middle_pinch_closed:
                self.last_state_label = "3-finger pinched (release both to cycle again)"
            elif self._pinch_closed:
                self.last_state_label = "Index pinched (release to click again)"
            elif idx_ext and not open_hand_pose and not any_pinch_guard and pinch_ratio >= min_open_ratio:
                missing: list[str] = []
                if not thumb_closed:
                    missing.append("thumb")
                if not mid_ext and not mid_closed:
                    missing.append("middle")
                if not rng_closed:
                    missing.append("ring")
                if not pnk_closed:
                    missing.append("pinky")
                if missing:
                    self.last_state_label = f"Close {', '.join(missing)} to click"
                else:
                    self.last_state_label = f"Hand visible (idx={pinch_ratio:.2f}, mid={middle_pinch_ratio:.2f})"
            else:
                self.last_state_label = f"Hand visible (idx={pinch_ratio:.2f}, mid={middle_pinch_ratio:.2f})"

        return GestureEvent(GestureEventType.NONE, ts, pinch_ratio, one_finger_pose, self.last_state_label)
