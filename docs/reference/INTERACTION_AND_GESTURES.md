# Interaction, Discovery Ring & Hand Gestures Reference

Documents the Phase 2 interaction pipeline introduced across `tracking/hand_tracker.py`, `interaction/`, and `overlay/discovery_overlay.py`.

## 1. Circular UI Element Discovery (`interaction/element_detector.py`)

Runs on a dedicated background COM/UIA thread (`EYE68-UIADetector`) using `uiautomation` + `comtypes` inside `UIAutomationInitializerInThread()`, superseding stale unstarted scan requests automatically.

- **Trigger:** When the virtual cursor settles into fixation-lock (after `ring_appear_delay_ms = 160 ms`) or when the user pinches with no active elements.
- **Interactive UIA control types scanned:** `Button`, `CheckBox`, `ComboBox`, `Edit`, `Hyperlink`, `ListItem`, `MenuItem`, `RadioButton`, `TabItem`, `TreeItem`, `SplitButton`, `Tab`, plus named controls advertising `InvokePattern`.
- **Probing strategy:**
  1. Direct `ControlFromPoint` radial grid: center + 4 cardinal probes at `0.48 * radius` + 4 diagonal probes at `0.80 * radius`.
  2. Walks up up to 3 parents to hit an interactive ancestor and caches local container ancestors (≤ `1400 × 900 px`).
  3. Bounded BFS (`depth < 4`, `max_nodes = 140`, time-bounded `~280 ms`) inside up to 4 containers to catch small icons/links between probes.
- **Filtering & sorting:**
  - Ignores EYE68's own PID, offscreen/disabled controls, tiny (`< 12 px`) or huge (`> 900 × 450 px`) boxes.
  - Deduplicates overlapping rectangles (innermost/smallest box wins; duplicate if center dist `≤ 10 px` or IoU `> 0.72`).
  - Sorts by Euclidean distance from ring center, capped at `max_detected_elements` (`12`), assigned 1-based `element_id`.

## 2. Hand Tracking Worker (`tracking/hand_tracker.py`)

- Shares `CameraCapture` directly with `TrackingPipeline` (single webcam open).
- Runs offline MediaPipe `HandLandmarker` (`models/hand_landmarker.task`, `num_hands=1`, `VIDEO` mode).
- Downscales frames to max width `640` for low CPU latency.
- Throttles inference to `~15 Hz` (skips every other frame) when no hand is currently visible.
- Publishes `HandSnapshot` and queues discrete `GestureEvent` objects drained by `Eye68Controller` on the main thread.

## 3. Gesture State Machine (`interaction/gesture_controller.py`)

Distances are normalized by `hand_scale = dist(wrist[0], middle_mcp[9])` for camera-distance invariance.

| Gesture | Detection Rule | Event | Action |
| --- | --- | --- | --- |
| **Pinch touch** | `dist(thumb_tip[4], index_tip[8]) / hand_scale <= 0.34` for `2` frames (`open >= 0.50`, `280 ms` cooldown) | `PINCH_CYCLE` | Cycles to next detected element and calls `snap_to_element()`. Holding pinch does not repeat. |
| **One-finger single tap** | Index extended, ≥2 others curled, `pinch_ratio >= 0.58`; downward tap (`vel >= 1.25` or `delta >= 0.19`); no 2nd tap within `420 ms` | `SINGLE_CLICK` | Calls `ClickExecutor.click(tx, ty, double=False)` (cooldown `500 ms`). |
| **One-finger double tap** | Second downward tap within `420 ms` double-click window | `DOUBLE_CLICK` | Calls `ClickExecutor.click(tx, ty, double=True)` (cooldown `500 ms`). |

Pinching cancels any pending single-click timer so cycling and clicking never collide.

## 4. Discovery Ring Overlay (`overlay/discovery_overlay.py`)

- Transparent, frameless, always-on-top, click-through, tool-window, no-activate Win32 overlay sized tightly around the ring, detected boxes, and labels.
- Displays dashed outer circle, rotating radar sweep while scanning, numbered `#D4FF00` bounding boxes, highlighted selected element with pill label (`id: name • ControlType`), and expanding single/double-click ripple (`0.45 s`).

## 5. Isolated Click Execution (`interaction/click_executor.py`)

- **Sole module** permitted to invoke Win32 `SendInput` (enforced by `tests/test_overlay_and_safety.py`).
- Maps physical screen coordinates across multi-monitor virtual desktop bounds (`SM_XVIRTUALSCREEN`, `SM_YVIRTUALSCREEN`, `SM_CXVIRTUALSCREEN`, `SM_CYVIRTUALSCREEN`) to `[0, 65535]`.
- Gated by `InteractionSettings.enable_click_actions` (toggleable in dashboard Settings and system tray) and supports `dry_run=True` for safe testing.
- Gaze movement alone **never** moves or clicks the real Windows pointer.

## 6. Key `InteractionSettings` Defaults (`config/settings.py`)

| Setting | Default | Description |
| --- | ---: | --- |
| `enable_discovery_ring` | `True` | Show ring and run UIA element scan when locked |
| `ring_appear_delay_ms` | `160.0` | Dwell time after lock before scanning |
| `ring_radius_px` | `140` | Discovery circle radius (physical px) |
| `max_detected_elements` | `12` | Max controls highlighted inside ring |
| `enable_hand_gestures` | `True` | Enable `HandTrackerWorker` gesture loop |
| `enable_click_actions` | `True` | Allow `ClickExecutor` to dispatch `SendInput` clicks |
| `pinch_close_ratio` / `pinch_open_ratio` | `0.34` / `0.50` | Pinch hysteresis thresholds |
| `pinch_hold_frames` / `pinch_cooldown_ms` | `2` / `280.0` | Pinch debounce & cooldown |
| `one_finger_min_pinch_ratio` | `0.58` | Prevents pinch motions triggering taps |
| `one_finger_tap_velocity` / `delta` | `1.25` / `0.19` | Downward tap trigger thresholds |
| `double_click_window_ms` / `click_cooldown_ms` | `420.0` / `500.0` | Single vs double click timing |
