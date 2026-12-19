# Development, Testing & Packaging Guide

## Prerequisites

- **Windows 11** (primary target; tested on Ryzen 5 8645HS / Radeon 760M / 16 GB RAM class hardware)
- **Python 3.10 – 3.12** (Python 3.12 recommended; wheels for MediaPipe, PySide6, SciPy, and ONNX Runtime are stable)
- Ordinary USB or integrated laptop webcam
- Optional (for standalone packaging): MSVC build tools (for Nuitka) and **Inno Setup 6** (`ISCC.exe`) for building `EYE68-Setup-x64.exe`

## Setup

### Quick Dev Setup (Recommended)

```cmd
setup.bat
```

Or include Nuitka and PyInstaller packaging dependencies:

```cmd
setup.bat --with-build
```

PowerShell setup script is also available:

```powershell
.\setup_windows.ps1 -RunTests
```

Manual setup:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`models/face_landmarker.task` and `assets/eye68.ico` are included in the repository so EYE68 runs **100% offline** after dependency installation.

## Running in Development Mode

```cmd
run-dev.bat
```

Or directly with CLI options:

```powershell
.\.venv\Scripts\python.exe main.py                # Normal GUI launch
.\.venv\Scripts\python.exe main.py --minimized    # Start hidden in system tray
.\.venv\Scripts\python.exe main.py --self-test --self-test-out selftest.json
```

Runtime data, profiles, reports, and rotating logs are stored in `%LOCALAPPDATA%\EYE68\` (override with `EYE68_DATA_DIR`).

## Building Standalone Executable & Installer

```cmd
build.bat               :: Auto: tries Nuitka standalone first, falls back to PyInstaller
build.bat nuitka        :: Force Nuitka build
build.bat pyinstaller   :: Force PyInstaller fallback (packaging\eye68.spec)
```

`build.bat`:
1. Generates `assets\eye68.ico` if missing (`assets\make_icon.py`).
2. Builds `dist\EYE68\EYE68.exe` (bundling `models\face_landmarker.task`, `assets\`, `THIRD_PARTY_NOTICES.txt`, `LICENSE`, `mediapipe`, `onnxruntime`, `cv2`, and required hidden imports).
3. Runs `dist\EYE68\EYE68.exe --self-test --self-test-out dist\selftest.json` to verify runtime imports, model loading, overlay, tray, and data dir.
4. If Inno Setup 6 (`ISCC.exe`) is installed, compiles `installer.iss` into `dist\EYE68-Setup-x64.exe` (per-user non-admin install).

Tagging `v*` (or manually dispatching `.github/workflows/windows-release.yml`) runs this pipeline in GitHub Actions and uploads `EYE68-Setup-x64.exe` and `selftest.json` as artifacts.

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Latest verified result (2026-12-19, Windows 11, Python 3.12.10): **`30 passed in 5.61s`**.

For headless environments (such as CI), set `QT_QPA_PLATFORM=offscreen`:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -v
```

Note: Native Win32 `GWL_EXSTYLE` assertions in `tests/test_overlay_and_safety.py` run when `QT_QPA_PLATFORM=windows`.

### Test Suite Overview

| Test File | Coverage |
| --- | --- |
| `tests/test_one_euro.py` | 1D noise smoothing, 2D fast saccade tracking, outlier rejection vs confirmed saccades, blink freeze, tracking-loss fade, boundary clamping, confidence-adaptive smoothing |
| `tests/test_coordinate_mapping.py` | `ScreenInfo` physical/logical/norm roundtrips across 100%–200% DPI & multi-monitor offsets, clamping, `AppSettings` JSON roundtrip |
| `tests/test_desktop_integration.py` | `%LOCALAPPDATA%\EYE68` data dir resolution, bundled assets, hotkey parser, HKCU startup toggle (default off), single-instance guard, negative-origin multi-monitor mapping, tray icon initialization |
| `tests/test_calibration_and_regression.py` | 9/16/25 grid generation, MAD pruning, Polynomial vs Ridge vs Poly-Ridge comparison with head motion, JSON serialization roundtrip, `CalibrationSession` rejections, `AccuracyTestSession` metrics |
| `tests/test_tracking_math.py` | Head-pose Euler sign conventions, synthetic iris screen-direction mapping, blink hysteresis & recovery cooldown, foreshortening-weighted binocular fusion, custom `GazeBackend` plugin registration |
| `tests/test_overlay_and_safety.py` | Static repository audit forbidding OS mouse/click injection APIs, `VirtualCursorOverlay` flags, Win32 extended styles, opacity, and hide behavior |

## Benchmarking

Run the live camera and pipeline benchmark:

```powershell
.\.venv\Scripts\python.exe benchmark.py --seconds 5
```

Or run without a webcam (synthetic blank-frame inference + microbenchmarks):

```powershell
.\.venv\Scripts\python.exe benchmark.py --no-camera
```

### Measured Baseline (`data/reports/benchmark_20261219_142106.json`)

Host: Windows 11 (`10.0.26300`), Python `3.12.10`, 6 physical / 12 logical cores (Ryzen 5 8645HS class), `15.2 GB` RAM, `HP Wide Vision HD Camera` (recorded prior to `ba03e12` desktop integration).

| Mode | Camera FPS | Processing FPS | Inference Mean / p95 | Latency Mean / p95 | CPU (norm.) | RAM RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `640×480` (MSMF) | 30.21 | 29.99 | 8.03 ms / 9.80 ms | 12.04 ms / 16.45 ms | 3.9% | 388.8 MB |
| `1280×720` (MSMF) | 30.22 | 30.02 | 9.14 ms / 10.93 ms | 14.60 ms / 19.00 ms | 8.8% | 407.5 MB |

Microbenchmarks:
- 16-point regression comparison & CV training: `540.59 ms`
- Single-frame model prediction (`predict_physical`): `18.0 µs`
- One Euro stabilizer update: `4.12 µs`

> DirectShow (`CAP_DSHOW`) was also probed on the same camera and capped at `16.6 FPS`, whereas Windows Media Foundation (`CAP_MSMF`) achieved `30.2–30.7 FPS` at both `640×480` and `1280×720`.

## Coding Conventions

- Python 3.10+ type annotations with `from __future__ import annotations`.
- Resolve bundled read-only assets and writable user data strictly via `config/paths.py` (never assume CWD or hard-coded repo paths).
- Keep hardware, tracking math, UI rendering, and headless session state machines decoupled so core logic stays unit-testable without a display or webcam.
- Never serialize untrusted or model state with `pickle`; use versioned JSON schemas.
- Never introduce OS mouse movement/click injection APIs in Phase 1.
- Update [UPDATES.md](./UPDATES.md), [CHANGELOG.md](../CHANGELOG.md), and (if dependencies change) [THIRD_PARTY_NOTICES.txt](../THIRD_PARTY_NOTICES.txt).
