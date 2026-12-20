# Updates Log (Added, Updated & Changed)

A chronological, module-level tracker so contributors can quickly see **what was added, updated, and changed** across commits without digging through raw diffs.

- Formal release notes: [CHANGELOG.md](../CHANGELOG.md)
- Documentation hub: [docs/README.md](./README.md)

---

## Unreleased — `feat/three-finger-pinch-and-two-hand-control` (2026-12-20)

### Added / Changed (Session Dashboard, Free Gaze & Safe Click Defaults)

| Path | What Changed | Why / Notes |
| --- | --- | --- |
| `ui/dashboard.py`, `ui/preview.py`, `docs/images/dashboard-session.png` | Redesigned session dashboard with camera preview, movement-mode selector (`Free gaze`, `Fixation`, `Open hand`, `Blink`), calibration/drift/test controls, and `"Use two hands to start and stop"` / `"Allow gesture clicks in Windows"` checkboxes. | Cleaner everyday layout matching the updated user guide and README screenshot. |
| `config/settings.py`, `desktop/tray.py`, `interaction/click_executor.py` | Defaulted `InteractionSettings.enable_click_actions = False` for new configs, renamed tray toggle to `Grid Snap`, validated `AppSettings.load()` root dict type, and checked Win32 `SendInput` return values with best-effort left-button release fallback. | Safer first-run defaults and resilient click dispatch. |
| `filters/one_euro.py`, `overlay/virtual_cursor.py`, `tracking/`, `calibration/`, `main.py`, `benchmark.py` | Added Free gaze adaptive smoothing & velocity carryover, isolated continuously moving accuracy-test filter, `Correct drift` safety retention, and seeded `--no-camera` motion benchmark. | Improves free-pointing feel and separates test evaluation from pinning/grid modes. |
| `tests/test_session_and_motion.py`, `tests/test_tracking_math.py` | Added `8` session/motion tests and expanded tracking-math tests to `8` (`9` modules / **`75 passed`**). | Verifies free-gaze motion, safe defaults, and accuracy-test isolation. |

### Commits `bd8afd5` & `0405da9` — 3-Finger Pinch Cycle, 2-Hand Start/Stop & Strict Click Checks

| Path | What Changed | Why / Notes |
| --- | --- | --- |
| `config/settings.py` | Added `InteractionSettings.two_hand_start_enabled = True`, `two_hand_start_hold_frames = 4`. | Enables hands-free start/stop standby by default (disable in Settings to release camera when idle). |
| `interaction/gesture_controller.py` | Extracted `is_open_hand_pose()`; added `_is_finger_closed()`, `_is_thumb_closed()`, and `TwoHandStartDetector(hold_frames, min_hold_sec)`; mapped **3-finger pinch (`thumb + index + middle`) → `PINCH_CYCLE`** (latched until both fingers release) and **thumb + index pinch ONLY → `SINGLE_CLICK`** (`middle_pinch_ratio >= max(open_ratio, close_ratio + 0.14)`, `4`-frame confirmation hold so staggered 3-finger pinches cancel click buildup), plus strict closed-thumb / curled-finger checks on 1- and 2-finger pose clicks. | Eliminates accidental clicks when pinching 3 fingers or holding an "L" / half-open hand shape (`550 ms` mutual release guards). |
| `tracking/hand_tracker.py` | Set `num_hands=2` on MediaPipe `HandLandmarker`; added `hand_count` and `open_hand_count` on `HandSnapshot`; added `set_standby_only(bool)` (`stride=3` idle standby throttle, ~10 Hz on 30 FPS camera). | Supports 2-hand start standby and 2-open-hand stop detection on the single shared camera stream. |
| `main.py`, `overlay/discovery_overlay.py` | Added `STANDBY (2 HANDS)` / `STANDBY (1/2 HANDS)` startup loop, seamless camera handoff into `start_tracking()`, `_two_hand_stopper` (`hold_frames=5`, `min_hold_sec=0.55 s`, release-latched, `2.0 s` cooldown), `rearm_standby=False` on **Emergency Stop (`Ctrl+Alt+Shift+E`)** / errors, and updated hints (`3-finger pinch to cycle`, `Pinch thumb+index+middle to cycle`). | Hands-free toggle without webcam flicker or instant bounce; Emergency Stop releases camera immediately. |
| `tests/test_interaction.py` | Added early-release and staggered 3-finger pinch tests, strict thumb/finger rejection tests, 2-hand start & 2-open-hand stop tests (`13` tests in `test_interaction.py`). | All `75` tests pass (`pytest -q`). |

### Commit `cfda772` (PR #4 `5be360a`) — Desktop Icon Discovery & Foreground Re-scan

| Path | What Changed | Why / Notes |
| --- | --- | --- |
| `interaction/element_detector.py` | Added `_find_desktop_listview_hwnd()` (`Progman`/`WorkerW` → `SHELLDLL_DefView` → `SysListView32`), skipped bare desktop containers & `#32769` in `FindAllBuildCache`, added `win32gui.GetAncestor(hwnd, GA_ROOT)` fast path (64-hop fallback), exempted compact named icon tiles (`w ≤ 160`, `h ≤ 140`) in `_dedupe_and_sort()`. | Fixes missed Windows Desktop icons and truncated parent walks inside deep Chromium/Electron apps. |
| `main.py` | Added `_current_external_fg_hwnd()` / `_last_scan_fg_hwnd` re-scan trigger on external window changes (when not element-locked) plus 1-shot `0.65 s` empty retry in Grid Mode. | Automatically re-scans the same cell after minimizing or switching windows. |
| `tests/test_interaction.py` | Added `test_element_dedupe_keeps_compact_desktop_icon_tiles_without_patterns`. | Confirms desktop icon tiles survive pattern-less filtering while wide/tall static Chromium bullet rows drop. |

*(PR #1 `docs/readme-screenshots`, PR #2 `fix/strict-one-finger-click`, and PR #4 `fix/desktop-element-discovery` are merged into this branch via `0405da9`.)*

---

## Release `v0.1.0` — Pre-release (2026-12-19, tag `v0.1.0` @ `489d336`)

### Release Prep, Packaging Fixes & GitHub Pages (`fcc65b4`–`489d336`)

| Commit / Path | What Changed | Notes |
| --- | --- | --- |
| `489d336` — `packaging/eye68.spec` | Added `sklearn.kernel_ridge` and `sklearn.metrics.pairwise` hidden imports | Ensures `rbf_kernel_ridge` works in standalone PyInstaller builds. |
| `489d336` — `build.bat`, `setup.bat`, `run-dev.bat`, `.gitattributes` | Converted batch files to CRLF, added `*.bat text eol=crlf`, fixed unescaped `(ISCC.exe)` inside `else (...)` | Prevents `cmd.exe` label-lookup and syntax errors. |
| `489d336` — `.github/workflows/windows-release.yml` | Added `permissions: contents: write`, defaulted tag builds to `pyinstaller`, added `softprops/action-gh-release@v2` (`prerelease: true`) | Auto-publishes `EYE68-Setup-x64.exe` and `selftest.json` on `v*` tag push. |
| `489d336` — `CHANGELOG.md`, `site/` | Tagged `v0.1.0` pre-release changelog & added download links to the GitHub Pages site | Links directly to `releases/latest`. |
| `79e33c1` — `desktop/startup.py`, `tests/test_grid_mode.py` | Used `winreg.CreateKeyEx` for HKCU Run key; guarded Win32 `GWL_EXSTYLE` test behind `app.platformName() == "windows"` | Fixes Windows CI offscreen test failures. |
| `fcc65b4`, `c2ac1f6`, `79e33c1` — `site/`, `.github/workflows/pages.yml` | Added multi-page GitHub Pages documentation site & deploy workflow (`enablement: true`) | Deploys `site/` to GitHub Pages on push to `main`. |

---

## Commit `dd98033` — Default invisible Grid Snap, hidden circle & free-mode dead-zone (2026-12-19)

### Added

| Path | What Was Added | Notes |
| --- | --- | --- |
| `config/settings.py` | `GridSettings.show_grid_overlay=False` | Keeps 4×4 grid targeting active while hiding grid lines, cell box, and labels until explicitly toggled ON. |
| `desktop/tray.py` | Checkable **Show Grid Overlay** tray action (`toggle_grid_visibility_requested`, `set_grid_visibility_checked()`) | Lets users reveal/hide the grid overlay independently of Grid Snap. |
| `main.py` | `_on_grid_visibility_toggled()` + `24 px` dead-zone & `140 ms` smooth glide in non-grid mode | Eliminates free-mode cursor micro-jitter and keeps tray/dashboard/overlay visibility states synced. |
| `ui/dashboard.py` | **Grid: Visible / Hidden** button & **Show grid overlay** Settings checkbox | Exposes independent grid-overlay visibility controls. |
| `tests/test_grid_mode.py` | `test_grid_visibility_toggle_hides_overlay_without_disabling_cells()` | Verifies targeting cells stay active when the overlay is hidden; suite now totals **`59 passed`**. |

### Changed / Updated

| Path | What Changed | Why |
| --- | --- | --- |
| `config/settings.py`, `desktop/tray.py` | Flipped defaults: `GridSettings.enabled` `False → True`, `InteractionSettings.show_circle` `True → False`, `GridSettings.show_grid_overlay=False`. | Launches out-of-the-box with clean, clutter-free **invisible 4×4 Grid Snap** (no distracting lines or dashed circle unless enabled). |
| `overlay/grid_overlay.py` | Hides widget and skips `paintEvent()` whenever `not enabled or not show_grid_overlay` (while `cells` stay populated). | Ensures zero visual overlay overhead when running invisible Grid Snap. |
| `ui/dashboard.py` | Renamed button `Grid` → `Grid Snap`; moved `Circle: Visible / Hidden` to row 3 (`colspan=2`). | Clarifies snapping vs overlay visibility controls in the dashboard. |
| `tests/test_grid_mode.py` | Updated default assertions and `test_grid_overlay_win32_styles()` to pass `show_grid_overlay=True`. | Matches new invisible-by-default grid UX (`14` tests total in `test_grid_mode.py`). |

---

## Commit `d35edbb` — Hold-debounced 1-/2-finger click gestures, circle toggle & overlay polish (2026-12-19)

### Added

| Path | What Was Added | Notes |
| --- | --- | --- |
| `config/settings.py` | `InteractionSettings.show_circle=True`, `finger_click_hold_frames=5`, `finger_click_release_frames=3`, `GridSettings.max_elements_per_cell=80` | Adds circle outline visibility toggle, click-pose hold/release debounce, and higher per-cell element scan cap. |
| `overlay/discovery_overlay.py`, `overlay/grid_overlay.py` | `set_show_circle(visible)` | Lets users hide the outer dashed discovery/grid circles while keeping element bounding boxes, numbered badges, and status pills visible. |
| `desktop/tray.py` | Checkable **Show Circle** action (`toggle_circle_requested`, `set_circle_checked()`) | Toggles circle outlines straight from the system tray. |
| `tests/test_grid_mode.py` | `test_show_circle_toggle_hides_circles_and_roundtrips()` | Total grid tests: `13` (`58 passed` overall). |

### Changed / Updated

| Path | What Changed | Why |
| --- | --- | --- |
| `interaction/gesture_controller.py` | Replaced delayed one-finger downward-tap timer with hold-debounced **1 finger (index only) = `SINGLE_CLICK` once per hold** and **2 fingers (index + middle only) = `DOUBLE_CLICK` once per hold** (`hold=5` frames, latched until neutral for `release=3` frames; `flush_timers()` is now a no-op; open-hand mid-transition guard blocks stray clicks). | Faster, far more deterministic click gestures with zero accidental repeats or double-click timer lag. |
| `overlay/grid_overlay.py` | Lowered active-cell fill alpha (`42/26 → 24/14`). | Keeps underlying apps easier to read through the highlighted grid cell. |
| `overlay/discovery_overlay.py` | Updated pill hint to `1-finger=click  2-finger=double`. | Matches the redesigned click gestures. |
| `main.py`, `ui/dashboard.py` | Added **Circle: Visible / Hidden** button in Controls + Settings checkbox, synced tray/dashboard/overlays, and applied `max(max_detected_elements, max_elements_per_cell)` on Grid Mode scans. | Prevents dense grid cells from truncating at free-ring limits and gives instant circle visibility control. |
| `tests/test_interaction.py` | Replaced `test_one_finger_single_and_double_click` with `test_one_finger_single_click_and_two_finger_double_click_fire_once()`. | Verifies latched 1-finger click and 2-finger double-click behavior. |

---

## Commit `60dd140` — Strict grid-cell ownership & discovery pill placement (2026-12-19)

### Added

| Path | What Was Added | Notes |
| --- | --- | --- |
| `tests/test_grid_mode.py` | `test_strict_grid_cell_ownership_excludes_neighbor_elements()` | Confirms neighboring cell controls never bleed into the active grid cell scan. |

### Changed / Updated

| Path | What Changed | Why |
| --- | --- | --- |
| `interaction/element_detector.py` | Switched `clip_rect` membership test from `_rects_intersect` to strict center-in-cell ownership (`cl <= ecx < cr and ct <= ecy < cb`). | Eliminates duplicate/neighboring items from adjacent grid cells. |
| `overlay/discovery_overlay.py` | Added `clip_rect_phys` parameter; anchors the compact status pill snugly below the active grid cell (or ring). | Prevents the status pill from obscuring items inside tall cells. |
| `main.py` | Added `_ring_clip_rect_phys`, `_ring_hold_anchor`, `_last_scanned_grid_cell_idx`, and `hold_anchor` argument to scan helpers. | Restricts Grid Mode scans strictly to the active cell and only re-pins when requested. |

---

## Commit `e5b99b3` — Calibration-anchored gaze grid selection & cursor smoothing (2026-12-19)

### Added

| Path | What Was Added | Notes |
| --- | --- | --- |
| `calibration/calibrator.py` | `CalibrationProfile.calibration_anchors` | Saves per-target design-space centroids (`centroid_design`), `cv_error_px`, sample count, and mean predicted `(pred_u, pred_v)` in profile JSON. |
| `overlay/grid_overlay.py` | `CalibrationAnchor`, `build_calibration_anchors()`, `select_grid_cell_calibrated()` | Matches live design-space features against calibration target centroids (with backward-compatible inference from `model.x_fit` for older RBF profiles), scales overlap radius from `cv_mean_px`, and blends Gaussian anchor probabilities with overlap fractions (broader sigma on high-error corner targets). Exported from `overlay/__init__.py`. |
| `config/settings.py` | `GridSettings.switch_margin=0.14`, `cell_switch_dwell_ms=220.0`, `cursor_glide_ms=420.0`, `use_calibration_matching=True` | Adds hysteresis, dwell delay, smooth glide timing, and toggle for calibration-anchored matching. |
| `overlay/virtual_cursor.py` | `tick_animation()`, `smooth_glide`, `glide_ms`, `now_ts` | Calm smoothstep ease-in-out glide (`t^2 * (3 - 2t)`) advanced at 60 Hz UI refresh rate. |
| `tests/test_grid_mode.py` | 4 new tests (total `11`) | Covers border-flicker hysteresis, smooth glide interpolation/settling, inward-corner anchor snapping, and backward-compatible RBF anchor inference. |

### Changed / Updated

| Path | What Changed | Why |
| --- | --- | --- |
| `filters/one_euro.py` | Computes confidence-adaptive One Euro filter **strictly once per frame**; softens steering cutoff slightly in open-hand mode (`min_cutoff_eff ≥ max(0.55, 1.15 * min_cutoff)`, `beta_eff ≥ max(0.004, 1.2 * beta)`). | Keeps `dt` and derivative velocity accurate across every mode and prevents cursor whipping across cells while steering. |
| `main.py` | Loads calibration grid anchors (`_refresh_grid_anchors()`), adds pending-cell dwell timer (`cell_switch_dwell_ms`), switches Grid Mode to `select_grid_cell_calibrated()`, and drives smoothstep `tick_animation()` / `smooth_glide`. | Prevents cell border flicker and delivers calm, accurate grid transitions. |
| `ui/dashboard.py` | Added **Cell hold delay (ms)** (`0`–`800`), **Cursor glide time (ms)** (`120`–`1000`), and calibration-matching toggle in Grid Mode settings. | Exposes grid stability & glide tuning directly in the UI. |
| `tests/test_one_euro.py` | Expanded assertions for single-pass calm steering behavior. | Verifies updated filter contract. |

---

## Commit `a3e87e1` — Gaze grid mode overlay and refined interaction, detection, and smoothing (2026-12-19)

### Added

| Path | What Was Added | Notes |
| --- | --- | --- |
| `overlay/grid_overlay.py` | `GridCell`, `GridOverlay`, `build_grid_cells()`, `circle_rect_overlap_area()`, `select_best_grid_cell()` | Optional click-through fullscreen `R×C` grid overlay (default `4×4`). Computes vectorized circle-rectangle overlap area, applies switch-margin hysteresis against border flicker, draws enclosing circle & live overlap circle while steering. |
| `config/settings.py` | `GridSettings` (`enabled=False`, `rows=4`, `cols=4`, `show_grid_lines`, `show_cell_labels`, `grid_line_opacity=0.24`, `scan_full_cell=True`) | Wired into `AppSettings.grid` and exported from `config/__init__.py`. |
| `tests/test_grid_mode.py` | 7 unit tests | Covers grid partitioning, circle-rect overlap area accuracy, highest-area selection across borders, settings roundtrip, and Win32 overlay styles. |
| `docs/reference/GRID_MODE.md` | Grid Mode specification | Documents cell geometry, overlap selection, full-cell UIA clipping, and settings defaults. |

### Changed / Updated

| Path | What Changed | Why |
| --- | --- | --- |
| `interaction/element_detector.py` | Major upgrade: batched cross-process `FindAllBuildCache` per top-level window (up to 3 windows under ring/cell), `clip_rect` full-cell scanning, `_probe_offsets()`, drops patternless wrapper containers, numbers all kept rows in reading order, raises default `max_detected_elements` `12 → 60`. | Faster, far more complete UI element detection across dense desktop apps, browsers, and Grid Mode cells. |
| `overlay/discovery_overlay.py` | Non-overlapping numbered badge placement and cleaner element highlight rendering. | Keeps labels readable when many elements are detected in a cell or ring. |
| `interaction/gesture_controller.py` | Added **open-hand gate** (`open_hand_hold_frames=2`, `open_hand_release_frames=2`, `move_cursor_active`) and **post-pinch click guard** (`post_pinch_click_guard_ms=550.0`); pinch release also starts guard window. | Lets users hold an open palm to steer freely and close to a fist / lower hand to lock dead-still, while stopping accidental clicks right after pinching. |
| `filters/one_euro.py` | Added `hold_ring_anchor()` and `release_ring_hold()`, plus open-hand gating support. | Keeps cursor firmly anchored while inspecting a discovery ring or grid cell and transitions cleanly when steering. |
| `config/settings.py` | Added `FilterSettings.open_hand_move_enabled=True`, `InteractionSettings.open_hand_*`, `pinch_repeat_hold_ms=0.0` (strictly 1 step per pinch), `post_pinch_click_guard_ms=550.0`; retuned `pinch_close_ratio` `0.34 → 0.37`, `pinch_open_ratio` `0.50 → 0.45`, `pinch_cooldown_ms` `280 → 260`, `one_finger_min_pinch_ratio` `0.58 → 0.56`. | Improves gesture reliability and ergonomics in live use. |
| `desktop/tray.py` | Added checkable **4×4 Grid Mode** action (`toggle_grid_mode_requested`, `set_grid_mode_checked()`). | Toggle Grid Mode directly from the system tray without opening the dashboard. |
| `tracking/pipeline.py`, `tracking/hand_tracker.py`, `main.py`, `ui/dashboard.py` | Wired `GridOverlay`, full-cell scan mode, open-hand move gating, and Grid Mode controls/sync across dashboard Controls, Settings, and tray. | Full end-to-end Grid Mode & gesture integration. |
| `tests/test_interaction.py`, `tests/test_one_euro.py` | Expanded to 8 interaction tests and 9 One Euro / stabilizer tests (+6 new tests covering post-pinch guard, open-hand move/fist-lock, wrapper dedupe, non-overlapping badges, probe offsets, and open-hand gating). | Verifies all refined gesture, detection, and locking behaviors. |

---

## Commit `ac6a68b` — Hybrid MobileOne-S0 neural gaze tracking, calibration & smoothing (2026-12-19)

### Added

| Path | What Was Added | Notes |
| --- | --- | --- |
| `models/mobileone_s0_gaze.onnx` | Offline MobileOne-S0 Gaze360 ONNX model (`4,974,521` bytes) | MIT-licensed (`yakhyo/gaze-estimation`); downloaded by `setup.bat`, `setup_windows.ps1`, and release CI; bundled into standalone builds. |
| `tracking/gaze_estimator.py` | `MobileOneGazeHybridBackend` (`mobileone_hybrid_v1`), `HYBRID_NN_FEATURE_NAMES` (19 features), `IRIS_FEATURE_NAMES` (upgraded to 15 features with `eyeLook*` blendshapes), `resolve_backend_name()`, `available_gaze_backends()`, Gaze360 bin decoding, padded mirrored face cropping | Runs on ONNX Runtime `CPUExecutionProvider`; `"auto"` picks `mobileone_hybrid_v1` when model + `onnxruntime` are available, else gracefully falls back to `iris_landmark_v1`. |
| `tracking/eye_tracker.py` | `_refine_iris_center_subpixel()` (bounded Timm & Barth gradient-dot-product refinement) + fused `eyeLook*` blendshapes (`bs_look_x`, `bs_look_y`, `bs_look_up`, `bs_look_down`) | Sharpens iris center localization on open full-res eye ROIs and leverages MediaPipe's CNN eye-look blendshapes at zero extra inference cost. |
| `calibration/regression.py` | Expanded candidate pool to 5+ models: `polynomial_deg2`, `ridge_gaze_only`, `ridge_linear`, `poly_ridge_pose`, and **`rbf_kernel_ridge`** (`KernelRidge`, RBF kernel) + `apply_drift_correction()` | Better captures nonlinear eyeball/screen mappings and supports fast post-calibration drift correction. |
| `calibration/calibrator.py` | `DriftCalibrationSession` (4-point quick drift fix), `TargetSampleBuffer`, head-drift guidance (`head_drift_warn_deg=7.0`), `CalibrationResultDialog` with `_ErrorHeatmapCanvas` | Visualizes per-target pixel error heatmap after calibration and fixes small posture drift in seconds without full recalibration. |
| `config/paths.py`, `config/settings.py` | `default_gaze_onnx_path()`, `TrackingSettings.gaze_backend="auto"`, `gaze_onnx_path=""`, `use_subpixel_pupil_refinement=True`, `CalibrationSettings.grid_points` default `9 → 16`, `head_drift_warn_deg=7.0`, `FilterSettings` Jump-and-Park fields (`fixation_median_window=7`, `fixation_glide_ms=160.0`, `fixation_lock_radius_px` `95 → 120`, `fixation_break_ms` `140 → 200`, `fixation_settle_radius_px` `42 → 55`, optional `blink_to_move_*`) | Configures hybrid neural gaze, better calibration defaults, and ultra-steady Jump-and-Park cursor transitions. |
| `THIRD_PARTY_NOTICES.txt` | Added #12 MobileOne-S0 Gaze360 ONNX (`yakhyo/gaze-estimation`, MIT) and #13 `uiautomation` & `comtypes` (Apache 2.0 / MIT) | Keeps bundled model & library notices current. |

### Changed / Updated

| Path | What Changed | Why |
| --- | --- | --- |
| `filters/one_euro.py` | Upgraded fixation-lock to **Zero-Shake Jump-and-Park**: rolling median window (`7` frames) + deterministic cubic ease-out glide (`160 ms`) at 60 FPS UI rate. | Eliminates wobble during transitions and makes cursor feel crisp and rock-steady. |
| `setup.bat`, `setup_windows.ps1`, `build.bat`, `packaging/eye68.spec`, `.github/workflows/windows-release.yml` | Download & bundle `models/mobileone_s0_gaze.onnx`. | Ensures offline hybrid neural gaze in dev, standalone builds, and release CI. |
| `benchmark.py` | Updated synthetic feature vector from 11 → 15 elements (`bs_look_*` blendshapes). | Matches upgraded `IRIS_FEATURE_NAMES`. |
| `tests/test_calibration_and_regression.py`, `tests/test_tracking_math.py`, `tests/test_one_euro.py` | Added tests for `rbf_kernel_ridge` roundtrip & drift correction, `eyeLook*` blendshapes & sub-pixel pupil refinement, `MobileOneGazeHybridBackend` bin decoding, and Jump-and-Park behavior. | Verifies neural hybrid tracking, drift correction, and upgraded stabilization. |
| `tracking/pipeline.py`, `main.py`, `ui/dashboard.py` | Connected `gaze_backend` resolution, 4-point quick drift fix UI, `CalibrationResultDialog` heatmap, and updated Jump-and-Park tuning controls. | Surfaces hybrid gaze and drift-fix workflows directly in the dashboard. |

---

## Commit `a14c981` — Add Phase 2 interaction modules and reorganize docs (2026-12-19)

- Added `tracking/hand_tracker.py` (`HandTrackerWorker`), `interaction/` (`element_detector.py`, `gesture_controller.py`, `click_executor.py`), `overlay/discovery_overlay.py`, `tests/test_interaction.py`, and `docs/` subfolders (`architecture/`, `guides/`, `reference/`).
- Added fixation-lock initial state machine in `filters/one_euro.py`, `_ensure_mediapipe_drawing_stub()` in `tracking/face_tracker.py`, `libmediapipe.dll` explicit bundling in `build.bat`, `uiautomation`/`comtypes` in `requirements.txt`, tray click toggle in `desktop/tray.py`, and updated `.gitignore` + `installer.iss` icon path.
- Updated safety audit in `tests/test_overlay_and_safety.py` to allow-list only `interaction/click_executor.py`.

---

## Earlier Commits

- **`859018a`** — Reorganized `docs/` into `architecture/`, `guides/`, and `reference/`, removed 5 duplicate flat markdown files, added `docs/reference/GRID_MODE.md`, and updated root docs & `.github/` templates.
- **`bae3282`** — Updated docs and changelog for desktop packaging (`30 passed`).
- **`ba03e12`** — Added Windows desktop integration (`desktop/`: single-instance guard, system tray, global hotkey `Ctrl+Alt+Shift+E`, opt-in HKCU startup), `assets/` icon generator, `packaging/` (`eye68.spec`, `version_info.txt`), `setup.bat`, `run-dev.bat`, `build.bat`, `installer.iss`, `.github/workflows/windows-release.yml`, and `tests/test_desktop_integration.py`.
- **`b7705d7`** — Added `config/paths.py` (dev/Nuitka/PyInstaller resolution & `%LOCALAPPDATA%\EYE68`), `THIRD_PARTY_NOTICES.txt`, and updated `LICENSE`.
- **`281791e`** — Added initial `docs/`, GitHub templates/CI, governance files, and `_acquire_capture()` camera refactor in `camera/capture.py`.
- **`31b6124`** — Added `tracking/pipeline.py`, `overlay/virtual_cursor.py`, `ui/dashboard.py`, `main.py`, `benchmark.py`, `setup_windows.ps1`, and initial 5 test modules.
- **`b25d279`** — Added `tracking/` (`face_tracker.py`, `head_pose.py`, `eye_tracker.py`, `gaze_estimator.py`) and `calibration/` (`regression.py`, `calibrator.py`, `accuracy_test.py`).
- **`b24d358`** — Initial scaffold (`pyproject.toml`, `requirements.txt`, `models/face_landmarker.task`, `config/settings.py`, `camera/capture.py`, `filters/one_euro.py`).

---

## Latest Verification Snapshot (`v0.1.0`, 2026-12-19)

- **Unit tests:** `.\.venv\Scripts\python.exe -m pytest -v` → **`59 passed`** across 8 test modules (`test_grid_mode.py`: `14` tests, incl. invisible Grid Snap default, overlay visibility toggle, strict cell ownership, calibration-anchored matching, smoothstep glide, and Win32 styles).
- **Compiled `v0.1.0` build & self-test (`dist/selftest.json`, `dist/selftest_clean.json`):** PyInstaller 6.22.3 + Inno Setup 6.7.3 produced **`dist\EYE68-Setup-x64.exe`** (`156,009,026` bytes / **`148.78 MB`**, SHA-256 `7D5862E7EBF1161DD695BA58BC4931136D79B8233270D2BF6A7524BB92649105`) bundling all 3 offline models (`face_landmarker.task`, `hand_landmarker.task`, `mobileone_s0_gaze.onnx`). Both self-tests returned `all_required_passed: true` (including with Python stripped from `PATH`/`PYTHONPATH`/`PYTHONHOME`). *(Clean Windows VM test without Python installed and code signing remain pending.)*
- **Live benchmark (`data/reports/benchmark_20261219_142106.json`, pre-MobileOne/Phase-2 baseline):**
  - `640×480` MSMF: `30.21` cam FPS, `29.99` proc FPS, `8.03 ms` inf mean (`9.80 ms` p95), `12.04 ms` latency mean (`16.45 ms` p95), `3.9%` norm. CPU, `388.8 MB` RSS.
  - `1280×720` MSMF: `30.22` cam FPS, `30.02` proc FPS, `9.14 ms` inf mean (`10.93 ms` p95), `14.60 ms` latency mean (`19.00 ms` p95), `8.8%` norm. CPU, `407.5 MB` RSS.
  - *(Re-run `benchmark.py` to measure `mobileone_hybrid_v1` CPU/latency alongside `HandTrackerWorker`.)*
- **Docs hygiene:** Duplicate flat files previously left at `docs/*.md` are removed; all docs live cleanly under `docs/architecture/`, `docs/guides/`, and `docs/reference/` alongside `docs/README.md` and `docs/UPDATES.md`.
- **Minor notice check:** `THIRD_PARTY_NOTICES.txt` includes #12 MobileOne-S0 Gaze360 ONNX and #13 `uiautomation`/`comtypes`; optionally add `Pillow` and `hand_landmarker.task` explicitly in a follow-up patch release.
