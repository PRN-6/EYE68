# Changelog

All notable changes to **EYE68** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). For a module-by-module contributor breakdown including commit references, see [docs/UPDATES.md](./docs/UPDATES.md).

## [Unreleased]

- No unreleased changes recorded yet after commit `ba03e12`.

## [0.1.0] - 2026-12-19

### Added

- **Windows Desktop Integration (`ba03e12`)**:
  - `desktop/single_instance.py`: Win32 named mutex (`Local\EYE68_SingleInstance_Mutex`) and `QLocalServer` IPC focus wake.
  - `desktop/tray.py`: native Windows system tray icon and menu with live status/FPS tooltips.
  - `desktop/hotkey.py`: global emergency stop hotkey (`RegisterHotKey` + `QAbstractNativeEventFilter`, default `Ctrl+Alt+Shift+E`).
  - `desktop/startup.py`: opt-in per-user Windows startup entry (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, disabled by default, passes `--minimized`).
  - Multi-monitor target selection, `QScreen` hot-plug/geometry tracking, and negative-origin DPI mapping.
  - `main.py` CLI options (`--minimized`, `--self-test`, `--self-test-out`) and rotating file logging (`%LOCALAPPDATA%\EYE68\logs\eye68.log`).
  - `tests/test_desktop_integration.py` (7 tests; suite now totals `30 passed`).
- **Packaging, Installer & Release CI (`ba03e12`)**:
  - `assets/make_icon.py`, `assets/eye68.png`, `assets/eye68.ico`.
  - `packaging/eye68.spec` (PyInstaller fallback), `packaging/version_info.txt`.
  - `setup.bat`, `run-dev.bat`, `build.bat` (Nuitka standalone + `--self-test` + PyInstaller fallback), and `installer.iss` (non-admin per-user `EYE68-Setup-x64.exe`).
  - `.github/workflows/windows-release.yml` for tag/manual Windows installer builds.
  - Added `onnxruntime>=1.18,<2.0` and `pillow>=10.0,<13.0` to `requirements.txt`.
- **Paths & Third-Party Notices (`b7705d7`)**:
  - `config/paths.py`: unified asset resolution across source, Nuitka, and PyInstaller builds; writable data moved to `%LOCALAPPDATA%\EYE68` (`EYE68_DATA_DIR` override).
  - `THIRD_PARTY_NOTICES.txt`: licenses and attributions for bundled open-source components and models.
- **Docs & Repository Governance (`281791e`)**:
  - `docs/` suite (`README.md`, `UPDATES.md`, `ARCHITECTURE.md`, `CALIBRATION_AND_MATH.md`, `DEVELOPMENT.md`, `DECISIONS.md`, `LIMITATIONS_AND_ROADMAP.md`).
  - `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `.gitignore`, `.gitattributes`, `.github/workflows/ci.yml`, PR template, and issue templates.
- **Overlay, Dashboard, Pipeline & Tests (`31b6124`)**:
  - `tracking/pipeline.py`, `overlay/virtual_cursor.py` (`#D4FF00` click-through Win32 overlay), `ui/dashboard.py`, `main.py`, `benchmark.py`, `setup_windows.ps1`, and initial 5 pytest modules including the static Phase 1 cursor-safety audit.
- **Tracking & Calibration (`b25d279`)**:
  - `tracking/face_tracker.py`, `tracking/head_pose.py`, `tracking/eye_tracker.py`, `tracking/gaze_estimator.py` (`GazeBackend` ABC + `iris_landmark_v1`).
  - `calibration/regression.py` (Polynomial vs Ridge vs Poly-Ridge with held-out & target-grouped CV, JSON-only serialization), `calibration/calibrator.py` (9/16/25-pt calibration + MAD pruning + fullscreen UI), and `calibration/accuracy_test.py`.
- **Scaffold (`b24d358`)**:
  - `pyproject.toml`, `requirements.txt`, bundled offline `models/face_landmarker.task`, `config/settings.py`, `camera/capture.py`, and `filters/one_euro.py`.

### Changed

- `LICENSE` (`b7705d7`): changed from MIT template to All Rights Reserved notice referencing `THIRD_PARTY_NOTICES.txt` for third-party open-source components.
- `config/settings.py` (`ba03e12`): added `APP_VERSION`, `DesktopSettings`, `logs_dir`, and dynamic `TrackingSettings.resolved_model_path()` (`model_path=""` default).
- `config/settings.py` (`31b6124`): retuned `FilterSettings` defaults (`min_cutoff`: `1.15` → `0.85`, `beta`: `0.035` → `0.005`) for physical-pixel coordinates.
- `ui/dashboard.py` (`ba03e12`): added **Windows Desktop Integration** controls, app icon, versioned title, and minimize-to-tray close behavior.
- `tracking/face_tracker.py` & `benchmark.py` (`ba03e12`): resolve model paths dynamically via `settings.resolved_model_path()`.
- `camera/capture.py` (`281791e`): replaced `_choose_device_index()` with `_acquire_capture()` to avoid closing and reopening the webcam during startup/reconnect.
- `calibration/calibrator.py` (`31b6124`): reordered sample rejection checks so blinking, occlusion, and low-confidence frames classify accurately before generic `not features.is_valid`.
