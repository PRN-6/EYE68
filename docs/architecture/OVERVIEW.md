# System Architecture

EYE68 separates webcam capture, hybrid gaze inference, hand-gesture recognition, UI Automation element discovery, Jump-and-Park stabilization, optional Grid Mode, desktop shell integration, and UI rendering so no slow subsystem stalls tracking or responsiveness.

## High-Level Data Flow

```mermaid
flowchart LR
    Cam["Webcam (MSMF / DSHOW)"] --> Cap["camera/capture.py\nCameraCapture Thread\n(1-slot latest-frame mailbox)"]

    Cap -->|latest frame| Pipe["tracking/pipeline.py\nTrackingPipeline Worker"]
    Pipe --> Face["tracking/face_tracker.py\nFaceLandmarker (478 lms + blendshapes)"]
    Face --> Pose["tracking/head_pose.py\nHeadPoseEstimator"]
    Face --> Eyes["tracking/eye_tracker.py\nEyeTracker + Sub-pixel Pupil"]
    Pose --> Eyes
    Pose --> Gaze["tracking/gaze_estimator.py\nMobileOne-S0 ONNX Hybrid / Iris+BS"]
    Eyes --> Gaze
    Gaze --> Reg["calibration/regression.py\nFittedGazeModel + Drift Fix"]
    Reg --> Stab["filters/one_euro.py\nGazeStabilizer (Jump-and-Park)"]

    Cap -->|shared latest frame| Hand["tracking/hand_tracker.py\nHandTrackerWorker (num_hands=2)"]
    Hand --> Gest["interaction/gesture_controller.py\nGestureRecognizer + TwoHandStartDetector"]

    Stab -->|TrackingSnapshot| UI["main.py (60 Hz QTimer)\nEye68Controller"]
    Gest -->|GestureEvent / 2-Hand Toggle| UI
    UI <--> UIA["interaction/element_detector.py\nElementDetector (Batched UIA Thread)"]
    UI -->|opt-in click gesture| Click["interaction/click_executor.py\nClickExecutor (isolated SendInput)"]
    UI --> Dash["ui/dashboard.py\nDashboardWindow"]
    UI --> Ov["overlay/virtual_cursor.py\nVirtualCursorOverlay (#D4FF00)"]
    UI --> Ring["overlay/discovery_overlay.py\nDiscoveryRingOverlay"]
    UI --> Grid["overlay/grid_overlay.py\nGridOverlay (optional R×C)"]
    UI --> Cal["calibration/calibrator.py\nCalibrationWindow & Heatmap Dialog"]
    UI --> Acc["calibration/accuracy_test.py\nAccuracyTestWindow"]
    Shell["desktop/\nTray · Hotkey · SingleInstance · Startup"] --> UI
```

## Module Responsibilities

| Package / File | Thread | Responsibility |
| --- | --- | --- |
| `main.py` | Main (Qt) | Enables Per-Monitor V2 DPI awareness before `QApplication`, parses `--minimized`/`--self-test`/`--self-test-out`, sets up rotating logging, enforces single instance, coordinates pipeline, hand tracker, UIA detector, overlays (cursor, discovery ring, grid), tray, hotkey, and dashboard. |
| `config/paths.py` | Shared | Resolves read-only bundled assets (`face_landmarker.task`, `hand_landmarker.task`, `mobileone_s0_gaze.onnx`, icons, notices, `LICENSE`) across source, Nuitka (`__compiled__`), and PyInstaller (`sys._MEIPASS`), plus writable `%LOCALAPPDATA%\EYE68`. |
| `config/settings.py` | Shared | `APP_VERSION` (`0.1.0`), typed dataclasses (`Camera`, `Tracking`, `Filter`, `Interaction`, `Grid`, `Calibration`, `Overlay`, `Dashboard`, `Desktop`), dynamic model path resolution, and DPI-aware `ScreenInfo`. |
| `desktop/` | Main (Qt) | `single_instance.py` (mutex + IPC wake), `tray.py` (menu incl. `4×4 Grid Mode`, `Show Grid Overlay`, `Show Circle`, and `Enable Click Actions`), `hotkey.py` (`RegisterHotKey` kill-switch), `startup.py` (opt-in HKCU auto-start). |
| `camera/capture.py` | Capture thread | Auto-detects webcams, prefers MSMF on Windows, overwrites a single-slot mailbox with the newest frame, tracks actual camera FPS, handles reconnect backoff. |
| `tracking/face_tracker.py` | Worker thread | Runs MediaPipe `FaceLandmarker` (`VIDEO` mode) and installs `_ensure_mediapipe_drawing_stub()` when `matplotlib` is excluded. |
| `tracking/head_pose.py` | Worker thread | Screen-facing yaw/pitch/roll, normalized position, IOD scale, velocities; `cv2.solvePnP` fallback. |
| `tracking/eye_tracker.py` | Worker thread | Orthonormal eye-corner basis, bounded Timm & Barth sub-pixel pupil refinement, `eyeLook*` blendshape fusion, EAR + blendshape blink hysteresis, recovery cooldown, occlusion checks, confidence-weighted binocular fusion. |
| `tracking/gaze_estimator.py` | Worker thread | Pluggable `GazeBackend` ABC, registry, `IrisLandmarkGazeBackend` (15 features), and `MobileOneGazeHybridBackend` (19 features, Gaze360 ONNX via `CPUExecutionProvider`). `"auto"` resolves to hybrid when available. |
| `tracking/pipeline.py` | Worker thread | Connects capture → tracking → regression → stabilizer; exposes `camera`, `snap_to_element()`, and `release_element_lock()`. |
| `tracking/hand_tracker.py` | Hand thread | Shares `CameraCapture`, runs MediaPipe `HandLandmarker` (`num_hands=2`), emits `hand_count`/`open_hand_count`, downscales to max width `640`, supports `set_standby_only(bool)` (`~10 Hz` idle standby; `~15 Hz` idle while tracking). |
| `interaction/element_detector.py` | UIA thread | COM/UIA worker using `GA_ROOT` top-level resolution (64-hop fallback), Desktop `SysListView32` (`Progman`/`WorkerW`) lookup, single cross-process `FindAllBuildCache` per window (up to 3), strict center-in-cell ownership under `clip_rect`, wrapper pruning with compact icon-tile exemption, and reading-order numbering. |
| `interaction/gesture_controller.py` | Hand thread | `TwoHandStartDetector` (2 hands start / 2 open hands stop with hold & release latch) plus `GestureRecognizer` for open-hand move gate, **3-finger pinch (`thumb + index + middle`)** cycling, **thumb + index pinch** (middle apart, 4-frame hold) single click, and strict closed-thumb 1-finger click / 2-finger double-click (mutual `550 ms` release guards). |
| `interaction/click_executor.py` | Main (Qt) | **Only** module permitted to dispatch Win32 `SendInput` left clicks; supports `enabled` flag and `dry_run` mode. |
| `calibration/` | Main (Qt) | `regression.py` (`polynomial_deg2`, `ridge_gaze_only`, `ridge_linear`, `poly_ridge_pose`, `rbf_kernel_ridge`, drift correction, JSON-only), `calibrator.py` (9/16/25-pt calibration, saved `calibration_anchors`, 4-pt `DriftCalibrationSession`, MAD pruning, head-drift guidance, `CalibrationResultDialog` error heatmap), `accuracy_test.py`. |
| `filters/one_euro.py` | Worker thread | `OneEuroFilter1D`, isotropic `OneEuroFilter2D` (single-pass per frame for accurate `dt` & velocity), and `GazeStabilizer` with **Zero-Shake Jump-and-Park**, `hold_ring_anchor()`, `snap_to_element()`, and optional open-hand / blink-to-move gating. |
| `overlay/virtual_cursor.py` | Main (Qt) | Compact layered `#D4FF00` click-through cursor (`WS_EX_LAYERED \| WS_EX_TRANSPARENT \| WS_EX_TOPMOST \| WS_EX_TOOLWINDOW \| WS_EX_NOACTIVATE`) with 60 Hz smoothstep ease-in-out `tick_animation()`. |
| `overlay/discovery_overlay.py` | Main (Qt) | Click-through outer discovery ring (`set_show_circle()`), scanning radar sweep, non-overlapping numbered element badges, cell-anchored pill label, and expanding click ripple. |
| `overlay/grid_overlay.py` | Main (Qt) | Click-through fullscreen `R×C` grid overlay (enabled by default, `show_grid_overlay=False` invisible by default) using calibration-anchored matching (`select_grid_cell_calibrated`) + `cv_mean_px`-scaled circle-overlap area, switch-margin hysteresis, subtle fill, and optional enclosing/steering circles (`set_show_circle()`). |
| `ui/dashboard.py` | Main (Qt) | Throttled live preview, telemetry (Cursor State, Discovery Ring, Hand Gesture), model comparison table, quick drift fix, Grid Mode toggle, and tuning/desktop/interaction settings. |

## Bundled Offline Models

| Model File | Size | Purpose | Loader |
| --- | ---: | --- | --- |
| `models/face_landmarker.task` | `3,758,596` B | 478 facial/iris landmarks, blendshapes, 4×4 transform matrix | `tracking/face_tracker.py` |
| `models/hand_landmarker.task` | `7,819,105` B | 21-point hand skeleton for gestures | `tracking/hand_tracker.py` |
| `models/mobileone_s0_gaze.onnx` | `4,974,521` B | MobileOne-S0 Gaze360 neural gaze estimation | `tracking/gaze_estimator.py` |

*(Downloaded locally by `setup.bat` and release CI; ignored in git via `models/*.task` and tracked/bundled via `config/paths.py`.)*

## Runtime Data & Logs

Writable state always resides outside the install directory:

- **Windows default:** `%LOCALAPPDATA%\EYE68\` (override with `EYE68_DATA_DIR`)
- **Non-Windows fallback:** `~/.eye68/`
- Subpaths: `settings.json`, `profiles/*.json`, `reports/*.json`, and `logs/eye68.log` (`1 MB × 3` rotating backups).

## Canonical Coordinate Systems & DPI Scaling

`main.py` enables Per-Monitor V2 DPI awareness and `HighDpiScaleFactorRoundingPolicy.PassThrough` before creating `QApplication`. `ScreenInfo` (`config/settings.py`) converts between:

- **Normalized `[0, 1] × [0, 1]`** — internal calibration targets, drift correction, & regression outputs.
- **Physical pixels** (e.g. `1920 × 1080`) — stabilizer, grid cells, UIA boxes, click coordinates, error metrics, dashboard telemetry.
- **Qt logical pixels** (e.g. `1536 × 864` at `125%` DPI) — Qt overlays and fullscreen windows, including negative origins for monitors left of primary.

Frames are passed **unflipped** into MediaPipe so anatomical left/right landmarks and blendshapes stay aligned; mirroring happens inside the preview renderer (`mirror_preview=True`) and inside MobileOne-S0 face cropping (`_crop_face_for_nn`).

## Extending Gaze Estimation (`GazeBackend`)

1. Subclass `GazeBackend` in `tracking/gaze_estimator.py`.
2. Implement `name`, `feature_names`, `estimate(face, head_pose, eye_result) -> GazeFeatures` (and optionally `reset()` / `close()`).
3. Register via `register_gaze_backend("my_backend_v1", factory)`.
4. Select it via `TrackingSettings.gaze_backend` or pass `backend_name` to `TrackingPipeline`.

## OS Input Safety Isolation

- Gaze tracking, overlays, dashboard, calibration, and desktop modules **never** call `SetCursorPos`, `mouse_event`, `SendInput`, `ShowCursor(False)`, `QCursor.setPos`, `pyautogui`, or `pynput`.
- Only `interaction/click_executor.py` may dispatch `SendInput` left clicks — strictly opt-in via `InteractionSettings.enable_click_actions` (toggleable from dashboard and tray) on explicit **thumb + index pinch**, hold-debounced **1-finger** (click), or **2-finger** (double-click) gestures.
- Enforced automatically by `tests/test_overlay_and_safety.py`.
