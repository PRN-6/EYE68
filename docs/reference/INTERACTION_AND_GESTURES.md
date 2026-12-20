# Interaction, Discovery Ring & Hand Gestures Reference

Documents the Phase 2 interaction pipeline across `tracking/hand_tracker.py`, `interaction/`, and `overlay/discovery_overlay.py`.

## 1. Batched UI Element Discovery (`interaction/element_detector.py`)

Runs on a dedicated background COM/UIA thread (`EYE68-UIADetector`) using `uiautomation` + `comtypes` inside `UIAutomationInitializerInThread()`, superseding stale unstarted scan requests automatically.

- **Trigger:** When the virtual cursor locks (after `ring_appear_delay_ms = 160 ms`), when a Grid Mode cell is selected, or when pinching with no active elements.
- **Fast batched scanning (`_scan_windows_batched`):**
  1. Uses `_probe_offsets()` across the ring or clipped grid cell to identify up to 3 top-level windows underneath using `win32gui.GetAncestor(hwnd, GA_ROOT)` (with a `64`-hop UIA parent-walk fallback when `NativeWindowHandle == 0`).
  2. Resolves Windows Desktop shell hits (`Progman`, `WorkerW`, `SHELLDLL_DefView`, `#32769`) and empty probe results directly to the active desktop `SysListView32` via `_find_desktop_listview_hwnd()`, while explicitly skipping `#32769` and bare desktop containers from `FindAllBuildCache`.
  3. Executes a **single cross-process `FindAllBuildCache`** per window (caching `BoundingRectangle` + control metadata) instead of slow recursive per-node RPC calls.
  4. **Strict Grid Mode cell ownership (`clip_rect`):** requires each element's center `(ecx, ecy)` to fall strictly inside `[cl, cr) × [ct, cb)` so neighboring cell controls never bleed in.
  5. **Foreground change & empty retry (`main.py`):** tracks `_last_scan_fg_hwnd` (ignoring EYE68's own PID) to re-scan the active cell after minimizing or switching windows, plus a single `0.65 s` retry if a Grid Mode scan returns `0` elements during an in-flight window/desktop animation.
- **Interactive controls:** `Button`, `CheckBox`, `ComboBox`, `Edit`, `Hyperlink`, `ListItem`, `MenuItem`, `RadioButton`, `TabItem`, `TreeItem`, `SplitButton`, `HeaderItem`, `DataItem`, `Spinner`, `Slider`, plus named elements exposing `InvokePattern`, `SelectionItemPattern`, `TogglePattern`, or `ExpandCollapsePattern`.
- **Filtering, dedupe & ordering:**
  - Excludes EYE68's own PID, offscreen/disabled controls, tiny/oversized containers, and patternless wide/tall static wrapper rows (exempting compact named icon tiles `w ≤ 160`, `h ≤ 140` such as Windows Desktop icons).
  - Deduplicates overlapping rects (innermost/smaller control wins; duplicate if center dist `≤ 6 px` or IoU `> 0.72`; drops enclosing containers when `cand_area > ex_area * 1.25` and containment `≥ 0.72`).
  - Numbers all kept elements in reading order up to `max_detected_elements` (`60` free ring; `max(60, max_elements_per_cell=80)` in Grid Mode).

## 2. Hand Tracking Worker (`tracking/hand_tracker.py`)

- Shares `CameraCapture` directly with `TrackingPipeline` (single webcam open).
- Runs offline MediaPipe `HandLandmarker` (`models/hand_landmarker.task`, `num_hands=2`, `VIDEO` mode), emitting `hand_count` and `open_hand_count` on `HandSnapshot` while running single-hand gestures on `res.hand_landmarks[0]`.
- Supports `set_standby_only(bool)` so idle standby watches for **2 hands** at a lighter cadence (skipping 2 of 3 frames when no hand is visible, `~10 Hz` on a 30 FPS camera) without running single-hand gestures or queuing events.
- Downscales frames to max width `640` and throttles to `~15 Hz` when tracking with no hand visible.
- Reuses `_ensure_mediapipe_drawing_stub()` so standalone builds work without `matplotlib`.

## 3. Gesture State Machine (`interaction/gesture_controller.py`)

Distances are normalized by `hand_scale = dist(wrist[0], middle_mcp[9])` for camera-distance invariance. Click poses are hold-debounced and latched with **no delayed double-click timer** (`flush_timers()` is a no-op). `TwoHandStartDetector` manages 2-hand start and 2-open-hand stop toggling with `hold_frames`, `min_hold_sec`, and release-latched `disarm_until()`.

| Gesture | Detection Rule | Output | Action |
| --- | --- | --- | --- |
| **2 hands (standby)** | `hand_count >= 2` for `two_hand_start_hold_frames = 4` consecutive snapshots (`two_hand_start_enabled = True`) | Start trigger | Transitions smoothly from `STANDBY (2 HANDS)` into `start_tracking()` without reopening the webcam. |
| **2 open hands (tracking)** | `open_hand_count >= 2` (`is_open_hand_pose`) for `5` frames **and** `≥ 0.55 s` (after `2.0 s` release-latched cooldown) | Stop trigger | Returns tracking to `STANDBY (2 HANDS)` without bounce. (`Ctrl+Alt+Shift+E` and errors hard-stop and release the camera.) |
| **1 open hand** | All 4 fingers extended & `pinch_ratio >= 0.45` (`hold=2`, `release=2` frames) | `move_cursor_active = True` | Unlocks eye-gaze steering; latches clicks & blocks pinch/click poses while active. Fist or lowering hand locks at `0.00 px` shake. |
| **3-finger pinch (thumb + index + middle)** | Both `index` and `middle` tips `≤ 0.37 × hand_scale` from thumb for `2` frames, `not fist_pose`, `not (idx_closed and mid_closed)`; stays latched until **both** open `≥ 0.45` (`260 ms` cooldown) | `PINCH_CYCLE` | Advances strictly **one** detected element per deliberate pinch and calls `snap_to_element()`. Lifting middle early cannot click. |
| **Thumb + index pinch (middle apart)** | `dist(thumb[4], index[8]) / hand_scale <= 0.37` **and** `middle_pinch_ratio >= max(0.45, 0.37 + 0.14)` (`0.51`) for `max(4, pinch_hold_frames + 2) = 4` frames, `not fist_pose` (`open >= 0.45`, `500 ms` click cooldown) | `SINGLE_CLICK` | Calls `ClickExecutor.click(tx, ty, double=False)` **strictly once per pinch**. Staggered 3-finger pinches cancel click buildup cleanly. |
| **1 finger (index only)** | Index extended, **thumb, middle, ring, and pinky ALL closed** (`_is_thumb_closed`, `_is_finger_closed`), `pinch_ratio >= 0.56`, outside both `550 ms` release guards, held for `5` frames *(kept active alongside index pinch)* | `SINGLE_CLICK` | Calls `ClickExecutor.click(tx, ty, double=False)` **once per hold**; resets after `3` neutral frames (`500 ms` cooldown). |
| **2 fingers (index + middle)** | Index & middle extended, **thumb, ring, and pinky ALL closed**, `pinch_ratio >= 0.56`, outside both `550 ms` release guards, held for `5` frames | `DOUBLE_CLICK` | Calls `ClickExecutor.click(tx, ty, double=True)` **once per hold**; resets after `3` neutral frames (`500 ms` cooldown). |

Additional safeguards:
- Separate `post_pinch_click_guard_ms` (`550 ms`) release guards for 3-finger cycle pinch and index-only click pinch block cross-triggers (cycle→click or click→cycle) and stray 1-/2-finger pose clicks.
- `fist_pose` (`_is_finger_closed` on all 4 fingers) prevents closing into a fist from firing either pinch; `not (idx_closed and mid_closed)` prevents tucked-finger fists from cycling.
- Mid-transition open palm (`is_open_hand_pose`) clears click streaks so raising or lowering an open hand never fires a stray 1-/2-finger click.

## 4. Discovery Ring Overlay (`overlay/discovery_overlay.py`)

- Frameless, transparent, topmost, click-through, tool-window, no-activate Win32 overlay sized tightly around the ring/cell and element boxes.
- Draws optional outer dashed circle / radar sweep (`set_show_circle(visible)`), **non-overlapping numbered badges**, highlighted pill label anchored snugly below the active grid cell (`clip_rect_phys`) or ring (`idx-pinch/1-finger=click  2-finger=double` / `Pinch thumb+index+middle to cycle`), and expanding single/double-click ripple (`0.45 s`).

## 5. Isolated Click Execution (`interaction/click_executor.py`)

- **Sole module** permitted to invoke Win32 `SendInput` (enforced by `tests/test_overlay_and_safety.py`).
- Maps physical screen coordinates across multi-monitor virtual desktop bounds (`SM_XVIRTUALSCREEN`, `SM_YVIRTUALSCREEN`, `SM_CXVIRTUALSCREEN`, `SM_CYVIRTUALSCREEN`) to `[0, 65535]`.
- Checks `SendInput` return values and issues a best-effort left-button release fallback if Windows rejects a combined event.
- Toggleable at runtime via dashboard Settings (**Allow gesture clicks in Windows**) and system tray (`Enable Click Actions`); supports `dry_run=True` for safe testing.

## 6. Key `InteractionSettings` Defaults (`config/settings.py`)

| Setting | Default | Notes |
| --- | ---: | --- |
| `enable_discovery_ring` | `True` | Scan controls when locked or in Grid Mode |
| `show_circle` | `False` | Hidden by default; toggleable in Controls, Settings & tray (`Show Circle`) |
| `ring_appear_delay_ms` / `ring_radius_px` | `160.0` / `140` | Dwell delay & circle radius (physical px) |
| `max_detected_elements` | `60` | Free-ring element cap (`max_elements_per_cell=80` in Grid Snap mode) |
| `enable_hand_gestures` / `enable_click_actions` | `True` / `False` | Windows clicks default OFF for new configs; both toggleable in UI/tray |
| `two_hand_start_enabled` / `two_hand_start_hold_frames` | `True` / `4` | Auto-start on 2 hands in standby & stop on 2 open hands while tracking |
| `open_hand_hold_frames` / `release_frames` | `2` / `2` | Debounce for open-hand move gate |
| `pinch_close_ratio` / `pinch_open_ratio` | `0.37` / `0.45` | Shared pinch hysteresis (index-only & 3-finger pinch) |
| `pinch_hold_frames` / `pinch_cooldown_ms` | `2` / `260.0` | 3-finger pinch debounce/cooldown (`max(4, hold+2)=4` for index-only click) |
| `pinch_repeat_hold_ms` | `0.0` | Strictly 1 element per deliberate 3-finger pinch |
| `post_pinch_click_guard_ms` | `550.0` | Mutual post-pinch guard after 3-finger or index-only pinch/release |
| `one_finger_min_pinch_ratio` | `0.56` | Minimum thumb separation for 1-/2-finger clicks |
| `finger_click_hold_frames` / `release_frames` | `5` / `3` | Hold-debounce & neutral-reset frame counts |
| `click_cooldown_ms` | `500.0` | Minimum interval between clicks (index pinch, 1-finger, 2-finger) |
