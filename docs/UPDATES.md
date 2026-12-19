# Updates Log (Added, Updated & Changed)

A chronological, module-level tracker so contributors can quickly review **what was added, updated, and changed** across commits and the current working tree without digging through raw diffs.

- Formal release notes: [CHANGELOG.md](../CHANGELOG.md)
- Documentation hub: [docs/README.md](./README.md)

---

## Working Tree (Unreleased — Phase 2 Interaction, Fixation-Lock & Packaging Fixes)

### Added

| Path | What Was Added | Notes |
| --- | --- | --- |
| `tracking/hand_tracker.py` | `HandTrackerWorker`, `HandSnapshot`, `HAND_CONNECTIONS` | Parallel offline MediaPipe `HandLandmarker` (`num_hands=1`) sharing `CameraCapture` frames, downscaled to max width `640`, throttled to `~15 Hz` when no hand is visible. Reuses `_ensure_mediapipe_drawing_stub()`. |
| `interaction/__init__.py` | Interaction package exports | Exports element detector, gesture recognizer, and click executor. |
| `interaction/element_detector.py` | `ElementDetector`, `DetectedElement` | Background COM/UIA worker scanning interactive Windows controls inside the circular discovery ring around the locked cursor (radial probe grid + bounded BFS, skips EYE68's own PID, innermost-wins dedupe, sorted by distance). |
| `interaction/gesture_controller.py` | `GestureRecognizer`, `GestureEvent`, `GestureEventType` | Distinguishes thumb-index pinch touch (`PINCH_CYCLE`) from one-finger downward tap (`SINGLE_CLICK` / `DOUBLE_CLICK`) with hysteresis, cooldowns, and double-click timer window. |
| `interaction/click_executor.py` | `ClickExecutor` | Isolated Win32 `SendInput` single/double-click dispatcher using virtual-desktop absolute coordinates and supporting `dry_run` mode. **Only** module permitted to dispatch OS click events. |
| `overlay/discovery_overlay.py` | `DiscoveryRingOverlay` | Click-through Win32 overlay rendering the dashed outer discovery ring, scanning radar sweep, numbered element bounding boxes, selected pill label, and expanding click ripple feedback. |
| `models/hand_landmarker.task` | Local MediaPipe hand model (`7,819,105` bytes) | Downloaded by `setup.bat` and release CI; bundled into standalone builds (ignored in git via `models/*.task`). |
| `tests/test_interaction.py` | 4 new unit tests | Covers circle/rect intersection & innermost-wins dedupe, pinch cycle hysteresis, one-finger single/double click, and `ClickExecutor` dry-run/disabled safety. |
| `docs/guides/USER_GUIDE.md` | End-user & calibration guide | Covers calibration, fixation-lock, discovery ring, hand gestures, tray icon, and emergency stop hotkey. |
| `docs/guides/PACKAGING_AND_RELEASE.md` | Build & packaging reference | Consolidates Nuitka 4.4.4 / PyInstaller 6.22.3 findings, `libmediapipe.dll`, `matplotlib` stub, Inno Setup, and `dist/selftest.json` results. |
| `docs/reference/INTERACTION_AND_GESTURES.md` | Phase 2 interaction spec | Documents UIA scan rules, gesture state machine thresholds, and `ClickExecutor` safety isolation. |

### Changed / Updated

| Path | What Changed | Why |
| --- | --- | --- |
| `config/paths.py`, `config/settings.py`, `config/__init__.py` | Added `default_hand_model_path()`, `InteractionSettings` (discovery ring, hand gesture, and click defaults), and `FilterSettings` fixation-lock fields; retuned `min_cutoff` `0.85 → 0.55`, `beta` `0.005 → 0.004`. | Centralizes Phase 2 configuration and eliminates stationary cursor micro-shake via fixation-lock. |
| `filters/one_euro.py` | Added fixation-lock state machine (`is_locked`, `is_element_locked`, `locked_duration_ms`), `snap_to_element()`, and `release_element_lock()`. | Holds cursor dead-still (`0.00 px` shake) once settled or snapped onto an element; unlocks only on deliberate gaze shift. |
| `tracking/pipeline.py` | Exposed `camera` property, `snap_to_element()`, and `release_element_lock()`. | Allows `HandTrackerWorker` to share the single webcam stream and lets pinch cycling snap cleanly. |
| `tracking/face_tracker.py` | Added `_ensure_mediapipe_drawing_stub()` before importing `mediapipe.tasks`. | Prevents `mediapipe 1.2.3`'s eager `drawing_utils` import from failing when unused `matplotlib` is excluded from standalone builds. |
| `overlay/__init__.py` | Exported `DiscoveryRingOverlay`. | Keeps overlay public API unified. |
| `desktop/tray.py` | Added checkable click-actions toggle (`toggle_click_actions_requested`, `set_click_actions_checked`). | Lets users disable/enable OS click actions instantly from the system tray. |
| `main.py` | Wired `HandTrackerWorker`, `ElementDetector`, `ClickExecutor`, `DiscoveryRingOverlay`, scan callback marshaling, pinch-to-cycle snap, finger-tap click dispatch, and tray click toggle. | Connects Phase 2 interaction cleanly off the tracking and UI hot paths. |
| `ui/dashboard.py` | Added `Cursor State`, `Discovery Ring`, and `Hand Gesture` telemetry rows, fixation-lock controls, and **Element Discovery Ring & Hand Gestures** settings group. | Surfaces live gesture/lock diagnostics and runtime toggles. |
| `tests/test_one_euro.py` | Expanded to 6 tests covering fixation-lock behavior. | Verifies zero-shake lock and deliberate unlock behavior. |
| `tests/test_overlay_and_safety.py` | Renamed safety test to `test_only_click_executor_may_dispatch_os_click_events`, allow-listing only `interaction/click_executor.py`. | Preserves strict OS-input isolation: gaze tracking, overlays, and UI still cannot call mouse-injection APIs. |
| `requirements.txt` | Added `uiautomation>=2.0.20` and `comtypes>=1.4` (`win32` only). | Required for native Windows UI Automation element discovery. |
| `setup.bat`, `.github/workflows/windows-release.yml` | Download `models/hand_landmarker.task` alongside `face_landmarker.task`. | Ensures offline hand-gesture support in dev and CI builds. |
| `build.bat`, `packaging/eye68.spec` | Explicitly bundle `mediapipe\tasks\c\libmediapipe.dll` (69.3 MB) and `models\hand_landmarker.task`; add `uiautomation`/`comtypes` hidden imports; narrow MediaPipe include; exclude heavy unrelated packages (`torch`, `tensorflow`, `pandas`, `sounddevice`, etc.); flatten `ISCC.exe` detection. | Fixes standalone Nuitka/PyInstaller bundling and shrinks build bloat. |
| `installer.iss` | Shortcut `IconFilename` changed from `{app}\assets\eye68.ico` to `{app}\{#MyAppExeName}`. | Uses the icon embedded directly inside `EYE68.exe`. |
| `.gitignore` | Simplified to ignore `.venv/`, `.build_tmp/`, `build/`, `dist/`, `__pycache__/`, `*.pyc`, `*.pyo`, `.pytest_cache/`, `data/`, `models/*.task`, and `*.tmp`. | Keeps repo clean across build artifacts and downloaded task models. |
| `README.md` | Added Phase 1 packaging findings and updated links/status for reorganized `docs/`. | Documents real measured Nuitka/PyInstaller build results. |
| `docs/` | Reorganized flat markdown files into `architecture/`, `guides/`, and `reference/`, keeping `README.md` and `UPDATES.md` at `docs/` top level. | Makes contributor navigation clear as the codebase spans tracking, desktop shell, packaging, and Phase 2 interaction. |

### Open Follow-Up Item Noted

- `THIRD_PARTY_NOTICES.txt` does not yet include `uiautomation`, `comtypes`, `Pillow`, or `hand_landmarker.task` — add those attributions before cutting a public release tag.
- `build.bat` / `installer.iss` / `packaging/eye68.spec` should be re-run cleanly after the Phase 2 working-tree edits are finalized, and `EYE68-Setup-x64.exe` tested on a clean Windows VM without Python.

---

## Commit History

### `bae3282` — Update documentation and changelog for desktop packaging (2026-12-19)
- Updated all 10 markdown files (`README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, and `docs/*`) to reflect commits `31b6124`–`ba03e12`, license change, `%LOCALAPPDATA%\EYE68`, and `30 passed` tests.

### `ba03e12` — Add Windows desktop integration, packaging, installer, and tests (2026-12-19)
- Added `desktop/` (`single_instance.py`, `tray.py`, `hotkey.py`, `startup.py`), `assets/` (`make_icon.py`, `eye68.png`, `eye68.ico`), `packaging/` (`eye68.spec`, `version_info.txt`), `setup.bat`, `run-dev.bat`, `build.bat`, `installer.iss`, `.github/workflows/windows-release.yml`, and `tests/test_desktop_integration.py` (7 tests).
- Updated `main.py` (`--minimized`, `--self-test`, `--self-test-out`, rotating file logs, multi-monitor `QScreen` switching), `ui/dashboard.py` (Windows Desktop Integration settings & close-to-tray), `config/settings.py` (`APP_VERSION`, `DesktopSettings`, `logs_dir`, dynamic `resolved_model_path()`), `tracking/face_tracker.py`, `benchmark.py`, and `requirements.txt` (`onnxruntime`, `pillow`).

### `b7705d7` — Update LICENSE, add THIRD_PARTY_NOTICES.txt and config/paths.py (2026-12-19)
- Added `config/paths.py` (dev/Nuitka/PyInstaller asset resolution & `%LOCALAPPDATA%\EYE68`) and `THIRD_PARTY_NOTICES.txt`.
- Updated `LICENSE` from MIT template to All Rights Reserved notice referencing `THIRD_PARTY_NOTICES.txt`.

### `281791e` — Add docs, README, repository metadata, and .gitignore (2026-12-19)
- Added initial `docs/`, GitHub templates, CI workflow, root governance files, `.gitignore`, and `.gitattributes`.
- Updated `camera/capture.py`: replaced `_choose_device_index()` with `_acquire_capture()` to avoid closing/reopening the webcam during startup/reconnect.

### `31b6124` — Add overlay, dashboard, pipeline, tests, benchmark, and setup script (2026-12-19)
- Added `tracking/pipeline.py`, `overlay/virtual_cursor.py`, `ui/dashboard.py`, `main.py`, `benchmark.py`, `setup_windows.ps1`, and initial 5 pytest modules.
- Retuned `FilterSettings` (`min_cutoff` `1.15 → 0.85`, `beta` `0.035 → 0.005`) and reordered sample rejection checks in `calibration/calibrator.py`.

### `b25d279` — Add tracking and calibration modules (2026-12-19)
- Added `tracking/` (`face_tracker.py`, `head_pose.py`, `eye_tracker.py`, `gaze_estimator.py`) and `calibration/` (`regression.py`, `calibrator.py`, `accuracy_test.py`).

### `b24d358` — Initial commit: EYE68 Phase 1 scaffold (2026-12-19)
- Added `pyproject.toml`, `requirements.txt`, `models/face_landmarker.task` (`3,758,596` bytes), `config/settings.py`, `camera/capture.py`, and `filters/one_euro.py`.

---

## Latest Verification Snapshot (2026-12-19)

- **Unit tests:** `.\.venv\Scripts\python.exe -m pytest -v` → **`35 passed in 4.10s`** (7 test modules, including `test_interaction.py`, fixation-lock tests, desktop integration tests, Win32 overlay styles, and `test_only_click_executor_may_dispatch_os_click_events`).
- **Compiled build self-test (`dist/selftest.json`, PyInstaller `EYE68.exe`):** `all_required_passed: true` — `data_dir_writable`, `icon_present`, `notices_present`, `onnxruntime 1.31.1`, `mediapipe_model` (`3,758,596` bytes), `virtual_cursor_overlay` (`ex_style=0x80800a8`, `1920×1080 @ 125%`), `system_tray` (`available: true`), `webcam` (`Camera 0 (MSMF, 1280x720)`). Installer present at `dist\EYE68-Setup-x64.exe` (`145,368,449` bytes). *(Rebuild after committing Phase 2 working-tree edits so `hand_landmarker.task` and `interaction/` are verified inside the bundle.)*
- **Live benchmark (`data/reports/benchmark_20261219_142106.json`, pre-Phase 2 baseline):**
  - `640×480` MSMF: `30.21` cam FPS, `29.99` proc FPS, `8.03 ms` mean inference (`9.80 ms` p95), `12.04 ms` mean latency (`16.45 ms` p95), `3.9%` normalized CPU, `388.8 MB` RSS.
  - `1280×720` MSMF: `30.22` cam FPS, `30.02` proc FPS, `9.14 ms` mean inference (`10.93 ms` p95), `14.60 ms` mean latency (`19.00 ms` p95), `8.8%` normalized CPU, `407.5 MB` RSS.
  - Microbenchmarks: `16-pt` regression fit `540.59 ms`, single prediction `18.0 µs`, One Euro update `4.12 µs`.
