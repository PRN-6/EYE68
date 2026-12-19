# Architecture

EYE68 separates webcam capture, gaze inference, stabilization, desktop shell integration, and UI rendering so slow preview painting never stalls camera reads or eye tracking.

## High-Level Data Flow

```mermaid
flowchart LR
    Cam["Webcam (MSMF / DSHOW)"] --> Cap["camera/capture.py\nCameraCapture Thread\n(1-slot latest-frame mailbox)"]
    Cap -->|latest CapturedFrame| Pipe["tracking/pipeline.py\nTrackingPipeline Worker Thread"]
    Pipe --> Face["tracking/face_tracker.py\nMediaPipe FaceLandmarker"]
    Face --> Pose["tracking/head_pose.py\nHeadPoseEstimator"]
    Face --> Eyes["tracking/eye_tracker.py\nEyeTracker"]
    Pose --> Eyes
    Pose --> Gaze["tracking/gaze_estimator.py\nGazeBackend (iris_landmark_v1)"]
    Eyes --> Gaze
    Gaze --> Reg["calibration/regression.py\nFittedGazeModel (if calibrated)"]
    Reg --> Stab["filters/one_euro.py\nGazeStabilizer (1€ Filter)"]
    Stab -->|latest TrackingSnapshot| UI["main.py (60 Hz QTimer)\nEye68Controller"]
    UI --> Dash["ui/dashboard.py\nDashboardWindow"]
    UI --> Ov["overlay/virtual_cursor.py\nVirtualCursorOverlay (#D4FF00)"]
    UI --> Cal["calibration/calibrator.py\nCalibrationWindow"]
    UI --> Acc["calibration/accuracy_test.py\nAccuracyTestWindow"]
    Shell["desktop/\nTray · Hotkey · SingleInstance · Startup"] --> UI
```

## Module Responsibilities

| Module | Thread | Responsibility |
| --- | --- | --- |
| `main.py` | Main (Qt) | Enables Per-Monitor V2 DPI awareness before `QApplication`, parses `--minimized`/`--self-test`/`--self-test-out`, configures rotating file logging, acquires single-instance guard, wires `Eye68Controller`, polls latest snapshot at 60 Hz. |
| `config/paths.py` | Shared | Resolves read-only bundled assets (`models/face_landmarker.task`, `assets/eye68.ico`, `THIRD_PARTY_NOTICES.txt`, `LICENSE`) across source, Nuitka (`__compiled__`), and PyInstaller (`sys._MEIPASS`), plus writable per-user data directory (`%LOCALAPPDATA%\EYE68`). |
| `config/settings.py` | Shared | `APP_VERSION` (`0.1.0`), dataclasses (`AppSettings`, `CameraSettings`, `TrackingSettings`, `FilterSettings`, `CalibrationSettings`, `OverlaySettings`, `DashboardSettings`, `DesktopSettings`), dynamic `resolved_model_path()`, and `ScreenInfo` coordinate conversions. |
| `desktop/single_instance.py` | Main (Qt) | Enforces one instance per Windows user session via `Local\EYE68_SingleInstance_Mutex` and `QLocalServer` IPC (`ACTIVATE` restores the running dashboard). |
| `desktop/tray.py` | Main (Qt) | Native Windows system tray icon and menu (`Open EYE68`, `Start/Stop Tracking`, `Calibrate`, `Toggle Virtual Cursor`, `Settings`, `Exit`) with live status/FPS tooltips. |
| `desktop/hotkey.py` | Main (Qt) | Global emergency stop hotkey via Win32 `RegisterHotKey` + `QAbstractNativeEventFilter` (default `Ctrl+Alt+Shift+E`). |
| `desktop/startup.py` | Main (Qt) | Opt-in per-user Windows auto-start in `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (disabled by default; launches with `--minimized`). |
| `camera/capture.py` | Capture thread | Auto-detects cameras, prefers MSMF on Windows, acquires capture directly via `_acquire_capture`, overwrites a single-slot mailbox with the newest frame, tracks actual camera FPS, handles disconnects with reconnect backoff. |
| `tracking/face_tracker.py` | Worker thread | Runs MediaPipe Tasks API `FaceLandmarker` in `RunningMode.VIDEO` with strictly monotonic `timestamp_ms`, returning 478 landmarks, blendshapes, and the 4×4 transform matrix. |
| `tracking/head_pose.py` | Worker thread | Computes screen-facing yaw/pitch/roll, normalized position, scale (IOD / width), and movement speeds; falls back to 6-point `cv2.solvePnP` when no matrix is returned. |
| `tracking/eye_tracker.py` | Worker thread | Extracts per-eye geometry, iris metrics, EAR + blendshape blink hysteresis, recovery cooldown, occlusion checks, and foreshortening-aware confidence-weighted binocular fusion. |
| `tracking/gaze_estimator.py` | Worker thread | Defines `GazeBackend` ABC, registry, and `IrisLandmarkGazeBackend`. |
| `tracking/pipeline.py` | Worker thread | Connects capture → tracking → regression → stabilizer and publishes immutable `TrackingSnapshot` objects. |
| `calibration/regression.py` | UI / Utility | Trains and compares `polynomial_deg2`, `ridge_linear`, and `poly_ridge_pose` models; exports/imports JSON weights with pure NumPy prediction. |
| `calibration/calibrator.py` | Main (Qt) | 9/16/25-point grid generator, MAD pruning, headless `CalibrationSession`, JSON profile I/O, and fullscreen animated `CalibrationWindow`. |
| `calibration/accuracy_test.py` | Main (Qt) | Randomized target `AccuracyTestSession`, report persistence, and fullscreen `AccuracyTestWindow`. |
| `filters/one_euro.py` | Worker thread | `OneEuroFilter1D`, isotropic `OneEuroFilter2D`, and `GazeStabilizer`. |
| `overlay/virtual_cursor.py` | Main (Qt) | Compact layered `#D4FF00` virtual cursor with Win32 `WS_EX_LAYERED \| WS_EX_TRANSPARENT \| WS_EX_TOPMOST \| WS_EX_TOOLWINDOW \| WS_EX_NOACTIVATE` styles. |
| `ui/dashboard.py` | Main (Qt) | Live annotated preview (throttled to `preview_fps`, skipped when hidden/minimized), telemetry readouts, model comparison table, controls, desktop integration settings, and live tuning. |
| `assets/make_icon.py` | Tooling | Generates `assets/eye68.png` and multi-size `assets/eye68.ico` from a 1024×1024 supersampled render. |
| `packaging/`, `installer.iss`, `build.bat` | Build | Compiles standalone Windows executable (Nuitka primary, PyInstaller fallback), verifies via `--self-test`, and packages `EYE68-Setup-x64.exe` via Inno Setup 6. |
| `benchmark.py` | CLI | Reproducible latency, FPS, CPU, RAM, and microbenchmark harness. |

## Runtime Data & Logs

Writable state never lives inside the install directory (so non-admin per-user installs work cleanly):

- **Windows default:** `%LOCALAPPDATA%\EYE68\` (override with `EYE68_DATA_DIR`)
- **Non-Windows fallback:** `~/.eye68/`
- Contents:
  - `settings.json` — persisted `AppSettings` (including `DesktopSettings`)
  - `profiles/*.json` — personalized calibration profiles (JSON, no `pickle`)
  - `reports/*.json` — accuracy test and benchmark reports
  - `logs/eye68.log` — rotating log file (`1 MB`, up to `3` backups)

## Threading & Latency Design

1. **No frame queues:** `CameraCapture` keeps only `_latest_frame` guarded by a `threading.Condition`. If inference runs slower than capture, stale frames are overwritten rather than buffered.
2. **Latest snapshot polling:** `TrackingPipeline` keeps only `_latest_snapshot`. The Qt main thread polls every 16 ms (`~60 Hz`), updating the overlay immediately on new frames and running smooth opacity fade ticks between frames.
3. **Preview throttling:** OpenCV annotation and `QPixmap` conversion run only when the dashboard is visible and not minimized, capped by `DashboardSettings.preview_fps` (default `25`).
4. **Reset on disconnects/blinks:** Head pose and eye tracker reset on camera reconnects; `GazeStabilizer` resets derivative momentum after blinks and re-anchors cleanly after long tracking losses (`> 300 ms`).

## Canonical Coordinate Systems & DPI Scaling

`main.py` calls `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)` (falling back to `SetProcessDpiAwareness(2)`) and sets `HighDpiScaleFactorRoundingPolicy.PassThrough` before creating `QApplication`.

Users can select their target monitor (`DesktopSettings.target_monitor_name`) and `Eye68Controller` subscribes to `QScreen` hot-plug and geometry change signals, supporting negative virtual desktop origins (e.g., monitor placed to the left of primary).

`ScreenInfo` (`config/settings.py`) bridges all three coordinate frames cleanly:

- **Normalized `[0, 1] × [0, 1]`** — internal calibration targets and regression model outputs.
- **Physical pixels** (e.g., `1920 × 1080`) — used by `GazeStabilizer`, validation/CV errors, accuracy test reports, and dashboard readouts.
- **Qt logical pixels** (e.g., `1536 × 864` at `125%` DPI) — used when positioning `VirtualCursorOverlay`, `CalibrationWindow`, and `AccuracyTestWindow`.

### Camera Frame Orientation

Frames are passed **unflipped** into MediaPipe so anatomical left/right landmarks and blendshapes (`eyeBlinkLeft`, `eyeBlinkRight`) always match the model's training convention. Horizontal mirroring happens only in the preview renderer (`mirror_preview=True`) and via explicit sign conventions in `head_pose.py` and `eye_tracker.py` so `+u` / `+yaw` / `+center_x` all point toward screen right.

## Extending Gaze Estimation (`GazeBackend` Plugin Contract)

To integrate a neural gaze model such as **L2CS-Net** (ONNX/PyTorch — `onnxruntime` is already bundled in `requirements.txt` and packaging specs):

1. Subclass `GazeBackend` from `tracking/gaze_estimator.py`.
2. Implement `name`, `feature_names`, and `estimate(face, head_pose, eye_result) -> GazeFeatures`.
3. Register it with `register_gaze_backend("l2cs_net_v1", factory)`.
4. Pass `backend_name="l2cs_net_v1"` to `TrackingPipeline`.

## Phase 1 Safety Invariant

EYE68 **never** calls `SetCursorPos`, `mouse_event`, `SendInput`, `ShowCursor(False)`, `QCursor.setPos`, `pyautogui`, or `pynput`. This invariant is enforced by an automated static scan in `tests/test_overlay_and_safety.py`.
