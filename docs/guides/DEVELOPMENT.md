# Development & Testing Guide

## Prerequisites

- **Windows 11** (primary target; tested on Ryzen 5 8645HS / Radeon 760M / 16 GB RAM class hardware)
- **Python 3.10 – 3.12** (Python 3.12 recommended)
- Integrated or USB webcam
- Optional for packaging: MSVC build tools (Nuitka) and **Inno Setup 6** (`ISCC.exe`) — see [PACKAGING_AND_RELEASE.md](./PACKAGING_AND_RELEASE.md).

## Setup

```cmd
setup.bat               :: Creates .venv, installs requirements.txt, fetches all 3 offline models & icon
setup.bat --with-build  :: Also installs Nuitka and PyInstaller packaging tools
```

*(PowerShell alternative: `.\setup_windows.ps1 -RunTests`)*

Offline models downloaded to `models/`:
- `face_landmarker.task` (`3,758,596` B)
- `hand_landmarker.task` (`7,819,105` B)
- `mobileone_s0_gaze.onnx` (`4,974,521` B)

## Running in Development Mode

```cmd
run-dev.bat
```

CLI options on `main.py`:

```powershell
.\.venv\Scripts\python.exe main.py                                       # Normal launch
.\.venv\Scripts\python.exe main.py --minimized                           # Start hidden in tray
.\.venv\Scripts\python.exe main.py --self-test --self-test-out out.json  # Runtime self-test
```

User settings, calibration profiles, accuracy/benchmark reports, and rotating logs (`1 MB × 3`) live in `%LOCALAPPDATA%\EYE68\` (override with `EYE68_DATA_DIR`).

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Latest verified result (2026-12-20, Windows 11, Python 3.12.10, `feat/three-finger-pinch-and-two-hand-control`): **`75 passed`**.

For headless CI runs, set `$env:QT_QPA_PLATFORM = "offscreen"`. Native Win32 `GWL_EXSTYLE` checks run when `QT_QPA_PLATFORM=windows`.

### Test Suite Coverage (9 Modules, 75 Tests)

| Test Module | Tests | Coverage |
| --- | ---: | --- |
| `tests/test_calibration_and_regression.py` | 8 | 9/16/25 grid generation, MAD pruning, Polynomial vs Ridge vs Poly-Ridge vs **RBF KernelRidge**, JSON roundtrip, drift correction, `CalibrationSession` rejections, `AccuracyTestSession` metrics |
| `tests/test_coordinate_mapping.py` | 6 | `ScreenInfo` DPI roundtrips (100%–200%, negative origins), clamping, `AppSettings` JSON roundtrip |
| `tests/test_desktop_integration.py` | 7 | `%LOCALAPPDATA%\EYE68`, bundled assets, hotkey parser, HKCU startup toggle (default off), single-instance guard, negative-origin multi-monitor mapping, tray initialization |
| `tests/test_grid_mode.py` | 14 | Grid partitioning, overlap area accuracy, border selection & hysteresis, smoothstep glide, calibration-anchored corner snapping, RBF anchor inference, strict cell ownership, `show_circle`/`show_grid_overlay` defaults & invisible-overlay check, `GridSettings` roundtrip, Win32 overlay styles |
| `tests/test_interaction.py` | 13 | Element dedupe, wrapper pruning & desktop icon tile retention, non-overlapping badges, probe offsets, 3-finger pinch cycling hysteresis (incl. early middle-release), staggered 3-finger cancellation, index-only pinch click & fist/mutual guards, post-pinch click guard, open-hand move / fist-lock, 2-hand start & 2-open-hand stop detectors, strict closed-thumb 1-/2-finger click checks, `ClickExecutor` disabled & dry-run safety |
| `tests/test_one_euro.py` | 9 | 1D smoothing, 2D saccade tracking, outlier rejection vs confirmed saccades, blink freeze/fade/clamp, confidence-adaptive smoothing, Jump-and-Park fixation-lock, open-hand gating |
| `tests/test_overlay_and_safety.py` | 2 | Safety-isolation audit (only `interaction/click_executor.py` may call OS click APIs), `VirtualCursorOverlay` Win32 extended styles & opacity |
| `tests/test_session_and_motion.py` | 8 | Session dashboard controls, safe default click-actions off, Free gaze / Fixation / Open hand / Blink mode transitions, isolated accuracy-test filter |
| `tests/test_tracking_math.py` | 8 | Head-pose Euler signs, iris direction/blink/fusion, `eyeLook*` blendshapes & sub-pixel pupil refinement, `MobileOneGazeHybridBackend` bin decoding, pluggable `GazeBackend` registration |

## Benchmarking

```powershell
.\.venv\Scripts\python.exe benchmark.py --seconds 5
.\.venv\Scripts\python.exe benchmark.py --no-camera
```

### Measured Baseline (`data/reports/benchmark_20261219_142106.json`)

Recorded on Windows 11 (`10.0.26300`), Python `3.12.10`, 6C/12T Ryzen 5 8645HS class CPU, `15.2 GB` RAM, `HP Wide Vision HD Camera` *(pre-MobileOne-S0 / Phase-2 baseline — re-run `benchmark.py` for updated hybrid + hand-tracker numbers)*:

| Mode | Camera FPS | Processing FPS | Inference Mean / p95 | Latency Mean / p95 | CPU (norm.) | RAM RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `640×480` (MSMF) | 30.21 | 29.99 | 8.03 ms / 9.80 ms | 12.04 ms / 16.45 ms | 3.9% | 388.8 MB |
| `1280×720` (MSMF) | 30.22 | 30.02 | 9.14 ms / 10.93 ms | 14.60 ms / 19.00 ms | 8.8% | 407.5 MB |

Microbenchmarks (baseline): `16-pt` regression fit `540.59 ms`, single prediction `18.0 µs`, One Euro update `4.12 µs`.
*(DirectShow `CAP_DSHOW` capped at `16.6 FPS` on the same webcam.)*

## Coding Conventions

- Python 3.10+ type annotations with `from __future__ import annotations`.
- Resolve bundled read-only assets and writable user data strictly via `config/paths.py`.
- Keep tracking math, UIA discovery, gesture recognition, grid math, and session state machines headless and unit-testable.
- Never serialize models or settings with `pickle`; use versioned JSON.
- Keep all Win32 `SendInput` clicking strictly inside `interaction/click_executor.py`.
- Update [UPDATES.md](../UPDATES.md), [CHANGELOG.md](../../CHANGELOG.md), and (when dependencies/models change) [THIRD_PARTY_NOTICES.txt](../../THIRD_PARTY_NOTICES.txt).
