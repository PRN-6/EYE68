"""Unit tests for UI element discovery dedupe, hand gestures, and safe click executor."""

from __future__ import annotations

import numpy as np

from config.settings import InteractionSettings
from interaction.click_executor import ClickExecutor
from interaction.element_detector import _circle_intersects_rect, _dedupe_and_sort
from interaction.gesture_controller import (
    GestureEventType,
    GestureRecognizer,
    TwoHandStartDetector,
    is_open_hand_pose,
)


def _hand_pose(
    pinch_dist: float = 0.25,
    index_tip_y: float = 0.25,
    others_curled: bool = True,
    thumb_closed: bool = False,
) -> np.ndarray:
    """Build a synthetic 21-point normalized hand skeleton (scale = wrist->middle_mcp = 0.20)."""
    lms = np.zeros((21, 3), dtype=np.float32)
    lms[0] = (0.50, 0.80, 0.0)  # wrist
    lms[9] = (0.50, 0.60, 0.0)  # middle MCP (scale = 0.20)
    # Realistic thumb joints (CMC=1, MCP=2, IP=3, TIP=4).
    lms[1] = (0.44, 0.75, 0.0)
    lms[2] = (0.40, 0.70, 0.0)
    lms[3] = (0.39, 0.65, 0.0)
    # Index finger extended upward.
    lms[5] = (0.45, 0.60, 0.0)
    lms[6] = (0.45, 0.48, 0.0)
    lms[8] = (0.45, index_tip_y, 0.0)
    # Thumb tip either tucked cleanly across the palm or positioned pinch_dist from index tip.
    if thumb_closed:
        lms[4] = (0.51, 0.59, 0.0)
    else:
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
    cfg = InteractionSettings(
        pinch_close_ratio=0.37,
        pinch_open_ratio=0.45,
        pinch_hold_frames=2,
        pinch_cooldown_ms=200.0,
        pinch_repeat_hold_ms=0.0,
    )
    rec = GestureRecognizer(cfg)
    neutral = _hand_pose(pinch_dist=0.16, index_tip_y=0.28, others_curled=True)
    neutral[12] = (0.50, 0.30, 0.0)
    # 3-finger pinch: thumb + index + middle all touching out in front of palm.
    triple_pinch = _hand_pose(pinch_dist=0.03, index_tip_y=0.44, others_curled=True)
    triple_pinch[4] = (0.45, 0.45, 0.0)
    triple_pinch[8] = (0.47, 0.44, 0.0)   # index_ratio ≈ 0.11
    triple_pinch[12] = (0.48, 0.44, 0.0)  # middle_ratio ≈ 0.16
    # Partial release: middle lifts while index still touches thumb -> MUST NOT click!
    middle_released_early = triple_pinch.copy()
    middle_released_early[12] = (0.50, 0.28, 0.0)

    t = 0.0
    # Neutral hand.
    assert rec.update(neutral, t).event_type == GestureEventType.NONE
    # First close frame (streak=1, not triggered yet).
    t += 0.033
    assert rec.update(triple_pinch, t).event_type == GestureEventType.NONE
    # Second close frame -> triggers PINCH_CYCLE once!
    t += 0.033
    ev = rec.update(triple_pinch, t)
    assert ev.event_type == GestureEventType.PINCH_CYCLE
    assert "3-FINGER PINCH" in ev.debug_state
    # Holding 3-finger pinch continuously (even > 1.5s) MUST NOT auto-advance!
    for _ in range(50):
        t += 0.033
        assert rec.update(triple_pinch, t).event_type == GestureEventType.NONE
    # Lifting middle slightly early while index stays on thumb MUST NOT fire SINGLE_CLICK!
    for _ in range(6):
        t += 0.033
        assert rec.update(middle_released_early, t).event_type == GestureEventType.NONE
    # Full release past open threshold, then pinch again -> advances to next element.
    t += 0.1
    assert rec.update(neutral, t).event_type == GestureEventType.NONE
    t += 0.25
    assert rec.update(triple_pinch, t).event_type == GestureEventType.NONE
    t += 0.033
    assert rec.update(triple_pinch, t).event_type == GestureEventType.PINCH_CYCLE
    # Dropping the hand also resets pinch state cleanly so next raise+pinch works immediately.
    t += 0.1
    assert rec.update(None, t).event_type == GestureEventType.NONE
    t += 0.25
    assert rec.update(triple_pinch, t).event_type == GestureEventType.NONE
    t += 0.033
    assert rec.update(triple_pinch, t).event_type == GestureEventType.PINCH_CYCLE


def test_index_pinch_single_click_and_guards() -> None:
    cfg = InteractionSettings(
        pinch_close_ratio=0.37,
        pinch_open_ratio=0.45,
        pinch_hold_frames=2,
        pinch_cooldown_ms=200.0,
        post_pinch_click_guard_ms=500.0,
        click_cooldown_ms=400.0,
    )
    rec = GestureRecognizer(cfg)
    neutral = _hand_pose(pinch_dist=0.16, index_tip_y=0.28, others_curled=True)
    neutral[12] = (0.50, 0.30, 0.0)
    # Index-only pinch: thumb + index touch while middle stays clearly away (ratio >= 0.51).
    idx_pinch = _hand_pose(pinch_dist=0.03, index_tip_y=0.44, others_curled=True)
    idx_pinch[4] = (0.45, 0.45, 0.0)
    idx_pinch[8] = (0.47, 0.44, 0.0)   # index_ratio ≈ 0.11
    idx_pinch[12] = (0.50, 0.28, 0.0)  # middle_ratio ≈ 0.89 (clearly apart)
    # 3-finger pinch: thumb + index + middle together.
    triple_pinch = idx_pinch.copy()
    triple_pinch[12] = (0.48, 0.44, 0.0)
    fist = _hand_pose(pinch_dist=0.05, index_tip_y=0.62, others_curled=True)
    fist[4] = (0.50, 0.60, 0.0)

    t = 0.0
    # Staggered 3-finger pinch: index touches 2 frames before middle arrives -> ONLY PINCH_CYCLE fires!
    assert rec.update(idx_pinch, t).event_type == GestureEventType.NONE
    t += 0.033
    assert rec.update(idx_pinch, t).event_type == GestureEventType.NONE
    t += 0.033
    assert rec.update(triple_pinch, t).event_type == GestureEventType.NONE
    t += 0.033
    assert rec.update(triple_pinch, t).event_type == GestureEventType.PINCH_CYCLE

    # Release and wait past guard, then hold 2-finger index pinch ONLY -> SINGLE_CLICK fires once on frame 4!
    t += 0.10
    assert rec.update(neutral, t).event_type == GestureEventType.NONE
    t += 0.65
    events = []
    for _ in range(20):
        t += 0.033
        events.append(rec.update(idx_pinch, t).event_type)
    assert events.count(GestureEventType.SINGLE_CLICK) == 1
    assert events[3] == GestureEventType.SINGLE_CLICK
    assert GestureEventType.PINCH_CYCLE not in events

    # Releasing index pinch -> immediate 3-finger pinch inside guard MUST NOT cycle!
    t += 0.05
    assert rec.update(neutral, t).event_type == GestureEventType.NONE
    for _ in range(5):
        t += 0.04
        assert rec.update(triple_pinch, t).event_type == GestureEventType.NONE

    # Closed fist MUST NOT click or cycle!
    t += 0.70
    for _ in range(6):
        t += 0.033
        assert rec.update(fist, t).event_type == GestureEventType.NONE


def test_post_pinch_click_guard_prevents_accidental_click() -> None:
    cfg = InteractionSettings(
        pinch_close_ratio=0.37,
        pinch_open_ratio=0.45,
        pinch_hold_frames=1,
        pinch_cooldown_ms=100.0,
        post_pinch_click_guard_ms=500.0,
        finger_click_hold_frames=2,
    )
    rec = GestureRecognizer(cfg)
    triple_pinch = _hand_pose(pinch_dist=0.03, index_tip_y=0.44, others_curled=True)
    triple_pinch[4] = (0.45, 0.45, 0.0)
    triple_pinch[8] = (0.47, 0.44, 0.0)
    triple_pinch[12] = (0.48, 0.44, 0.0)
    t = 0.0
    assert rec.update(triple_pinch, t).event_type == GestureEventType.PINCH_CYCLE
    # Showing 1 finger or index pinch briefly right after releasing 3-finger pinch MUST NOT click.
    for _ in range(6):
        t += 0.04
        assert rec.update(_hand_pose(pinch_dist=0.16, index_tip_y=0.25), t).event_type == GestureEventType.NONE
    for _ in range(5):
        t += 0.03
        idx_only = _hand_pose(pinch_dist=0.03, index_tip_y=0.44, others_curled=True)
        idx_only[4] = (0.45, 0.45, 0.0)
        idx_only[8] = (0.47, 0.44, 0.0)
        idx_only[12] = (0.50, 0.28, 0.0)
        assert rec.update(idx_only, t).event_type == GestureEventType.NONE


def test_one_finger_single_click_and_two_finger_double_click_fire_once() -> None:
    cfg = InteractionSettings(
        one_finger_min_pinch_ratio=0.55,
        finger_click_hold_frames=4,
        finger_click_release_frames=2,
        click_cooldown_ms=250.0,
    )
    rec = GestureRecognizer(cfg)
    one_finger = _hand_pose(index_tip_y=0.25, others_curled=True, thumb_closed=True)
    two_fingers = _hand_pose(index_tip_y=0.25, others_curled=True, thumb_closed=True)
    two_fingers[12] = (0.50, 0.25, 0.0)  # middle finger extended too
    fist = _hand_pose(index_tip_y=0.62, others_curled=True, thumb_closed=True)

    t = 0.0
    # Hold strict 1 finger (only index open; thumb, middle, ring, pinky closed) -> fires ONCE on frame 4!
    events = []
    for _ in range(15):
        t += 0.033
        events.append(rec.update(one_finger, t).event_type)
    assert events.count(GestureEventType.SINGLE_CLICK) == 1
    assert events[3] == GestureEventType.SINGLE_CLICK
    assert GestureEventType.DOUBLE_CLICK not in events

    # Lower / close into fist to reset latch (must NOT falsely trigger PINCH_CYCLE!).
    t += 0.10
    assert rec.update(fist, t).event_type == GestureEventType.NONE
    t += 0.10
    assert rec.update(fist, t).event_type == GestureEventType.NONE

    # Brief 1-finger transition (2 frames) into 2 fingers -> ONLY DOUBLE_CLICK fires once!
    events2 = []
    for _ in range(2):
        t += 0.033
        events2.append(rec.update(one_finger, t).event_type)
    for _ in range(12):
        t += 0.033
        events2.append(rec.update(two_fingers, t).event_type)
    assert GestureEventType.SINGLE_CLICK not in events2
    assert events2.count(GestureEventType.DOUBLE_CLICK) == 1
    assert events2[5] == GestureEventType.DOUBLE_CLICK


def test_click_gestures_reject_open_thumb_and_half_open_fingers() -> None:
    cfg = InteractionSettings(
        one_finger_min_pinch_ratio=0.55,
        finger_click_hold_frames=3,
        finger_click_release_frames=2,
        click_cooldown_ms=100.0,
    )
    rec = GestureRecognizer(cfg)
    t = 0.0

    # "L" shape: index open + middle/ring/pinky closed, BUT thumb is splayed open -> MUST NOT click!
    l_shape = _hand_pose(pinch_dist=0.16, index_tip_y=0.25, others_curled=True, thumb_closed=False)
    for _ in range(8):
        t += 0.033
        ev = rec.update(l_shape, t)
        assert ev.event_type == GestureEventType.NONE
    assert "thumb" in rec.last_state_label.lower()

    # Half-open middle finger (dist(tip, wrist) ≈ 1.07 * dist(pip, wrist)) -> MUST NOT click!
    half_middle = _hand_pose(index_tip_y=0.25, others_curled=True, thumb_closed=True)
    half_middle[12] = (0.50, 0.495, 0.0)
    for _ in range(8):
        t += 0.033
        assert rec.update(half_middle, t).event_type == GestureEventType.NONE
    assert "middle" in rec.last_state_label.lower()

    # Ring finger slightly open -> MUST NOT click for 1-finger OR 2-finger!
    ring_open = _hand_pose(index_tip_y=0.25, others_curled=True, thumb_closed=True)
    ring_open[16] = (0.55, 0.48, 0.0)
    for _ in range(8):
        t += 0.033
        assert rec.update(ring_open, t).event_type == GestureEventType.NONE
    ring_open[12] = (0.50, 0.25, 0.0)  # 2 fingers + ring half-open
    for _ in range(8):
        t += 0.033
        assert rec.update(ring_open, t).event_type == GestureEventType.NONE

    # Pinky slightly open -> MUST NOT click!
    pinky_open = _hand_pose(index_tip_y=0.25, others_curled=True, thumb_closed=True)
    pinky_open[20] = (0.60, 0.48, 0.0)
    for _ in range(8):
        t += 0.033
        assert rec.update(pinky_open, t).event_type == GestureEventType.NONE

    # 2 fingers + thumb splayed open -> MUST NOT double-click!
    two_thumb_open = _hand_pose(pinch_dist=0.16, index_tip_y=0.25, others_curled=True, thumb_closed=False)
    two_thumb_open[12] = (0.50, 0.25, 0.0)
    for _ in range(8):
        t += 0.033
        assert rec.update(two_thumb_open, t).event_type == GestureEventType.NONE


def test_open_hand_gesture_unlocks_and_fist_locks_cleanly() -> None:
    cfg = InteractionSettings(open_hand_hold_frames=2, open_hand_release_frames=2, pinch_open_ratio=0.45)
    rec = GestureRecognizer(cfg)
    # Full open palm: index + middle + ring + pinky ALL extended, thumb separated.
    open_palm = _hand_pose(pinch_dist=0.16, index_tip_y=0.25, others_curled=False)
    # Closed fist: all fingers curled.
    fist = _hand_pose(pinch_dist=0.12, index_tip_y=0.62, others_curled=True)
    # 2 fingers only MUST NOT unlock cursor!
    two_fingers = _hand_pose(pinch_dist=0.16, index_tip_y=0.25, others_curled=True)
    two_fingers[12] = (0.50, 0.25, 0.0)

    t = 0.0
    assert rec.update(two_fingers, t).move_cursor_active is False
    t += 0.033
    assert rec.update(two_fingers, t).move_cursor_active is False

    t += 0.033
    assert rec.update(open_palm, t).move_cursor_active is False
    t += 0.033
    ev = rec.update(open_palm, t)
    assert ev.move_cursor_active is True
    assert ev.event_type == GestureEventType.NONE
    assert "OPEN HAND" in ev.debug_state

    # Closing into a fist locks the cursor cleanly after release debounce.
    t += 0.033
    assert rec.update(fist, t).move_cursor_active is True
    t += 0.033
    assert rec.update(fist, t).move_cursor_active is False


def test_element_dedupe_drops_patternless_wrappers_and_numbers_all_rows() -> None:
    raw = [
        # Wide static Chromium markdown <li> wrappers (no UIA pattern)
        ("Commit: ac6a68b — Add hybrid MobileOne-S0...", "ListItem", 501, 504, 991, 544),
        ("Tracking & gaze: tracking/init.py, ...", "ListItem", 536, 629, 991, 689),
        ("App, UI & interaction: main.py, ...", "ListItem", 536, 728, 991, 788),
        # Compact legacy Win32 row with no pattern & no children -> kept!
        ("Open File", "ListItem", 540, 560, 660, 584),
        # Real clickable child buttons spanning compact 20px rows
        ("tracking/init.py", "Button", 628, 629, 739, 649),
        ("tracking/eye_tracker.py", "Button", 744, 629, 891, 649),
        ("tracking/face_tracker.py", "Button", 536, 649, 687, 669),
        ("tracking/gaze_estimator.py", "Button", 692, 649, 861, 669),
        ("tracking/pipeline.py", "Button", 536, 669, 666, 689),
        ("main.py", "Button", 655, 728, 719, 748),
        ("ui/dashboard.py", "Button", 724, 728, 834, 748),
        # Out-of-circle button sitting inside the last wrapper -> excluded by region_filter
        ("far_away.py", "Button", 1100, 728, 1200, 748),
    ]
    flags = {
        (501, 504, 991, 544, "ListItem"): False,
        (536, 629, 991, 689, "ListItem"): False,
        (536, 728, 991, 788, "ListItem"): False,
        (540, 560, 660, 584, "ListItem"): False,
        (628, 629, 739, 649, "Button"): True,
        (744, 629, 891, 649, "Button"): True,
        (536, 649, 687, 669, "Button"): True,
        (692, 649, 861, 669, "Button"): True,
        (536, 669, 666, 689, "Button"): True,
        (655, 728, 719, 748, "Button"): True,
        (724, 728, 834, 748, "Button"): True,
        (1100, 728, 1200, 748, "Button"): True,
    }
    elems = _dedupe_and_sort(
        raw,
        cx=720,
        cy=660,
        max_elements=60,
        pattern_flags=flags,
        region_filter=lambda l, t, r, b: _circle_intersects_rect(720, 660, 180, l, t, r, b),
    )
    names = [e.name for e in elems]
    assert names == [
        "Open File",
        "tracking/init.py",
        "tracking/eye_tracker.py",
        "tracking/face_tracker.py",
        "tracking/gaze_estimator.py",
        "tracking/pipeline.py",
        "main.py",
        "ui/dashboard.py",
    ]
    assert [e.element_id for e in elems] == list(range(1, 9))


def test_element_dedupe_keeps_compact_desktop_icon_tiles_without_patterns() -> None:
    raw = [
        # Windows Desktop icon ListItems (~94x107 px) with pattern_flags=False (e.g. fallback BFS).
        ("DaVinci Resolve", "ListItem", 12, 390, 106, 497),
        ("uTorrent Web", "ListItem", 232, 390, 326, 477),
        # Tall/wide static Chromium markdown bullet row with no pattern -> still dropped.
        ("Static markdown paragraph row", "ListItem", 500, 390, 990, 450),
        # Unnamed pattern-less ListItem -> still dropped.
        ("", "ListItem", 120, 390, 210, 480),
        # Moderately wide pattern-less ListItem (>160 px wide, >46 px tall) -> still dropped.
        ("Wide non-icon row", "ListItem", 12, 500, 212, 560),
    ]
    flags = {
        (12, 390, 106, 497, "ListItem"): False,
        (232, 390, 326, 477, "ListItem"): False,
        (500, 390, 990, 450, "ListItem"): False,
        (120, 390, 210, 480, "ListItem"): False,
        (12, 500, 212, 560, "ListItem"): False,
    }
    elems = _dedupe_and_sort(raw, cx=240, cy=405, max_elements=60, pattern_flags=flags)
    # Center y: uTorrent Web = 433.5 (18 px bucket 24), DaVinci Resolve = 443.5 (bucket 25).
    assert [e.name for e in elems] == ["uTorrent Web", "DaVinci Resolve"]
    assert [e.element_id for e in elems] == [1, 2]



def test_discovery_overlay_places_non_overlapping_numbered_badges() -> None:
    from PySide6.QtCore import QRectF
    from PySide6.QtWidgets import QApplication
    from config.settings import ScreenInfo
    from overlay.discovery_overlay import DiscoveryRingOverlay

    _app = QApplication.instance() or QApplication([])
    screen = ScreenInfo(
        name="TEST",
        logical_x=0,
        logical_y=0,
        logical_width=1536,
        logical_height=864,
        physical_width=1920,
        physical_height=1080,
        device_pixel_ratio=1.25,
    )
    ov = DiscoveryRingOverlay(screen)
    ov.resize(400, 400)
    placed: list[QRectF] = []
    # Two adjacent buttons sharing almost the same top-left corner + a 2-digit badge.
    b1 = ov._place_badge(QRectF(50, 50, 100, 20), 1, placed, selected=False)
    b2 = ov._place_badge(QRectF(52, 52, 100, 20), 2, placed, selected=False)
    b12 = ov._place_badge(QRectF(54, 54, 100, 20), 12, placed, selected=False)
    assert not b1.intersects(b2)
    assert not b1.intersects(b12)
    assert not b2.intersects(b12)
    assert b12.width() > b1.width()


def test_probe_offsets_and_click_executor_dry_run() -> None:
    from interaction.element_detector import ElementDetector

    det = ElementDetector()
    circle_pts = det._probe_offsets(500.0, 500.0, 140.0, None)
    assert len(circle_pts) == 9
    cell_pts = det._probe_offsets(720.0, 675.0, 275.0, (480, 540, 960, 810))
    assert len(cell_pts) == 9

    ex_off = ClickExecutor(enabled=False, dry_run=True)
    assert ex_off.click(100, 200) is False
    assert ex_off.history == []

    ex_on = ClickExecutor(enabled=True, dry_run=True)
    assert ex_on.click(300, 400, double=False) is True
    assert ex_on.click(300, 400, double=True) is True
    assert ex_on.history == [("click", 300.0, 400.0), ("double_click", 300.0, 400.0)]


def test_two_hand_start_detector_requires_consecutive_frames_and_respects_disarm() -> None:
    det = TwoHandStartDetector(hold_frames=3)
    # 1 hand or brief 2-hand glitch must not start tracking.
    assert det.update(1, 0.0) is False
    assert det.update(2, 0.1) is False
    assert det.update(2, 0.2) is False
    assert det.update(1, 0.3) is False
    # 3 consecutive frames with 2 hands -> triggers once!
    assert det.update(2, 0.4) is False
    assert det.update(2, 0.5) is False
    assert det.update(2, 0.6) is True
    # Holding 2 hands continuously must NOT re-trigger.
    assert det.update(2, 0.7) is False
    assert det.update(2, 0.8) is False
    # Disarm window (after stopping tracking) blocks re-triggering until elapsed.
    det.disarm_until(3.0)
    assert det.update(2, 1.0) is False
    assert det.update(2, 2.5) is False
    assert det.update(2, 2.9) is False
    assert det.update(2, 3.1) is False
    assert det.update(2, 3.2) is False
    assert det.update(2, 3.3) is True


def test_two_open_hand_stop_requires_release_and_hold_duration() -> None:
    open_palm = _hand_pose(pinch_dist=0.16, index_tip_y=0.25, others_curled=False)
    closed_fist = _hand_pose(pinch_dist=0.12, index_tip_y=0.62, others_curled=True)
    assert is_open_hand_pose(open_palm, 0.45) is True
    assert is_open_hand_pose(closed_fist, 0.45) is False

    # Simulate starting via 2 open hands: must lower/close hands before 2 open hands can stop.
    stopper = TwoHandStartDetector(hold_frames=4, min_hold_sec=0.50)
    stopper.disarm_until(2.0, require_release=True)
    # Still holding 2 open hands past cooldown -> MUST NOT trigger stop!
    for i in range(40):
        assert stopper.update(2, 0.1 * i) is False
    # Lower hands -> clears release latch.
    assert stopper.update(0, 4.1) is False
    # Show 2 open hands again -> needs BOTH >= 4 frames AND >= 0.50 s hold.
    assert stopper.update(2, 4.2) is False
    assert stopper.update(2, 4.3) is False
    assert stopper.update(2, 4.4) is False
    assert stopper.update(2, 4.5) is False  # 4 frames, only 0.30 s elapsed
    assert stopper.update(2, 4.6) is False  # 0.40 s elapsed
    assert stopper.update(2, 4.75) is True  # 0.55 s elapsed -> stops once!
    assert stopper.update(2, 4.85) is False
