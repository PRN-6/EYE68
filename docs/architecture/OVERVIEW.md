# System Architecture

EYE68 separates webcam capture, gaze inference, hand-gesture recognition, UI Automation element discovery, stabilization, desktop shell integration, and UI rendering so no slow subsystem blocks tracking or input responsiveness.

## High-Level Data Flow

```mermaid
flowchart LR
    Cam["Webcam (MSMF / DSHOW)"] --> Cap["camera/capture.py\nCameraCapture Thread\n(1-slot latest-frame mailbox)"]

    Cap -->|latest frame| Pipe["tracking/pipeline.py\nTrackingPipeline Worker"]
    Pipe --> Face["tracking/face_tracker.py\nFaceLandmarker"]
    Face --> Pose["tracking/head_pose.py\nHeadPoseEstimator"]
    Face --> Eyes["tracking/eye_tracker.py\nEyeTracker"]
    Pose --> Eyes
    Pose --> Gaze["tracking/gaze_estimator.py\nGazeBackend"]
    Eyes --> Gaze
    Gaze --> Reg["calibration/regression.py\nFittedGazeModel"]
    Reg --> Stab["filters/one_euro.py\nGazeStabilizer + Fixation-Lock"]

    Cap -->|shared latest frame| Hand["tracking/hand_tracker.py\nHandTrackerWorker (~15 Hz idle)"]
    Hand --> Gest["interaction/gesture_controller.py\nGestureRecognizer"]

    Stab -->|TrackingSnapshot| UI["main.py (60 Hz QTimer)\nEye68Controller"]
    Gest -->|GestureEvent| UI
    UI <--> UIA["interaction/element_detector.py\nElementDetector (COM/UIA Thread)"]
    UI -->|opt-in tap gesture| Click["interaction/click_executor.py\nClickExecutor (isolated SendInput)"]
    UI --> Dash["ui/dashboard.py\nDashboardWindow"]
    UI --> Ov["overlay/virtual_cursor.py\nVirtualCursorOverlay (#D4FF00)"]
    UI --> Ring["overlay/discovery_overlay.py\nDiscoveryRingOverlay"]
    UI --> Cal["calibration/calibrator.py\nCalibrationWindow"]
    UI --> Acc["calibration/accuracy_test.py\nAccuracyTestWindow"]
    Shell["desktop/\nTray · Hotkey · SingleInstance · Startup"] --> UI
```

## Module Responsibilities

| Package / File | Thread | Responsibility |
| --- | --- | --- |
| `main.py` | Main (Qt) | Enables Per-Monitor V2 DPI awareness before `QApplication`, parses `--minimized`/`--self-test`/`--self-test-out`, sets up rotating logging, enforces single instance, coordinates pipeline, hand tracker, UIA detector, overlays, tray, hotkey, and dashboard. |
| `config/paths.py` | Shared | Resolves read-only bundled assets (`face_landmarker.task`, `hand_landmarker.task`, icons, notices, `LICENSE`) across source, Nuitka (`__compiled__`), and PyInstaller (`sys._MEIPASS`), plus writable `%LOCALAPPDATA%\EYE68`. |
| `config/settings.py` | Shared | `APP_VERSION` (`0.1.0`), typed dataclasses (`Camera`, `Tracking`, `Filter`, `Interaction`, `Calibration`, `Overlay`, `Dashboard`, `Desktop`), dynamic model path resolution, and DPI-aware `ScreenInfo`. |
| `desktop/` | Main (Qt) | `single_instance.py` (mutex + IPC wake), `tray.py` (menu incl. click toggle), `hotkey.py` (`RegisterHotKey` kill-switch), `startup.py` (opt-in HKCU auto-start). |
| `camera/capture.py` | Capture thread | Auto-detects webcams, prefers MSMF on Windows, overwrites a single-slot mailbox with the newest frame, tracks actual camera FPS, handles reconnect backoff. |
| `tracking/face_tracker.py` | Worker thread | Runs MediaPipe `FaceLandmarker` (`VIDEO` mode) and installs `_ensure_mediapipe_drawing_stub()` when `matplotlib` is excluded. |
| `tracking/head_pose.py` | Worker thread | Screen-facing yaw/pitch/roll, normalized position, IOD scale, velocities; `cv2.solvePnP` fallback. |
| `tracking/eye_tracker.py` | Worker thread | Orthonormal eye-corner basis, iris metrics, EAR + blendshape blink hysteresis, recovery cooldown, occlusion checks, confidence-weighted binocular fusion. |
| `tracking/gaze_estimator.py` | Worker thread | Pluggable `GazeBackend` ABC, registry, and `IrisLandmarkGazeBackend` (`iris_landmark_v1`). |
| `tracking/pipeline.py` | Worker thread | Connects capture → tracking → regression → stabilizer; exposes `camera`, `snap_to_element()`, and `release_element_lock()`. |
| `tracking/hand_tracker.py` | Hand thread | Shares `CameraCapture`, runs MediaPipe `HandLandmarker` (`num_hands=1`), downscales to max width `640`, throttles to `~15 Hz` when idle. |
| `interaction/element_detector.py` | UIA thread | COM/UIA worker probing interactive Windows controls inside the circular discovery ring around the locked cursor. |
| `interaction/gesture_controller.py` | Hand thread | State machine distinguishing thumb-index pinch cycle from one-finger single/double tap. |
| `interaction/click_executor.py` | Main (Qt) | **Only** module permitted to dispatch Win32 `SendInput` left clicks; supports `enabled` flag and `dry_run` mode. |
| `calibration/` | Main (Qt) | `regression.py` (Polynomial vs Ridge vs Poly-Ridge, JSON-only), `calibrator.py` (9/16/25-pt session + MAD pruning + fullscreen UI), `accuracy_test.py` (randomized accuracy & jitter suite). |
| `filters/one_euro.py` | Worker thread | `OneEuroFilter1D`, isotropic `OneEuroFilter2D`, and `GazeStabilizer` with **Fixation-Lock** (`0.00 px` shake) and element-snap anchoring. |
| `overlay/virtual_cursor.py` | Main (Qt) | Compact layered `#D4FF00` click-through cursor (`WS_EX_LAYERED \| WS_EX_TRANSPARENT \| WS_EX_TOPMOST \| WS_EX_TOOLWINDOW \| WS_EX_NOACTIVATE`). |
| `overlay/discovery_overlay.py` | Main (Qt) | Click-through outer discovery ring, scanning radar sweep, numbered element boxes, pill label, and expanding click ripple. |
| `ui/dashboard.py` | Main (Qt) | Throttled live preview, telemetry (incl. Cursor State, Discovery Ring, Hand Gesture), model comparison table, and tuning/desktop/interaction settings. |

## Runtime Data & Logs

Writable state always resides outside the install directory:

- **Windows default:** `%LOCALAPPDATA%\EYE68\` (override with `EYE68_DATA_DIR`)
- **Non-Windows fallback:** `~/.eye68/`
- Subpaths: `settings.json`, `profiles/*.json`, `reports/*.json`, and `logs/eye68.log` (`1 MB × 3` rotating backups).

## Canonical Coordinate Systems & DPI Scaling

`main.py` enables Per-Monitor V2 DPI awareness and `HighDpiScaleFactorRoundingPolicy.PassThrough` before creating `QApplication`. `ScreenInfo` (`config/settings.py`) converts between:

- **Normalized `[0, 1] × [0, 1]`** — internal calibration targets & regression outputs.
- **Physical pixels** (e.g. `1920 × 1080`) — stabilizer, UIA boxes, click coordinates, error metrics, dashboard telemetry.
- **Qt logical pixels** (e.g. `1536 × 864` at `125%` DPI) — Qt overlay and fullscreen window geometry, including negative origins for monitors left of primary.

Frames are passed **unflipped** into MediaPipe so anatomical left/right landmarks and blendshapes stay aligned; mirroring happens only during preview drawing and via explicit screen-facing sign conventions.

## Extending Gaze Estimation (`GazeBackend`)

1. Subclass `GazeBackend` in `tracking/gaze_estimator.py`.
2. Implement `name`, `feature_names`, and `estimate(face, head_pose, eye_result) -> GazeFeatures`.
3. Register via `register_gaze_backend("l2cs_net_v1", factory)`.
4. Pass `backend_name="l2cs_net_v1"` to `TrackingPipeline`. (`onnxruntime` is already included in `requirements.txt` and standalone builds.)

## OS Input Safety Isolation

- Gaze tracking, overlays, dashboard, calibration, and desktop modules **never** call `SetCursorPos`, `mouse_event`, `SendInput`, `ShowCursor(False)`, `QCursor.setPos`, `pyautogui`, or `pynput`.
- Only `interaction/click_executor.py` may dispatch `SendInput` left clicks — strictly opt-in via `InteractionSettings.enable_click_actions` (toggleable from dashboard and tray) on explicit one-finger tap gestures.
- Enforced automatically by `tests/test_overlay_and_safety.py`.
