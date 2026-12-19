# Packaging & Release Guide

EYE68 builds into a standalone Windows x64 executable (`dist\EYE68\EYE68.exe`) and a non-admin per-user Inno Setup installer (`dist\EYE68-Setup-x64.exe`).

## Local Build Commands

```cmd
setup.bat --with-build   :: Install Nuitka, ordered-set, zstandard, PyInstaller, pillow, onnxruntime
build.bat                :: Auto: Nuitka standalone -> --self-test -> PyInstaller fallback -> Inno Setup
build.bat nuitka         :: Force Nuitka build
build.bat pyinstaller    :: Force PyInstaller fallback (packaging\eye68.spec)
```

## Build Pipeline Steps (`build.bat`)

1. Verifies `.venv\Scripts\python.exe` and `models\face_landmarker.task` (and generates `assets\eye68.ico` if missing).
2. **Primary build (Nuitka standalone):** compiles `main.py` with MSVC (`--msvc=latest`), `--windows-console-mode=disable`, `--enable-plugin=pyside6`, explicitly bundling:
   - `mediapipe\tasks\c\libmediapipe.dll` (69.3 MB `ctypes`-loaded DLL)
   - `models\face_landmarker.task`, `models\hand_landmarker.task`, and `models\mobileone_s0_gaze.onnx`
   - `assets\`, `THIRD_PARTY_NOTICES.txt`, `LICENSE`
   - `mediapipe.tasks.python.vision` and `onnxruntime`
   - Excludes unused heavy packages (`pytest`, `tkinter`, `matplotlib`, `torch`, `tensorflow`, `pandas`, `pyarrow`, `sounddevice`, etc.).
3. **Self-test gate:** runs `dist\EYE68\EYE68.exe --self-test --self-test-out dist\selftest.json`. If Nuitka build or runtime self-test fails in `auto` mode, falls back to **PyInstaller** (`packaging\eye68.spec`, which also bundles all 3 models, `uiautomation`, and `comtypes`).
4. **Installer (`installer.iss`):** locates Inno Setup 6 (`ISCC.exe`) and builds `dist\EYE68-Setup-x64.exe` with `PrivilegesRequired=lowest` (per-user non-admin install), LZMA2 max compression, embedded exe shortcut icons (`{app}\{#MyAppExeName}`), `LICENSE`, and `THIRD_PARTY_NOTICES.txt`.

## Verified Packaging Findings (`v0.1.0`, 2026-12-19)

| Packager | Result | Notes |
| --- | --- | --- |
| **PyInstaller 6.22.3 (`v0.1.0`, `489d336`)** | Built cleanly (`dist\EYE68-Setup-x64.exe`, `156,009,026` bytes / **`148.78 MB`**) | Bundles all 3 models (`face_landmarker.task`, `hand_landmarker.task`, `mobileone_s0_gaze.onnx`), `uiautomation`, `comtypes`, and `sklearn.kernel_ridge`/`sklearn.metrics.pairwise`. SHA-256: `7D5862E7EBF1161DD695BA58BC4931136D79B8233270D2BF6A7524BB92649105`. Passed `dist\selftest.json` and `dist\selftest_clean.json` (`all_required_passed: true`) with Python stripped from `PATH`/`PYTHONPATH`/`PYTHONHOME`. |
| **Nuitka 4.4.4 + MSVC 14.5 (pre-`ac6a68b` baseline)** | Compiled 1,608 C files (~26m42s) | `--self-test` caught two `mediapipe 1.2.3` issues: eager `matplotlib.pyplot` import in `drawing_utils.py`, and `ctypes`-loaded `mediapipe\tasks\c\libmediapipe.dll` (69.3 MB). Both are fixed via `_ensure_mediapipe_drawing_stub()` (`tracking/face_tracker.py`) and explicit DLL bundling in `build.bat`. |

### Self-Test Checks Verified (`dist/selftest.json` & `dist/selftest_clean.json`)

- `data_dir_writable`: `true`
- `icon_present`: `true`
- `notices_present`: `true`
- `onnxruntime`: `true` (`1.31.1`, `CPUExecutionProvider` / `AzureExecutionProvider`)
- `mediapipe_model`: `true` (`face_landmarker.task`, `3,758,596` bytes)
- `virtual_cursor_overlay`: `true` (`ex_style=0x80800a8`, `1920×1080 @ 125%`)
- `system_tray`: `true` (`available: true`)
- `webcam`: `true` (`Camera 0 (MSMF, 1280x720)`)

> **Remaining release follow-ups (post-`v0.1.0` pre-release):**
> 1. Test `EYE68-Setup-x64.exe` on a clean Windows 10/11 VM/PC without Python installed.
> 2. Add code signing to remove the Windows SmartScreen "Unknown publisher" warning.
> 3. Optionally add `Pillow` and `hand_landmarker.task` entries explicitly to `THIRD_PARTY_NOTICES.txt`.

## GitHub Actions Release Workflow

`.github/workflows/windows-release.yml` runs on tag push (`v*`) or manual `workflow_dispatch` (input: `builder` = `auto` / `nuitka` / `pyinstaller`, defaulting to `pyinstaller` for tag pushes):

1. Creates `.venv`, installs `requirements.txt` + build tools.
2. Downloads `face_landmarker.task`, `hand_landmarker.task`, and `mobileone_s0_gaze.onnx`, and generates `assets/eye68.ico`.
3. Runs `pytest -v`.
4. Installs Inno Setup 6 via Chocolatey.
5. Runs `build.bat` and uploads `dist\EYE68-Setup-x64.exe` and `dist\selftest.json` as artifacts.
6. On `refs/tags/v*`, publishes a GitHub Pre-release via `softprops/action-gh-release@v2` (`prerelease: true`, `generate_release_notes: true`) with `EYE68-Setup-x64.exe` and `selftest.json` attached.
