# Development & Testing Guide

## Prerequisites

- **Windows 11** (primary target; tested on Ryzen 5 8645HS / Radeon 760M / 16 GB RAM class hardware)
- **Python 3.10 – 3.12** (Python 3.12 recommended; wheels for MediaPipe, PySide6, and SciPy are stable)
- Ordinary USB or integrated laptop webcam

## Setup

Run the automated Windows setup script from the repository root:

```powershell
.\setup_windows.ps1
```

Or pass `-RunTests` to run `pytest` immediately after setup:

```powershell
.\setup_windows.ps1 -RunTests
```

Manual setup:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`models/face_landmarker.task` is included in the repository so EYE68 runs **100% offline** after dependency installation.

## Running the Application

```powershell
.\.venv\Scripts\python.exe main.py
```

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

For headless environments (such as CI), set `QT_QPA_PLATFORM=offscreen`:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -v
```

Note: Win32 `GWL_EXSTYLE` assertions in `tests/test_overlay_and_safety.py` execute when running on native Windows with `QT_QPA_PLATFORM=windows`.

### Test Suite Overview

| Test File | Coverage |
| --- | --- |
| `tests/test_one_euro.py` | 1D noise smoothing, 2D fast saccade tracking, outlier rejection vs confirmed saccades, blink freeze, tracking-loss fade, boundary clamping, confidence-adaptive smoothing |
| `tests/test_coordinate_mapping.py` | `ScreenInfo` physical/logical/norm roundtrips across 100%–200% DPI & multi-monitor offsets, clamping, `AppSettings` JSON roundtrip |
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

Host: Windows 11 (`10.0.26300`), Python `3.12.10`, 6 physical / 12 logical cores (Ryzen 5 8645HS class), `15.2 GB` RAM, `HP Wide Vision HD Camera`.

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
- Keep hardware, tracking math, UI rendering, and headless session state machines strictly decoupled so core logic stays unit-testable without a display or webcam.
- Never serialize untrusted or model state with `pickle`; use versioned JSON schemas.
- Never introduce OS mouse movement/click injection APIs in Phase 1.
- Update [UPDATES.md](./UPDATES.md) and [CHANGELOG.md](../CHANGELOG.md) in every PR describing what was added, updated, or changed.
