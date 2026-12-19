# Interaction, Discovery Ring & Hand Gestures Reference

Documents the Phase 2 interaction pipeline across `tracking/hand_tracker.py`, `interaction/`, and `overlay/discovery_overlay.py`.

## 1. Batched UI Element Discovery (`interaction/element_detector.py`)

Runs on a dedicated background COM/UIA thread (`EYE68-UIADetector`) using `uiautomation` + `comtypes` inside `UIAutomationInitializerInThread()`, superseding stale unstarted scan requests automatically.

- **Trigger:** When the virtual cursor locks (after `ring_appear_delay_ms = 160 ms`), when a Grid Mode cell is selected, or when pinching with no active elements.
- **Fast batched scanning (`_scan_windows_batched`):**
  1. Uses `_probe_offsets()` across the ring or clipped grid cell to identify up to 3 top-level windows underneath.
  2. Executes a **single cross-process `FindAllBuildCache`** per window (caching `BoundingRectangle` + control metadata) instead of slow recursive per-node RPC calls.
  3. **Strict Grid Mode cell ownership (`clip_rect`):** requires each element's center `(ecx, ecy)` to fall strictly inside `[cl, cr) × [ct, cb)` so neighboring cell controls never bleed in.
- **Interactive controls:** `Button`, `CheckBox`, `ComboBox`, `Edit`, `Hyperlink`, `ListItem`, `MenuItem`, `RadioButton`, `TabItem`, `TreeItem`, `SplitButton`, `Tab`, plus named elements exposing `InvokePattern`.
- **Filtering, dedupe & ordering:**
  - Excludes EYE68's own PID, offscreen/disabled controls, tiny/oversized containers, and patternless wrapper containers.
  - Deduplicates overlapping rects (innermost/smaller control wins; duplicate if center dist `≤ 6 px` or IoU `> 0.72`; drops enclosing containers when `cand_area > ex_area * 1.25` and containment `≥ 0.72`).
  - Numbers all kept elements in reading order up to `max_detected_elements` (`60` free ring; `max(60, max_elements_per_cell=80)` in Grid Mode).

## 2. Hand Tracking Worker (`tracking/hand_tracker.py`)

- Shares `CameraCapture` directly with `TrackingPipeline` (single webcam open).
- Runs offline MediaPipe `HandLandmarker` (`models/hand_landmarker.task`, `num_hands=1`, `VIDEO` mode).
- Downscales frames to max width `640` and throttles to `~15 Hz` when no hand is visible.
- Reuses `_ensure_mediapipe_drawing_stub()` so standalone builds work without `matplotlib`.

## 3. Gesture State Machine (`interaction/gesture_controller.py`)

Distances are normalized by `hand_scale = dist(wrist[0], middle_mcp[9])` for camera-distance invariance. As of `d35edbb`, click poses are hold-debounced and latched with **no delayed double-click timer** (`flush_timers()` is a no-op).

| Gesture | Detection Rule | Output | Action |
| --- | --- | --- | --- |
| **Open hand** | All 4 fingers extended & `pinch_ratio >= 0.45` (`hold=2`, `release=2` frames) | `move_cursor_active = True` | Unlocks eye-gaze steering; latches clicks & blocks pinch/click poses while active. Fist or lowering hand locks at `0.00 px` shake. |
| **Pinch touch** | `dist(thumb[4], index[8]) / hand_scale <= 0.37` for `2` frames (`open >= 0.45`, `260 ms` cooldown, `repeat_hold_ms=0.0`) | `PINCH_CYCLE` | Advances strictly **one** detected element per deliberate pinch and calls `snap_to_element()`. |
| **1 finger (index only)** | Index extended, middle/ring/pinky curled, `pinch_ratio >= 0.56`, outside `550 ms` post-pinch guard, held for `finger_click_hold_frames = 5` frames | `SINGLE_CLICK` | Calls `ClickExecutor.click(tx, ty, double=False)` **once per hold**; resets after `3` neutral frames (`500 ms` cooldown). |
| **2 fingers (index + middle)** | Index & middle extended, ring/pinky curled, `pinch_ratio >= 0.56`, outside `550 ms` post-pinch guard, held for `finger_click_hold_frames = 5` frames | `DOUBLE_CLICK` | Calls `ClickExecutor.click(tx, ty, double=True)` **once per hold**; resets after `3` neutral frames (`500 ms` cooldown). |

Additional safeguards:
- Both pinch press **and** pinch release reset `post_pinch_click_guard_ms` (`550 ms`).
- Mid-transition open palm (`open_hand_pose`) clears click streaks so raising or lowering an open hand never fires a stray 1-/2-finger click.

## 4. Discovery Ring Overlay (`overlay/discovery_overlay.py`)

- Frameless, transparent, topmost, click-through, tool-window, no-activate Win32 overlay sized tightly around the ring/cell and element boxes.
- Draws optional outer dashed circle / radar sweep (`set_show_circle(visible)`), **non-overlapping numbered badges**, highlighted pill label anchored snugly below the active grid cell (`clip_rect_phys`) or ring (`1-finger=click  2-finger=double`), and expanding single/double-click ripple (`0.45 s`).

## 5. Isolated Click Execution (`interaction/click_executor.py`)

- **Sole module** permitted to invoke Win32 `SendInput` (enforced by `tests/test_overlay_and_safety.py`).
- Maps physical screen coordinates across multi-monitor virtual desktop bounds (`SM_XVIRTUALSCREEN`, `SM_YVIRTUALSCREEN`, `SM_CXVIRTUALSCREEN`, `SM_CYVIRTUALSCREEN`) to `[0, 65535]`.
- Toggleable at runtime via dashboard Settings and system tray (`Enable Click Actions`); supports `dry_run=True` for safe testing.

## 6. Key `InteractionSettings` Defaults (`config/settings.py`)

| Setting | Default | Notes |
| --- | ---: | --- |
| `enable_discovery_ring` | `True` | Scan controls when locked or in Grid Mode |
| `show_circle` | `False` | Hidden by default; toggleable in Controls, Settings & tray (`Show Circle`) |
| `ring_appear_delay_ms` / `ring_radius_px` | `160.0` / `140` | Dwell delay & circle radius (physical px) |
| `max_detected_elements` | `60` | Free-ring element cap (`max_elements_per_cell=80` in Grid Snap mode) |
| `enable_hand_gestures` / `enable_click_actions` | `True` / `True` | Both toggleable in UI/tray |
| `open_hand_hold_frames` / `release_frames` | `2` / `2` | Debounce for open-hand move gate |
| `pinch_close_ratio` / `pinch_open_ratio` | `0.37` / `0.45` | Pinch hysteresis |
| `pinch_hold_frames` / `pinch_cooldown_ms` | `2` / `260.0` | Debounce & cooldown |
| `pinch_repeat_hold_ms` | `0.0` | Strictly 1 element per deliberate pinch |
| `post_pinch_click_guard_ms` | `550.0` | Blocks accidental clicks after pinch/release |
| `one_finger_min_pinch_ratio` | `0.56` | Minimum thumb separation for 1-/2-finger clicks |
| `finger_click_hold_frames` / `release_frames` | `5` / `3` | Hold-debounce & neutral-reset frame counts |
| `click_cooldown_ms` | `500.0` | Minimum interval between clicks |
