# Interaction, Discovery Ring & Hand Gestures Reference

Documents the Phase 2 interaction pipeline across `tracking/hand_tracker.py`, `interaction/`, and `overlay/discovery_overlay.py`.

## 1. Batched UI Element Discovery (`interaction/element_detector.py`)

Runs on a dedicated background COM/UIA thread (`EYE68-UIADetector`) using `uiautomation` + `comtypes` inside `UIAutomationInitializerInThread()`, superseding stale unstarted scan requests automatically.

- **Trigger:** When the virtual cursor locks (after `ring_appear_delay_ms = 160 ms`), when a Grid Mode cell is selected, or when pinching with no active elements.
- **Fast batched scanning (`_scan_windows_batched`):**
  1. Uses `_probe_offsets()` across the ring or clipped grid cell to identify up to 3 top-level windows underneath.
  2. Executes a **single cross-process `FindAllBuildCache`** per window (caching `BoundingRectangle` + control metadata) instead of slow recursive per-node RPC calls.
  3. Supports optional `clip_rect` for Grid Mode full-cell scanning (`GridSettings.scan_full_cell = True`).
- **Interactive controls:** `Button`, `CheckBox`, `ComboBox`, `Edit`, `Hyperlink`, `ListItem`, `MenuItem`, `RadioButton`, `TabItem`, `TreeItem`, `SplitButton`, `Tab`, plus named elements exposing `InvokePattern`.
- **Filtering, dedupe & ordering:**
  - Excludes EYE68's own PID, offscreen/disabled controls, tiny/oversized containers, and patternless wrapper containers.
  - Deduplicates overlapping rects (innermost/smaller control wins; duplicate if center dist `≤ 6 px` or IoU `> 0.72`; drops enclosing containers when `cand_area > ex_area * 1.25` and containment `≥ 0.72`).
  - Numbers all kept elements in clean reading order up to `max_detected_elements` (`60`).

## 2. Hand Tracking Worker (`tracking/hand_tracker.py`)

- Shares `CameraCapture` directly with `TrackingPipeline` (single webcam open).
- Runs offline MediaPipe `HandLandmarker` (`models/hand_landmarker.task`, `num_hands=1`, `VIDEO` mode).
- Downscales frames to max width `640` and throttles to `~15 Hz` when no hand is visible.
- Reuses `_ensure_mediapipe_drawing_stub()` so standalone builds work without `matplotlib`.

## 3. Gesture State Machine (`interaction/gesture_controller.py`)

Distances are normalized by `hand_scale = dist(wrist[0], middle_mcp[9])` for camera-distance invariance.

| Gesture | Detection Rule | Output | Action |
| --- | --- | --- | --- |
| **Open hand** | All 4 fingers extended & `pinch_ratio >= 0.45` (`hold=2`, `release=2` frames) | `move_cursor_active = True` | Unlocks eye-gaze steering; blocks pinch/click gestures while active. Fist or lowering hand locks at `0.00 px` shake. |
| **Pinch touch** | `dist(thumb[4], index[8]) / hand_scale <= 0.37` for `2` frames (`open >= 0.45`, `260 ms` cooldown, `repeat_hold_ms=0.0`) | `PINCH_CYCLE` | Advances strictly **one** detected element per deliberate pinch and calls `snap_to_element()`. |
| **One-finger single tap** | Index extended, ≥2 others curled, `pinch_ratio >= 0.56`, outside `550 ms` post-pinch guard; downward tap (`vel >= 1.25` or `delta >= 0.19`); no 2nd tap in `420 ms` | `SINGLE_CLICK` | Calls `ClickExecutor.click(tx, ty, double=False)` (`500 ms` cooldown). |
| **One-finger double tap** | Second downward tap inside `420 ms` window | `DOUBLE_CLICK` | Calls `ClickExecutor.click(tx, ty, double=True)` (`500 ms` cooldown). |

Both pinch press **and** pinch release reset the `post_pinch_click_guard_ms` (`550 ms`) window so releasing a pinch never triggers an accidental click.

## 4. Discovery Ring Overlay (`overlay/discovery_overlay.py`)

- Frameless, transparent, topmost, click-through, tool-window, no-activate Win32 overlay sized tightly around the ring/cell and element boxes.
- Draws dashed outer circle (or radar sweep while scanning), **non-overlapping numbered badges** for dense rows, highlighted pill label for the selected element, and expanding single/double-click ripple (`0.45 s`).

## 5. Isolated Click Execution (`interaction/click_executor.py`)

- **Sole module** permitted to invoke Win32 `SendInput` (enforced by `tests/test_overlay_and_safety.py`).
- Maps physical screen coordinates across multi-monitor virtual desktop bounds (`SM_XVIRTUALSCREEN`, `SM_YVIRTUALSCREEN`, `SM_CXVIRTUALSCREEN`, `SM_CYVIRTUALSCREEN`) to `[0, 65535]`.
- Toggleable at runtime via dashboard Settings and system tray (`Enable Click Actions`); supports `dry_run=True` for safe testing.

## 6. Key `InteractionSettings` Defaults (`config/settings.py`)

| Setting | Default | Notes |
| --- | ---: | --- |
| `enable_discovery_ring` | `True` | Scan controls when locked or in Grid Mode |
| `ring_appear_delay_ms` / `ring_radius_px` | `160.0` / `140` | Dwell delay & circle radius (physical px) |
| `max_detected_elements` | `60` | Max numbered controls returned |
| `enable_hand_gestures` / `enable_click_actions` | `True` / `True` | Both toggleable in UI/tray |
| `open_hand_hold_frames` / `release_frames` | `2` / `2` | Debounce for open-hand move gate |
| `pinch_close_ratio` / `pinch_open_ratio` | `0.37` / `0.45` | Pinch hysteresis |
| `pinch_hold_frames` / `pinch_cooldown_ms` | `2` / `260.0` | Debounce & cooldown |
| `pinch_repeat_hold_ms` | `0.0` | Strictly 1 element per deliberate pinch |
| `post_pinch_click_guard_ms` | `550.0` | Blocks accidental clicks after pinch/release |
| `one_finger_min_pinch_ratio` | `0.56` | Minimum thumb separation for taps |
| `one_finger_tap_velocity` / `delta` | `1.25` / `0.19` | Downward tap trigger thresholds |
| `double_click_window_ms` / `click_cooldown_ms` | `420.0` / `500.0` | Single vs double click timing |
