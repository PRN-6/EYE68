# Changelog

All notable changes to **EYE68** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). For a module-by-module contributor breakdown including commit references, see [docs/UPDATES.md](./docs/UPDATES.md).

## [Unreleased]

## [0.1.1] - 2026-12-21 (Pre-release)

Small patch release bundling desktop icon discovery, hands-free 2-hand start/stop, 3-finger pinch cycling, strict click guards, the redesigned session dashboard with Free gaze mode, and default-off OS click safety.

### Added

- **Session Dashboard, Free Gaze & Motion Modes (`feat/three-finger-pinch-and-two-hand-control`)**:
  - Added `ui/preview.py`, redesigned `ui/dashboard.py` (`docs/images/dashboard-session.png`), and added `Free gaze`, `Fixation`, `Open hand`, and `Blink` cursor-movement modes with velocity carryover and an isolated continuously moving accuracy-test filter (`calibration/accuracy_test.py`).
  - Defaulted `InteractionSettings.enable_click_actions = False` for new configurations (and added `SendInput` return-value checks + release fallback in `interaction/click_executor.py`).
  - Added `tests/test_session_and_motion.py` (`8` tests) and expanded `tests/test_tracking_math.py` (`8` tests); seeded `--no-camera` motion benchmark support in `benchmark.py`.
- **Desktop Icon Discovery & Foreground Re-scan (`cfda772`, merged via PR #4 `5be360a`)**:
  - `interaction/element_detector.py`: added `_find_desktop_listview_hwnd()` resolving Windows Desktop `SysListView32` under `Progman` or `WorkerW`, skipped bare desktop containers / `#32769` from `FindAllBuildCache`, upgraded `_top_level_window_for()` with a `win32gui.GetAncestor(hwnd, GA_ROOT)` fast path (64-hop UIA fallback), and exempted compact named icon tiles (`w ≤ 160`, `h ≤ 140`) from the pattern-less `ListItem`/`DataItem` height filter.
  - `main.py`: tracked external foreground HWND (`_current_external_fg_hwnd()` / `_last_scan_fg_hwnd`) to re-scan the active grid cell on window switches/minimizes, plus a single `0.65 s` retry when a Grid Mode scan returns `0` elements mid-animation.
  - `tests/test_interaction.py`: added `test_element_dedupe_keeps_compact_desktop_icon_tiles_without_patterns`.
- **Two-Hand Start / Two-Open-Hand Stop Toggle (`fe12b13`, `bd8afd5`, `0405da9`)**:
  - `config/settings.py`: added `InteractionSettings.two_hand_start_enabled = True` and `two_hand_start_hold_frames = 4`.
  - `interaction/gesture_controller.py`: extracted `is_open_hand_pose()` and added `TwoHandStartDetector` (`hold_frames`, `min_hold_sec`, `disarm_until(..., require_release=...)`).
  - `tracking/hand_tracker.py`: switched MediaPipe `HandLandmarker` to `num_hands=2`, added `hand_count` and `open_hand_count` to `HandSnapshot`, and added `set_standby_only(bool)` (`~10 Hz` idle standby skipping 2 of 3 frames).
  - `main.py`: launched `STANDBY (2 HANDS)` on startup (seamless camera handoff into tracking), added `_two_hand_stopper` (`hold_frames=5`, `min_hold_sec=0.55 s`, release-latched, `2.0 s` cooldown), and ensured **Emergency Stop (`Ctrl+Alt+Shift+E`)** and errors hard-stop without re-arming standby.
  - `ui/dashboard.py`: added checkbox `"Use two hands to start and stop"`.
  - `tests/test_interaction.py`: added `test_two_hand_start_detector_requires_consecutive_frames_and_respects_disarm` and `test_two_open_hand_stop_requires_release_and_hold_duration`.

### Changed

- **3-Finger Pinch Cycling & Strict 1-/2-Finger Click Checks (`bd8afd5`, PR #2 `6e1b55d`, `0405da9`)**:
  - `interaction/gesture_controller.py`: mapped **3-finger pinch (`thumb + index + middle`) → `PINCH_CYCLE`** (strictly 1 step per pinch, `not fist_pose`, `not (idx_closed and mid_closed)`, latched until **both** fingers open past `pinch_open_ratio`) and **thumb + index pinch ONLY → `SINGLE_CLICK`** (requires `middle_pinch_ratio >= max(open_ratio, close_ratio + 0.14)` and `4`-frame confirmation hold `max(4, pinch_hold_frames + 2)` so staggered 3-finger pinches cancel click buildup), with separate `550 ms` release guards and strict closed-thumb / curled-finger checks (`_is_thumb_closed()`, `_is_finger_closed()`) for 1-finger and 2-finger pose clicks.
  - `overlay/discovery_overlay.py`, `main.py`: updated hints/labels to `"Pinch thumb+index+middle to cycle"`, `"idx-pinch/1-finger=click  2-finger=double"`, and `"3-finger pinch to cycle"`.
  - `tests/test_interaction.py`: updated pinch hysteresis (incl. early middle-release guard), staggered 3-finger pinch & index-only click tests, and strict thumb/finger rejection tests (`13` interaction tests; **`75 passed`** across `9` modules).

## [0.1.0] - 2026-12-19 (Pre-release)

Tagged as **`v0.1.0`** (`489d336`). Initial standalone Windows 10/11 x64 early-access release.

### Added

- **Release Packaging, CI Fixes & GitHub Pages Site (`fcc65b4`, `c2ac1f6`, `79e33c1`, `489d336`)**:
  - `packaging/eye68.spec`: added `sklearn.kernel_ridge` and `sklearn.metrics.pairwise` hidden imports required by `rbf_kernel_ridge`.
  - `.gitattributes`: enforced `*.bat text eol=crlf` for Windows batch scripts.
  - `.github/workflows/windows-release.yml`: added `permissions: contents: write`, defaulted tag builds to `pyinstaller`, and added `softprops/action-gh-release@v2` (`prerelease: true`, attaching `EYE68-Setup-x64.exe` and `selftest.json`).
  - `site/` and `.github/workflows/pages.yml`: multi-page GitHub Pages documentation site with interactive `4×4` Grid Snap simulator and automated deployment (`enablement: true`).
  - Fresh `v0.1.0` installer built with PyInstaller 6.22.3 + Inno Setup 6.7.3 (`dist\EYE68-Setup-x64.exe`, `156,009,026` bytes / `148.78 MB`, SHA-256 `7D5862E7EBF1161DD695BA58BC4931136D79B8233270D2BF6A7524BB92649105`) bundling all 3 offline models.
- **Invisible-by-Default Grid Snap & Overlay Visibility Toggle (`dd98033`)**:
  - `config/settings.py`: added `GridSettings.show_grid_overlay=False`; flipped defaults `GridSettings.enabled` `False → True` and `InteractionSettings.show_circle` `True → False`.
  - `desktop/tray.py`, `ui/dashboard.py`, `main.py`: added independent **Show Grid Overlay** tray/UI toggle (`_on_grid_visibility_toggled()`), renamed button to `4×4 Grid Snap`, and added `24 px` dead-zone + `140 ms` smooth glide when Grid Snap is OFF.
  - `tests/test_grid_mode.py`: added `test_grid_visibility_toggle_hides_overlay_without_disabling_cells()` (`14` grid tests; suite now totals **`59 passed`**).
- **Circle Visibility Toggle & Dense Cell Cap (`d35edbb`)**:
  - `config/settings.py`: `InteractionSettings.show_circle`, `finger_click_hold_frames=5`, `finger_click_release_frames=3`, `GridSettings.max_elements_per_cell=80`.
  - `overlay/discovery_overlay.py`, `overlay/grid_overlay.py`: `set_show_circle(visible)` hiding dashed circle outlines while preserving boxes, badges, and status pills.
  - `desktop/tray.py`, `ui/dashboard.py`, `main.py`: synced **Show Circle** toggle across Controls, Settings, tray, and overlays.
  - `tests/test_grid_mode.py`: `test_strict_grid_cell_ownership_excludes_neighbor_elements` (`60dd140`) and `test_show_circle_toggle_hides_circles_and_roundtrips` (`d35edbb`).
- **Calibration-Anchored Grid Matching & Smooth Glide (`e5b99b3`)**:
  - `calibration/calibrator.py`: persists per-target `calibration_anchors` (design-space centroids, `cv_error_px`, sample count, mean predicted coords) in profile JSON.
  - `overlay/grid_overlay.py`: `CalibrationAnchor`, `build_calibration_anchors()` (with backward-compatible inference from `model.x_fit` for older RBF profiles), and `select_grid_cell_calibrated()` (Gaussian anchor similarity blended with `cv_mean_px`-scaled circle-overlap area).
  - `overlay/virtual_cursor.py`: 60 Hz smoothstep ease-in-out `tick_animation()` / `smooth_glide`.
  - `config/settings.py`: `GridSettings.switch_margin=0.14`, `cell_switch_dwell_ms=220.0`, `cursor_glide_ms=420.0`, `use_calibration_matching=True`.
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

- `overlay/grid_overlay.py` (`dd98033`): hides widget and skips `paintEvent()` whenever `not enabled or not show_grid_overlay` while keeping `cells` active.
- `interaction/gesture_controller.py` (`d35edbb`): replaced delayed one-finger downward-tap timer with hold-debounced **1-finger single click** / **2-finger double click** (latched once per hold, `hold=5` / `release=3` neutral frames, open-hand transition guard).
- `interaction/element_detector.py`, `overlay/discovery_overlay.py`, `main.py` (`60dd140`, `d35edbb`): strict center-in-cell Grid Mode ownership, cell-anchored pill placement (`1-finger=click  2-finger=double`), softer active-cell fill alpha (`24/14`), and `max_elements_per_cell=80` override.
- `tests/test_interaction.py` (`d35edbb`): replaced downward-tap test with `test_one_finger_single_click_and_two_finger_double_click_fire_once()`.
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
- `docs/` (`859018a`): removed duplicate flat markdown files; all docs live cleanly under `docs/architecture/`, `docs/guides/`, and `docs/reference/` with `docs/README.md`, `docs/UPDATES.md`, and new `docs/reference/GRID_MODE.md`.
- `LICENSE` (`b7705d7`): changed from MIT template to All Rights Reserved notice referencing `THIRD_PARTY_NOTICES.txt`.

### Added (Initial Desktop Shell & Phase 1 Core)

- **Windows Desktop Integration, Packaging & Release CI (`ba03e12`, `b7705d7`)**:
  - `config/paths.py` (dev/Nuitka/PyInstaller resolution & `%LOCALAPPDATA%\EYE68`), `THIRD_PARTY_NOTICES.txt`, `desktop/` (`single_instance.py`, `tray.py`, `hotkey.py`, `startup.py`), `assets/` icon generator, `packaging/`, `setup.bat`, `run-dev.bat`, `build.bat`, `installer.iss`, `.github/workflows/windows-release.yml`, and `tests/test_desktop_integration.py`.
- **Core Gaze Tracking, Calibration, Overlay & Dashboard (`b24d358`, `b25d279`, `31b6124`, `281791e`)**:
  - `camera/capture.py` (threaded MSMF-preferred capture, `_acquire_capture()`, latest-frame mailbox), `tracking/` (`face_tracker.py`, `head_pose.py`, `eye_tracker.py`, `gaze_estimator.py`, `pipeline.py`), `calibration/` (`regression.py`, `calibrator.py`, `accuracy_test.py`), `filters/one_euro.py`, `overlay/virtual_cursor.py`, `ui/dashboard.py`, `main.py`, `benchmark.py`, `setup_windows.ps1`, initial docs, and GitHub templates/CI.

### Fixed

- `build.bat`, `setup.bat`, `run-dev.bat` (`489d336`): converted LF-only batch scripts to CRLF (`cmd.exe` failed to resolve `:try_pyinstaller`) and removed unescaped parentheses inside `else (...)` in `build.bat`.
- `desktop/startup.py`, `tests/test_grid_mode.py` (`79e33c1`): switched `winreg.OpenKey` → `winreg.CreateKeyEx` for fresh Windows runners and guarded Win32 `GWL_EXSTYLE` assertions behind `app.platformName() == "windows"` for offscreen CI runs.

[Unreleased]: https://github.com/PRN-6/EYE/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/PRN-6/EYE/releases/tag/v0.1.0
