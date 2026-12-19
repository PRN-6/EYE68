# Changelog

All notable changes to **EYE68** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). For a module-by-module contributor breakdown including commit references, see [docs/UPDATES.md](./docs/UPDATES.md).

## [Unreleased]

### Added

- `tracking/pipeline.py`: decoupled background `TrackingPipeline` worker connecting camera capture, MediaPipe inference, head pose, eye tracking, gaze backend, optional calibration model, and `GazeStabilizer`.
- `overlay/virtual_cursor.py`: compact borderless, transparent, always-on-top, click-through, taskbar-less, no-activate `#D4FF00` virtual cursor overlay with cached radial glow pixmap and Win32 extended window styles.
- `ui/dashboard.py`: dark-themed debug dashboard with live annotated webcam preview, telemetry, Polynomial vs Ridge comparison table, camera/profile controls, and live filter/cursor tuning.
- `main.py`: Per-Monitor V2 DPI-aware entry point and `Eye68Controller`.
- `benchmark.py`: CLI utility measuring live camera FPS, MediaPipe inference latency, end-to-end latency, CPU%, RAM RSS, regression fit/predict timing, and One Euro update speed.
- `setup_windows.ps1`: automated Windows `.venv` setup and model verification script.
- `tests/`: unit tests for One Euro Filter & `GazeStabilizer`, DPI coordinate mapping, calibration/regression/accuracy test, head-pose/eye/backend math, Win32 overlay styles, and static Phase 1 cursor-safety audit.
- `docs/`: contributor documentation suite (`README.md`, `UPDATES.md`, `ARCHITECTURE.md`, `CALIBRATION_AND_MATH.md`, `DEVELOPMENT.md`, `DECISIONS.md`, `LIMITATIONS_AND_ROADMAP.md`).
- Professional GitHub repository files: `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `LICENSE`, `.gitignore`, `.gitattributes`, `.github/workflows/ci.yml`, `.github/PULL_REQUEST_TEMPLATE.md`, and `.github/ISSUE_TEMPLATE/`.

### Changed

- `config/settings.py`: retuned `FilterSettings` defaults (`min_cutoff`: `1.15` → `0.85`, `beta`: `0.035` → `0.005`) for physical-pixel coordinates (e.g., `1920×1080` at ~30 FPS) to balance stationary stability with responsive saccades.
- `calibration/calibrator.py`: reordered sample rejection checks in `CalibrationSession.process_sample` so blinking, occlusion, and low-confidence frames are classified before the generic `not features.is_valid` check.

### Fixed

- Accurate rejection classification and user-facing feedback messages during calibration sample collection.

## [0.1.0-alpha] - 2026-12-19

### Added

- **Scaffold (`b24d358`)**: `pyproject.toml`, `requirements.txt`, bundled offline `models/face_landmarker.task`, `config/settings.py` (typed settings & DPI-aware `ScreenInfo`), `camera/capture.py` (threaded MSMF-preferred capture with single-slot latest-frame mailbox & reconnect), and `filters/one_euro.py` (`OneEuroFilter1D`, `OneEuroFilter2D`, `GazeStabilizer`).
- **Tracking & Calibration (`b25d279`)**: `tracking/face_tracker.py` (MediaPipe Tasks API `FaceLandmarker`), `tracking/head_pose.py` (matrix + `solvePnP` fallback), `tracking/eye_tracker.py` (orthonormal iris frame, blink hysteresis, recovery cooldown, confidence-weighted fusion), `tracking/gaze_estimator.py` (`GazeBackend` ABC + `iris_landmark_v1`), `calibration/regression.py` (Polynomial vs Ridge vs Poly-Ridge with held-out & target-grouped CV, JSON-only serialization), `calibration/calibrator.py` (9/16/25-pt calibration + MAD pruning + fullscreen Qt UI), and `calibration/accuracy_test.py` (randomized accuracy & jitter suite).
