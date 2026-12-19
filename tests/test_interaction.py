"""Unit tests for UI element discovery dedupe, hand gestures, and safe click executor."""

from __future__ import annotations

import numpy as np

from config.settings import InteractionSettings
from interaction.click_executor import ClickExecutor
from interaction.element_detector import _circle_intersects_rect, _dedupe_and_sort
from interaction.gesture_controller import GestureEventType, GestureRecognizer


def _hand_pose(
    pinch_dist: float = 0.25,
    index_tip_y: float = 0.25,
    others_curled: bool = True,
) -> np.ndarray:
    """Build a synthetic 21-point normalized hand skeleton (scale = wrist->middle_mcp = 0.20)."""
    lms = np.zeros((21, 3), dtype=np.float32)
    lms[0] = (0.50, 0.80, 0.0)  # wrist
    lms[9] = (0.50, 0.60, 0.0)  # middle MCP (scale = 0.20)
    # Index finger extended upward.
    lms[5] = (0.45, 0.60, 0.0)
    lms[6] = (0.45, 0.48, 0.0)
    lms[8] = (0.45, index_tip_y, 0.0)
    # Thumb tip positioned pinch_dist from index tip horizontally.
    lms[4] = (0.45 - pinch_dist, index_tip_y + 0.01, 0.0)
    # Middle, ring, pinky either curled near palm or extended.
    for mcp, pip, tip, x in [(9, 10, 12, 0.50), (13, 14, 16, 0.55), (17, 18, 20, 0.60)]:
        lms[mcp] = (x, 0.60, 0.0)
        lms[pip] = (x, 0.52, 0.0)
        lms[tip] = (x, 0.62 if others_curled else 0.28, 0.0)
    return lms


def test_element_dedupe_prefers_innermost_and_sorts_by_distance() -> None:
    assert _circle_intersects_rect(500, 500, 100, 550, 480, 620, 520) is True
    assert _circle_intersects_rect(500, 500, 100, 700, 700, 750, 750) is False

    raw = [
        ("Container", "Tab", 450, 450, 560, 520),  # outer box overlapping button
        ("OK", "Button", 460, 460, 550, 510),  # smaller inner button
        ("Cancel", "Button", 600, 460, 680, 510),  # farther right
        ("Bullet row", "ListItem", 440, 440, 700, 530),  # wide wrapper enclosing BOTH buttons
    ]
    elems = _dedupe_and_sort(raw, cx=500, cy=485, max_elements=10)
    assert len(elems) == 2
    assert elems[0].name == "OK"
    assert elems[1].name == "Cancel"
    assert elems[0].element_id == 1 and elems[1].element_id == 2


def test_pinch_cycles_once_per_touch_with_hysteresis() -> None:
    cfg = InteractionSettings(pinch_close_ratio=0.34, pinch_open_ratio=0.50, pinch_hold_frames=2, pinch_cooldown_ms=200.0)
    rec = GestureRecognizer(cfg)
    t = 0.0

    # Open hand.
    assert rec.update(_hand_pose(pinch_dist=0.16), t).event_type == GestureEventType.NONE
    # First close frame (streak=1, not triggered yet).
    t += 0.033
    assert rec.update(_hand_pose(pinch_dist=0.04), t).event_type == GestureEventType.NONE
    # Second close frame -> triggers PINCH_CYCLE once!
    t += 0.033
    assert rec.update(_hand_pose(pinch_dist=0.04), t).event_type == GestureEventType.PINCH_CYCLE
    # Holding pinch does NOT spam cycle.
    for _ in range(5):
        t += 0.033
        assert rec.update(_hand_pose(pinch_dist=0.04), t).event_type == GestureEventType.NONE
    # Release past open threshold, then pinch again -> triggers second cycle.
    t += 0.1
    assert rec.update(_hand_pose(pinch_dist=0.14), t).event_type == GestureEventType.NONE
    t += 0.1
    assert rec.update(_hand_pose(pinch_dist=0.04), t).event_type == GestureEventType.NONE
    t += 0.033
    assert rec.update(_hand_pose(pinch_dist=0.04), t).event_type == GestureEventType.PINCH_CYCLE


def test_one_finger_single_and_double_click() -> None:
    cfg = InteractionSettings(
        one_finger_min_pinch_ratio=0.55,
        one_finger_tap_velocity=1.1,
        one_finger_tap_delta=0.18,
        double_click_window_ms=400.0,
        click_cooldown_ms=300.0,
    )
    rec = GestureRecognizer(cfg)
    t = 0.0
    # Neutral one-finger pose.
    for _ in range(4):
        assert rec.update(_hand_pose(pinch_dist=0.16, index_tip_y=0.25), t).event_type == GestureEventType.NONE
        t += 0.033
    # Crisp downward tap.
    assert rec.update(_hand_pose(pinch_dist=0.16, index_tip_y=0.33), t).event_type == GestureEventType.NONE
    # Wait past double-click window -> SINGLE_CLICK fires!
    t += 0.45
    ev = rec.flush_timers(t)
    assert ev is not None and ev.event_type == GestureEventType.SINGLE_CLICK

    # Re-arm and perform double tap within 400 ms -> DOUBLE_CLICK fires!
    t += 0.35
    rec.update(_hand_pose(pinch_dist=0.16, index_tip_y=0.25), t)
    t += 0.033
    rec.update(_hand_pose(pinch_dist=0.16, index_tip_y=0.25), t)
    t += 0.033
    assert rec.update(_hand_pose(pinch_dist=0.16, index_tip_y=0.34), t).event_type == GestureEventType.NONE
    # Lift back up quickly, tap a second time!
    t += 0.06
    rec.update(_hand_pose(pinch_dist=0.16, index_tip_y=0.24), t)
    t += 0.06
    ev2 = rec.update(_hand_pose(pinch_dist=0.16, index_tip_y=0.34), t)
    assert ev2.event_type == GestureEventType.DOUBLE_CLICK


def test_click_executor_dry_run_and_disabled() -> None:
    ex_off = ClickExecutor(enabled=False, dry_run=True)
    assert ex_off.click(100, 200) is False
    assert ex_off.history == []

    ex_on = ClickExecutor(enabled=True, dry_run=True)
    assert ex_on.click(300, 400, double=False) is True
    assert ex_on.click(300, 400, double=True) is True
    assert ex_on.history == [("click", 300.0, 400.0), ("double_click", 300.0, 400.0)]
