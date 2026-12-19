# Updates Log (Added, Updated & Changed)

A module-level tracker designed so contributors can quickly see **what was added, updated, and changed** across the repository without reading every raw diff.

For formal release notes by SemVer version, see [CHANGELOG.md](../CHANGELOG.md).

---

## Working Tree (Unreleased — Phase 1 Completion & Repository Polish)

### Added

| Path | What Was Added | Notes |
| --- | --- | --- |
| `tracking/pipeline.py` | `TrackingPipeline` & `TrackingSnapshot` | Decoupled background worker pulling latest frames from `CameraCapture` (no frame queue) and running face → head pose → eye → gaze → regression → stabilizer. |
| `overlay/virtual_cursor.py` | `VirtualCursorOverlay`, Win32 style helpers | Compact `#D4FF00` transparent, borderless, always-on-top, click-through, tool-window, no-activate overlay with cached oversampled radial glow pixmap. Zero OS mouse injection APIs. |
| `ui/dashboard.py` | `DashboardWindow` & preview renderer | Dark `#D4FF00`-accented debug dashboard showing live annotated webcam preview, FPS/latency/confidence/pose telemetry, raw vs filtered coordinates, model comparison table, camera/profile selectors, and One Euro / cursor tuning controls. |
| `main.py` | `Eye68Controller` & entry point | Enables Windows Per-Monitor V2 DPI awareness before Qt init, coordinates pipeline, overlay, fullscreen calibration, accuracy test, and graceful shutdown. |
| `benchmark.py` | CLI benchmarking tool | Measures live camera FPS, MediaPipe inference latency, end-to-end latency, CPU%, RAM RSS, regression fit/prediction timing, and One Euro update speed. Writes JSON reports to `data/reports/`. |
| `setup_windows.ps1` | Automated Windows setup script | Detects Python 3.10–3.12, creates `.venv`, installs `requirements.txt`, verifies/downloads `models/face_landmarker.task`, and optionally runs `pytest`. |
| `tests/` | 5 pytest test modules | Covers `OneEuroFilter`/`GazeStabilizer`, DPI coordinate mapping, calibration/regression/accuracy test, head-pose/eye/backend math, Win32 overlay styles, and static Phase 1 cursor-safety audit. |
| `docs/` | Contributor documentation suite | Added `README.md`, `UPDATES.md`, `ARCHITECTURE.md`, `CALIBRATION_AND_MATH.md`, `DEVELOPMENT.md`, `DECISIONS.md`, and `LIMITATIONS_AND_ROADMAP.md`. |
| GitHub community files | Repo governance & CI | Added `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `LICENSE`, `.gitignore`, `.gitattributes`, `.github/workflows/ci.yml`, PR template, and issue templates. |

### Changed / Updated (Uncommitted Local Edits)

| Path | What Changed | Why |
| --- | --- | --- |
| `config/settings.py` | `FilterSettings.min_cutoff`: `1.15` → `0.85`; `FilterSettings.beta`: `0.035` → `0.005` | Retuned for physical-pixel coordinates (e.g. `1920×1080` at ~30 FPS) so stationary jitter (~15 px / ~150 px/s) keeps cutoff gentle (~1.6 Hz) while fast saccades (~8000 px/s) still spike cutoff (~41 Hz) for low lag. |
| `calibration/calibrator.py` | Reordered sample-rejection branches in `CalibrationSession.process_sample` | Checks `features.is_blinking`, `features.is_occluded`, and `features.confidence < self.min_confidence` **before** `not features.is_valid` so low-confidence samples are counted under `rejected["low_confidence"]` and occluded samples under `rejected["invalid"]` with specific user feedback. |

### Verification Snapshot (Recorded 2026-12-19)

- **Live benchmark** (`data/reports/benchmark_20261219_142106.json`, Windows 11, Python 3.12.10, 6C/12T, 15.2 GB RAM):
  - `640×480` MSMF: `30.21` cam FPS, `29.99` proc FPS, `8.03 ms` mean inference (`9.80 ms` p95), `12.04 ms` mean latency (`16.45 ms` p95), `3.9%` normalized CPU, `388.8 MB` RSS.
  - `1280×720` MSMF: `30.22` cam FPS, `30.02` proc FPS, `9.14 ms` mean inference (`10.93 ms` p95), `14.60 ms` mean latency (`19.00 ms` p95), `8.8%` normalized CPU, `407.5 MB` RSS.
  - Microbenchmarks: `16-pt` regression comparison fit `540.59 ms`, single prediction `18.0 µs`, One Euro stabilizer update `4.12 µs`.
- **Unit tests**: Verify current status by running `pytest -v` (when `config/settings.py` and `calibration/calibrator.py` updates were inspected, 3 test assertions were pending reconciliation/re-run; the static Phase 1 cursor-safety audit and Win32 overlay style checks passed).

---

## Commit `b25d279` — Add tracking and calibration modules (2026-12-19)

### Added

- `tracking/__init__.py` — Public package exports for tracking modules.
- `tracking/face_tracker.py` — `FaceTracker` wrapping MediaPipe Tasks API `FaceLandmarker` in `RunningMode.VIDEO` with blendshapes and 4×4 facial transformation matrices.
- `tracking/head_pose.py` — `HeadPoseEstimator` computing screen-facing yaw/pitch/roll, position, scale (IOD / width), and angular/translational velocity, with `cv2.solvePnP` fallback.
- `tracking/eye_tracker.py` — `EyeTracker` computing local eye-corner orthonormal iris offsets, eyelid-normalized offsets, 3D head-canonical offsets, EAR + blendshape blink hysteresis, recovery cooldown, occlusion checks, and confidence-weighted binocular fusion.
- `tracking/gaze_estimator.py` — Abstract `GazeBackend` plugin interface, backend registry, and `IrisLandmarkGazeBackend` (`iris_landmark_v1`, 11-feature vector with optional first-order pose compensation).
- `calibration/__init__.py` — Public package exports for calibration and accuracy modules.
- `calibration/regression.py` — Compares `polynomial_deg2`, `ridge_linear`, and `poly_ridge_pose` using both per-target stratified held-out validation and target-grouped CV (LOTO-CV / GroupKFold); pure JSON serialization (no `pickle`).
- `calibration/calibrator.py` — 9/16/25-point serpentine or randomized grid generator, MAD outlier pruning, headless `CalibrationSession` state machine, JSON profile persistence, and fullscreen DPI-aware `CalibrationWindow`.
- `calibration/accuracy_test.py` — Randomized target `AccuracyTestSession`, JSON report writer, and fullscreen `AccuracyTestWindow` measuring mean/median/p95 error, raw vs filtered stationary jitter RMS, and latency.

---

## Commit `b24d358` — Initial commit: EYE68 Phase 1 scaffold (2026-12-19)

### Added

- `pyproject.toml` & `requirements.txt` — Dependency bounds and pytest configuration.
- `models/face_landmarker.task` — Offline MediaPipe Face Landmarker float16 task bundle (`3,758,596` bytes).
- `config/__init__.py` & `config/settings.py` — Typed dataclasses for camera, tracking, filter, calibration, overlay, dashboard, `AppSettings` JSON load/save, and DPI-aware `ScreenInfo`.
- `camera/__init__.py` & `camera/capture.py` — Dedicated webcam capture thread with auto-detection (MSMF preferred over DSHOW on Windows), latest-frame single-slot mailbox, FPS tracking, and automatic reconnect backoff.
- `filters/__init__.py` & `filters/one_euro.py` — `OneEuroFilter1D`, isotropic `OneEuroFilter2D`, and `GazeStabilizer` (outlier rejection with saccade confirmation, confidence-adaptive smoothing, blink freezing, tracking-loss fade, boundary clamping).

---

## How to Record New Updates

When submitting a PR, prepend a new entry under **Working Tree (Unreleased)** using the tables above:

1. **Added** — new modules, scripts, tests, docs, or features.
2. **Changed / Updated** — behavior edits, parameter retuning, refactors, or dependency updates (include *why*).
3. **Fixed** — bug fixes and the test/repro that verified them.
4. **Removed** — deleted files or deprecated options.
