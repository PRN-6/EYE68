# Updates Log (Added, Updated & Changed)

A module-level tracker designed so contributors can quickly see **what was added, updated, and changed** across the repository without reading every raw diff.

For formal release notes by SemVer version, see [CHANGELOG.md](../CHANGELOG.md).

---

## Commit `ba03e12` — Windows desktop integration, packaging, installer, and tests (2026-12-19)

### Added

| Path | What Was Added | Notes |
| --- | --- | --- |
| `desktop/__init__.py` | Package exports | Exposes tray, hotkey, single-instance, and startup helpers. |
| `desktop/hotkey.py` | `GlobalHotkeyManager`, `parse_hotkey` | Registers a global Windows emergency stop hotkey (`RegisterHotKey` + `QAbstractNativeEventFilter`; default `Ctrl+Alt+Shift+E`, requires at least one modifier). |
| `desktop/single_instance.py` | `SingleInstanceGuard` | Win32 named mutex (`Local\EYE68_SingleInstance_Mutex`) + `QLocalServer` IPC (`EYE68_SingleInstance_IPC`) so relaunching focuses the existing dashboard window. |
| `desktop/startup.py` | `build_startup_command`, `get_startup_enabled`, `set_startup_enabled` | Opt-in per-user Windows auto-start in `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (disabled by default; launches with `--minimized`). |
| `desktop/tray.py` | `Eye68TrayIcon` | Native Windows system tray icon and menu (`Open EYE68`, `Start/Stop Tracking`, `Calibrate`, `Toggle Virtual Cursor`, `Settings`, `Exit`) with live status/FPS tooltips. |
| `assets/make_icon.py`, `eye68.png`, `eye68.ico` | App icon generator & generated assets | Supersampled `#D4FF00` almond-eye/cursor icon exported as `256×256` PNG and multi-size ICO (`16`–`256`). |
| `packaging/eye68.spec`, `packaging/version_info.txt` | PyInstaller fallback spec & Win32 version info | Bundles `models/face_landmarker.task`, `assets/`, `THIRD_PARTY_NOTICES.txt`, `LICENSE`, `mediapipe`, `onnxruntime`, `cv2`, and required `sklearn`/`win32` hidden imports; excludes unused heavy Qt extras. |
| `setup.bat`, `run-dev.bat`, `build.bat` | Windows dev & build scripts | `setup.bat --with-build` installs Nuitka/PyInstaller build deps; `build.bat` supports `auto`/`nuitka`/`pyinstaller`, runs `--self-test`, and invokes Inno Setup 6. |
| `installer.iss` | Inno Setup script | Builds per-user non-admin `dist\EYE68-Setup-x64.exe` with `LICENSE` and `THIRD_PARTY_NOTICES.txt`. |
| `.github/workflows/windows-release.yml` | Release build workflow | Tag (`v*`) / manual dispatch CI building, testing, packaging, self-testing, and uploading `EYE68-Setup-x64.exe` and `selftest.json`. |
| `tests/test_desktop_integration.py` | 7 new unit tests | Covers `%LOCALAPPDATA%\EYE68` resolution, bundled assets, hotkey parsing, HKCU startup roundtrip (default off), single-instance guard, negative-origin multi-monitor mapping, and tray initialization. |

### Changed / Updated

| Path | What Changed | Why |
| --- | --- | --- |
| `main.py` | Added CLI flags (`--minimized`, `--self-test`, `--self-test-out`), rotating file logging (`eye68.log`), single-instance guard, tray, global emergency hotkey, and multi-monitor `QScreen` switching/signals. | Turns EYE68 into a standalone Windows desktop app with safe shutdown and compiled self-verification. |
| `ui/dashboard.py` | Window title shows `v0.1.0` + app icon; added **Windows Desktop Integration** group (target monitor selector, global hotkey editor/Apply, minimize-to-tray, start-minimized, per-user startup toggle, open `%LOCALAPPDATA%\EYE68` button) and close-to-tray handling. | Exposes all desktop integration settings directly in the dashboard. |
| `config/settings.py`, `config/__init__.py` | Added `APP_VERSION`, `DesktopSettings`, `AppSettings.logs_dir`, and `TrackingSettings.resolved_model_path()` (default `model_path=""`); wired `default_data_dir()` and `default_model_path()` through `config/paths.py`. | Prevents stale hard-coded paths across dev/compiled builds and installs. |
| `tracking/face_tracker.py` | Uses `settings.resolved_model_path()` and updated missing-model error message to mention `setup.bat`. | Works cleanly in both source checkouts and packaged bundles. |
| `benchmark.py` | Uses `settings.tracking.resolved_model_path()`. | Matches dynamic model path resolution. |
| `requirements.txt` | Added `onnxruntime>=1.18,<2.0` and `pillow>=10.0,<13.0`. | Standalone compatibility, future neural gaze backends (e.g., L2CS-Net), and icon generation. |

---

## Commit `b7705d7` — Update LICENSE, add THIRD_PARTY_NOTICES.txt and config/paths.py (2026-12-19)

### Added

- `config/paths.py` — Unified asset/bundle/data path resolver supporting source runs, Nuitka (`__compiled__`), and PyInstaller (`sys._MEIPASS`). Moves writable user data (`settings.json`, `profiles/`, `reports/`, `logs/`) to `%LOCALAPPDATA%\EYE68` on Windows (`~/.eye68` elsewhere, overridable via `EYE68_DATA_DIR`).
- `THIRD_PARTY_NOTICES.txt` — Attribution and license references for Python, MediaPipe/`face_landmarker.task`, OpenCV, NumPy, SciPy, scikit-learn, PySide6/Qt, PyWin32, ONNX Runtime, psutil, and the One Euro Filter paper.

### Changed / Updated

- `LICENSE` — Replaced the initial MIT license text with an All Rights Reserved notice referencing `THIRD_PARTY_NOTICES.txt` for bundled open-source components.

---

## Commit `281791e` — Add docs, README, repository metadata, and .gitignore (2026-12-19)

### Added

- `docs/` suite (`README.md`, `UPDATES.md`, `ARCHITECTURE.md`, `CALIBRATION_AND_MATH.md`, `DEVELOPMENT.md`, `DECISIONS.md`, `LIMITATIONS_AND_ROADMAP.md`).
- Root community & repo files: `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `LICENSE` (later updated in `b7705d7`), `.gitignore`, `.gitattributes`, `.github/workflows/ci.yml`, `.github/PULL_REQUEST_TEMPLATE.md`, and `.github/ISSUE_TEMPLATE/`.

### Changed / Updated

- `camera/capture.py` — Replaced `_choose_device_index()` with `_acquire_capture()` returning `(cap, backend_name, idx)` directly, eliminating the redundant close-and-reopen during camera acquisition and improving reconnect error reporting.

---

## Commit `31b6124` — Add overlay, dashboard, pipeline, tests, benchmark, and setup script (2026-12-19)

### Added

- `tracking/pipeline.py` — Decoupled `TrackingPipeline` worker & immutable `TrackingSnapshot`.
- `overlay/virtual_cursor.py` — Compact `#D4FF00` click-through Win32 virtual cursor overlay with cached radial glow.
- `ui/dashboard.py` — Live annotated preview, telemetry, model comparison table, controls, and tuning UI.
- `main.py` — Per-Monitor V2 DPI-aware entry point and `Eye68Controller`.
- `benchmark.py` — Live camera, inference, latency, CPU/RAM, and microbenchmark CLI.
- `setup_windows.ps1` — PowerShell `.venv` setup and model verification script.
- `tests/` — Initial 5 test modules including the static Phase 1 cursor-safety audit.

### Changed / Updated

- `config/settings.py` — Retuned `FilterSettings` defaults (`min_cutoff`: `1.15` → `0.85`, `beta`: `0.035` → `0.005`) for physical-pixel coordinates (`1920×1080` at ~30 FPS).
- `calibration/calibrator.py` — Reordered sample-rejection checks so blinking, occlusion, and low confidence are classified explicitly before generic `not features.is_valid`.

---

## Commit `b25d279` — Add tracking and calibration modules (2026-12-19)

### Added

- `tracking/` (`__init__.py`, `face_tracker.py`, `head_pose.py`, `eye_tracker.py`, `gaze_estimator.py`).
- `calibration/` (`__init__.py`, `regression.py`, `calibrator.py`, `accuracy_test.py`).

---

## Commit `b24d358` — Initial commit: EYE68 Phase 1 scaffold (2026-12-19)

### Added

- `pyproject.toml`, `requirements.txt`, `models/face_landmarker.task` (`3,758,596` bytes).
- `config/` (`__init__.py`, `settings.py`), `camera/` (`__init__.py`, `capture.py`), `filters/` (`__init__.py`, `one_euro.py`).

---

## Latest Verification Snapshot (2026-12-19)

- **Unit tests:** `pytest -v` → **`30 passed in 5.61s`** (Windows 11, Python `3.12.10`, including Win32 extended overlay style checks, desktop integration tests, and the static Phase 1 cursor-safety audit).
- **Live benchmark** (`data/reports/benchmark_20261219_142106.json`, recorded prior to `ba03e12` desktop integration):
  - `640×480` MSMF: `30.21` cam FPS, `29.99` proc FPS, `8.03 ms` mean inference (`9.80 ms` p95), `12.04 ms` mean latency (`16.45 ms` p95), `3.9%` normalized CPU, `388.8 MB` RSS.
  - `1280×720` MSMF: `30.22` cam FPS, `30.02` proc FPS, `9.14 ms` mean inference (`10.93 ms` p95), `14.60 ms` mean latency (`19.00 ms` p95), `8.8%` normalized CPU, `407.5 MB` RSS.
  - Microbenchmarks: `16-pt` regression comparison fit `540.59 ms`, single prediction `18.0 µs`, One Euro stabilizer update `4.12 µs`.
- **Re-run note:** Re-run `benchmark.py` and `dist\EYE68\EYE68.exe --self-test` after packaging changes to capture fresh post-packaging metrics.

---

## How to Record New Updates

When submitting a PR, prepend a new section at the top under **Working Tree (Unreleased)** using **Added**, **Changed / Updated**, **Fixed**, and **Removed**.
