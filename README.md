# EYE68 — Phase 1: Eye-Controlled Virtual Cursor

![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D6)
![Python](https://img.shields.io/badge/python-3.10--3.12-3776AB)
![Offline](https://img.shields.io/badge/offline-100%25-success)
![Phase](https://img.shields.io/badge/phase-1%20virtual%20cursor-D4FF00?labelColor=171A21)
![License](https://img.shields.io/badge/license-MIT-blue)

**EYE68** is an offline, modular Windows application that tracks eye movements using an ordinary laptop webcam and renders an **independent `#D4FF00` virtual cursor** on the screen—without moving, hiding, replacing, or clicking the real Windows mouse cursor.

> **Phase 1 safety invariant:** EYE68 never calls `SetCursorPos`, `mouse_event`, `SendInput`, `ShowCursor(False)`, `QCursor.setPos`, `pyautogui`, or `pynput`. This is enforced by an automated static check in `tests/test_overlay_and_safety.py`.

---

## Features

- **Decoupled webcam pipeline** (`camera/capture.py`) — auto-detects cameras, prefers MSMF on Windows, uses a dedicated capture thread with a single-slot latest-frame mailbox (no frame queue buildup), and reconnects gracefully.
- **Eye & head-pose tracking** (`tracking/`) — MediaPipe Tasks API `FaceLandmarker` (478 landmarks including irises + blendshapes + 4×4 transform matrix), local eye-corner orthonormal basis, 3D head-canonical de-rotation, EAR + blendshape blink hysteresis with recovery cooldown, occlusion checks, confidence-weighted binocular fusion, and a pluggable `GazeBackend` interface ready for future models such as **L2CS-Net**.
- **Calibration & regression comparison** (`calibration/`) — fullscreen DPI-aware 9-, 16-, and 25-point animated calibration grids, motion/blink/confidence sample rejection, MAD outlier pruning, automatic comparison of **Polynomial (deg 2)** vs **Ridge (linear, gaze + pose)** vs **Ridge (poly deg 2 + pose)** using both held-out validation samples and target-grouped cross-validation, and plain JSON profile persistence (no `pickle`).
- **Independent virtual cursor overlay** (`overlay/virtual_cursor.py`) — compact borderless, transparent, always-on-top, click-through, taskbar-less, no-activate PySide6 overlay (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`) styled in acid lime `#D4FF00` with a center dot and cached radial glow.
- **One Euro Filter stabilization** (`filters/one_euro.py`) — isotropic 2D One Euro Filter, outlier rejection with saccade confirmation, confidence-adaptive smoothing, blink freezing, tracking-loss fading, and screen boundary clamping.
- **Debug dashboard** (`ui/dashboard.py`) — live annotated webcam preview, camera/processing FPS, inference & end-to-end latency, confidence bar, head pose, eye fusion weights, raw vs filtered coordinates, model comparison table, and live tuning sliders/spinboxes.
- **Built-in accuracy & benchmark tools** — randomized-target accuracy test (`calibration/accuracy_test.py`) measuring mean/median/p95 pixel error, raw vs filtered stationary jitter RMS, and latency; CLI benchmark utility (`benchmark.py`).

---

## Quick Start (Windows 11)

### 1. Automated Setup

```powershell
.\setup_windows.ps1
```

This locates Python 3.10–3.12, creates `.venv`, installs `requirements.txt`, and verifies the offline `models/face_landmarker.task` bundle.

### 2. Launch EYE68

```powershell
.\.venv\Scripts\python.exe main.py
```

### 3. Run Calibration

1. Sit naturally facing your laptop webcam in even, front-facing lighting (avoid strong windows behind you).
2. Click **Start Tracking** and confirm your eyes and iris circles are tracked clearly in the preview.
3. Choose **9-point (fast)**, **16-point (balanced)**, or **25-point (precise)** and click **Calibrate / Recalibrate**.
4. Keep your head steady and follow the glowing `#D4FF00` dot until calibration finishes.
   - `ESC` cancels; `R` restarts calibration.
5. EYE68 saves your personalized JSON profile under `data/profiles/`, compares Polynomial vs Ridge models, and automatically activates the winning model.
6. Optionally click **Run Accuracy Test** (tag lighting/head-movement condition) to measure real mean/median/p95 error, jitter, and latency.

---

## Measured Benchmark

Captured on the development host (`data/reports/benchmark_20261219_142106.json` — Windows 11 `10.0.26300`, Python `3.12.10`, 6C/12T Ryzen 5 8645HS class CPU, `15.2 GB` RAM, `HP Wide Vision HD Camera`):

| Resolution (MSMF) | Camera FPS | Processing FPS | Inference (mean / p95) | Latency (mean / p95) | CPU (norm.) | RAM RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `640×480` | 30.21 | 29.99 | 8.03 ms / 9.80 ms | 12.04 ms / 16.45 ms | 3.9% | 388.8 MB |
| `1280×720` | 30.22 | 30.02 | 9.14 ms / 10.93 ms | 14.60 ms / 19.00 ms | 8.8% | 407.5 MB |

- 16-point model comparison & CV training: `540.59 ms`
- Single-frame gaze prediction: `18.0 µs`
- One Euro stabilizer update: `4.12 µs`

Reproduce on your own hardware:

```powershell
.\.venv\Scripts\python.exe benchmark.py --seconds 5
```

---

## Project Structure

```text
EYE/
├── main.py                      # DPI-aware app entry point & Eye68Controller
├── benchmark.py                 # Live camera, inference, and microbenchmark CLI
├── setup_windows.ps1            # Windows .venv setup script
├── pyproject.toml               # Package metadata & pytest config
├── requirements.txt             # Runtime dependencies
├── camera/capture.py            # Threaded capture, auto-detection, latest-frame mailbox
├── tracking/
│   ├── face_tracker.py          # MediaPipe FaceLandmarker (Tasks API, VIDEO mode)
│   ├── head_pose.py             # Yaw/pitch/roll, position, scale, solvePnP fallback
│   ├── eye_tracker.py           # Eye/iris geometry, blink hysteresis, binocular fusion
│   ├── gaze_estimator.py        # Pluggable GazeBackend ABC + iris_landmark_v1
│   └── pipeline.py              # Decoupled tracking worker thread
├── calibration/
│   ├── regression.py            # Polynomial vs Ridge vs Poly-Ridge + JSON serialization
│   ├── calibrator.py            # 9/16/25-pt session, MAD filter, fullscreen Qt UI
│   └── accuracy_test.py         # Randomized accuracy & jitter test
├── filters/one_euro.py          # 1D/2D One Euro Filter & GazeStabilizer
├── overlay/virtual_cursor.py    # Independent #D4FF00 click-through Win32 overlay
├── ui/dashboard.py              # Live preview, telemetry, model table, tuning UI
├── config/settings.py           # Typed settings & DPI-aware ScreenInfo
├── models/face_landmarker.task  # Bundled offline MediaPipe model
├── tests/                       # Unit tests + Phase 1 cursor-safety audit
├── docs/                        # Detailed contributor docs & updates log
└── .github/                     # CI workflow, PR template, issue templates
```

---

## Documentation for Contributors

Start with **[docs/README.md](docs/README.md)** to explore everything in detail:

- **[docs/UPDATES.md](docs/UPDATES.md)** — quick log of what was **added, updated, and changed** per commit/module
- **[CHANGELOG.md](CHANGELOG.md)** — versioned release notes (Keep a Changelog format)
- **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** — pipeline diagram, threading, DPI coordinates, `GazeBackend` plugin interface
- **[docs/CALIBRATION_AND_MATH.md](docs/CALIBRATION_AND_MATH.md)** — landmark indices, geometry, regression, One Euro math
- **[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)** — setup, testing, benchmarking, conventions
- **[docs/DECISIONS.md](docs/DECISIONS.md)** — Architecture Decision Records (ADRs)
- **[docs/LIMITATIONS_AND_ROADMAP.md](docs/LIMITATIONS_AND_ROADMAP.md)** — documented limitations & future phases
- **[CONTRIBUTING.md](CONTRIBUTING.md)** · **[SECURITY.md](SECURITY.md)** · **[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)**

---

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Key Limitations

- Integrated laptop webcams typically cap at `~30 FPS`; vertical RGB gaze accuracy is constrained by eyelid occlusion and lack of IR illumination.
- Strong backlighting, dim lighting, glasses glare, and large head turns (`|yaw| > 22°–38°`, `|pitch| > 18°–30°`) reduce accuracy.
- Phase 1 targets the primary monitor and intentionally excludes OS mouse movement, clicking, gestures, magnetic snapping, screen understanding, and LLMs.

See [docs/LIMITATIONS_AND_ROADMAP.md](docs/LIMITATIONS_AND_ROADMAP.md) for the full list.

## License

Released under the [MIT License](LICENSE).
