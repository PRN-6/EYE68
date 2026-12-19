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

## Verified Packaging Findings (2026-12-19)

Recorded in `README.md` and `dist/selftest.json` *(captured prior to commits `ac6a68b` and `a3e87e1`)*:

| Packager | Result | Notes |
| --- | --- | --- |
| **Nuitka 4.4.4 + MSVC 14.5** | Compiled 1,608 C files (~26m42s) | `--self-test` caught two `mediapipe 1.2.3` issues: eager `matplotlib.pyplot` import in `drawing_utils.py`, and `ctypes`-loaded `mediapipe\tasks\c\libmediapipe.dll` (69.3 MB). Both are fixed via `_ensure_mediapipe_drawing_stub()` (`tracking/face_tracker.py`) and explicit DLL bundling in `build.bat`. |
| **PyInstaller 6.22.3 (fallback)** | Built cleanly (~2m16s, ~520.6 MB unpacked) | Passed all `--self-test` checks (`all_required_passed: true`) even with Python directories stripped from `PATH`, empty `PYTHONPATH`/`PYTHONHOME`, and isolated `EYE68_DATA_DIR`. Produced `dist\EYE68-Setup-x64.exe` (`145,368,449` bytes / `~138.6 MiB`). |

### Self-Test Checks Verified (`dist/selftest.json`)

- `data_dir_writable`: `true`
- `icon_present`: `true`
- `notices_present`: `true`
- `onnxruntime`: `true` (`1.31.1`, `CPUExecutionProvider` / `AzureExecutionProvider`)
- `mediapipe_model`: `true` (`face_landmarker.task`, `3,758,596` bytes)
- `virtual_cursor_overlay`: `true` (`ex_style=0x80800a8`, `1920×1080 @ 125%`)
- `system_tray`: `true` (`available: true`)
- `webcam`: `true` (`Camera 0 (MSMF, 1280x720)`)

> **Before tagging a public release:**
> 1. Rebuild `dist\EYE68-Setup-x64.exe` from `HEAD` (after committing current working-tree edits) so `hand_landmarker.task`, `mobileone_s0_gaze.onnx`, `uiautomation`, `comtypes`, invisible-by-default Grid Snap, and gesture updates are verified inside the bundle.
> 2. Test `EYE68-Setup-x64.exe` on a clean Windows 10/11 VM/PC without Python installed.
> 3. Optionally add `Pillow` and `hand_landmarker.task` entries explicitly to `THIRD_PARTY_NOTICES.txt`.

## GitHub Actions Release Workflow

`.github/workflows/windows-release.yml` runs on tag push (`v*`) or manual `workflow_dispatch` (input: `builder` = `auto` / `nuitka` / `pyinstaller`):

1. Creates `.venv`, installs `requirements.txt` + build tools.
2. Downloads `face_landmarker.task`, `hand_landmarker.task`, and `mobileone_s0_gaze.onnx`, and generates `assets/eye68.ico`.
3. Runs `pytest -v`.
4. Installs Inno Setup 6 via Chocolatey.
5. Runs `build.bat` and uploads `dist\EYE68-Setup-x64.exe` and `dist\selftest.json` as artifacts.
