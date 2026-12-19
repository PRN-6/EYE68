# Changelog

All notable changes to **EYE68** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). For a module-by-module contributor breakdown including commit references, see [docs/UPDATES.md](./docs/UPDATES.md).

## [Unreleased]

### Added

- **Calibration-Anchored Grid Matching & Smooth Glide (`e5b99b3`)**:
  - `calibration/calibrator.py`: persists per-target `calibration_anchors` (design-space centroids, `cv_error_px`, sample count, mean predicted coords) in profile JSON.
  - `overlay/grid_overlay.py`: `CalibrationAnchor`, `build_calibration_anchors()` (with backward-compatible inference from `model.x_fit` for older RBF profiles), and `select_grid_cell_calibrated()` (Gaussian anchor similarity blended with `cv_mean_px`-scaled circle-overlap area).
  - `overlay/virtual_cursor.py`: 60 Hz smoothstep ease-in-out `tick_animation()` / `smooth_glide`.
  - `config/settings.py`: `GridSettings.switch_margin=0.14`, `cell_switch_dwell_ms=220.0`, `cursor_glide_ms=420.0`, `use_calibration_matching=True`.
  - `tests/test_grid_mode.py`: +4 tests (11 total) — suite now totals **`56 passed`**.
- **Grid Mode & Interaction Refinements (`a3e87e1`)**:
  - `overlay/grid_overlay.py`: optional click-through `R×C` grid overlay (default `4×4`) selecting the cell with highest vectorized circle-rectangle overlap area (with switch-margin hysteresis) and drawing enclosing/live steering circles.
  - `config/settings.py`: `GridSettings` (`enabled=False`, `scan_full_cell=True`), `FilterSettings.open_hand_move_enabled`, `InteractionSettings.open_hand_*`, `pinch_repeat_hold_ms=0.0`, and `post_pinch_click_guard_ms=550.0`.
  - `desktop/tray.py`: checkable **4×4 Grid Mode** tray action.
  - `tests/test_grid_mode.py` (7 tests) plus expanded `tests/test_interaction.py` (8) and `tests/test_one_euro.py` (9).
- **Hybrid Neural Gaze Tracking, Calibration & Jump-and-Park (`ac6a68b`)**:
  - `models/mobileone_s0_gaze.onnx` (`4.97 MB`, MIT) and `MobileOneGazeHybridBackend` (`mobileone_hybrid_v1`, 19 features on `CPUExecutionProvider`) with automatic fallback to `iris_landmark_v1` (upgraded to 15 features with MediaPipe `eyeLook*` blendshapes).
  - Bounded Timm & Barth sub-pixel pupil center refinement (`_refine_iris_center_subpixel`) in `tracking/eye_tracker.py`.
  - `rbf_kernel_ridge` (`KernelRidge`), `ridge_gaze_only`, and `apply_drift_correction()` in `calibration/regression.py`.
  - 4-point `DriftCalibrationSession`, head-drift guidance (`head_drift_warn_deg=7.0`), and `CalibrationResultDialog` error heatmap in `calibration/calibrator.py`.
  - Zero-shake **Jump-and-Park** stabilization (7-frame rolling median + `160 ms` cubic ease-out glide) in `filters/one_euro.py`.
  - Updated `THIRD_PARTY_NOTICES.txt` with MobileOne-S0 Gaze360 ONNX (#12) and `uiautomation`/`comtypes` (#13).
- **Phase 2 Interaction & Reorganized Docs (`a14c981`)**:
  - `tracking/hand_tracker.py` (`HandTrackerWorker`), `interaction/` (`element_detector.py`, `gesture_controller.py`, `click_executor.py`), `overlay/discovery_overlay.py`, and `tests/test_interaction.py`.
  - `_ensure_mediapipe_drawing_stub()` in `tracking/face_tracker.py`, explicit `libmediapipe.dll` bundling in `build.bat`, `uiautomation`/`comtypes` in `requirements.txt`, tray click toggle, and reorganized `docs/` subfolders (`architecture/`, `guides/`, `reference/`).

### Changed

- `filters/one_euro.py` (`e5b99b3`): computes confidence-adaptive One Euro filter strictly once per frame so `dt` and derivative velocity stay accurate in every mode; calms open-hand steering cutoffs.
- `main.py`, `ui/dashboard.py` (`e5b99b3`): added `_refresh_grid_anchors()`, pending-cell dwell timer (`cell_switch_dwell_ms`), smoothstep cursor glide, and dashboard spinboxes for cell hold delay & glide time.
- `interaction/element_detector.py` (`a3e87e1`): upgraded to single cross-process batched `FindAllBuildCache` per window (up to 3 windows), optional `clip_rect` full-cell scanning, wrapper pruning, reading-order numbering, and `max_detected_elements` `12 → 60`.
- `overlay/discovery_overlay.py` (`a3e87e1`): non-overlapping numbered badge placement for dense element sets.
- `interaction/gesture_controller.py` (`a3e87e1`): added open-hand unlock/steer gate (fist locks) and `550 ms` post-pinch click guard on both press and release; retuned pinch thresholds (`0.37 / 0.45`, `260 ms` cooldown).
- `filters/one_euro.py` (`a3e87e1`): added `hold_ring_anchor()` and `release_ring_hold()`.
- `config/settings.py` (`ac6a68b`): default calibration grid `9 → 16`, `fixation_lock_radius_px` `95 → 120`, `fixation_break_ms` `140 → 200`, `fixation_settle_radius_px` `42 → 55`.
- `tests/test_overlay_and_safety.py` (`a14c981`): updated static safety audit to allow-list only `interaction/click_executor.py`.
- `installer.iss` (`a14c981`): shortcut icons point to embedded icon in `EYE68.exe`.
- `.gitignore` (`a14c981`): ignores `models/*.task`, `.build_tmp/`, `data/`, `dist/`, and `build/`.
- `docs/` (reorganization): removed duplicate flat markdown files; all docs live cleanly under `docs/architecture/`, `docs/guides/`, and `docs/reference/` with `docs/README.md`, `docs/UPDATES.md`, and new `docs/reference/GRID_MODE.md`.

## [0.1.0] - 2026-12-19

### Added

- **Windows Desktop Integration, Packaging & Release CI (`ba03e12`, `b7705d7`)**:
  - `config/paths.py` (dev/Nuitka/PyInstaller resolution & `%LOCALAPPDATA%\EYE68`), `THIRD_PARTY_NOTICES.txt`, `desktop/` (`single_instance.py`, `tray.py`, `hotkey.py`, `startup.py`), `assets/` icon generator, `packaging/`, `setup.bat`, `run-dev.bat`, `build.bat`, `installer.iss`, `.github/workflows/windows-release.yml`, and `tests/test_desktop_integration.py`.
- **Core Gaze Tracking, Calibration, Overlay & Dashboard (`b24d358`, `b25d279`, `31b6124`, `281791e`)**:
  - `camera/capture.py` (threaded MSMF-preferred capture, `_acquire_capture()`, latest-frame mailbox), `tracking/` (`face_tracker.py`, `head_pose.py`, `eye_tracker.py`, `gaze_estimator.py`, `pipeline.py`), `calibration/` (`regression.py`, `calibrator.py`, `accuracy_test.py`), `filters/one_euro.py`, `overlay/virtual_cursor.py`, `ui/dashboard.py`, `main.py`, `benchmark.py`, `setup_windows.ps1`, initial docs, and GitHub templates/CI.

### Changed

- `LICENSE` (`b7705d7`): changed from MIT template to All Rights Reserved notice referencing `THIRD_PARTY_NOTICES.txt`.
