# EYE68 — Phase 1: Eye-Controlled Virtual Cursor

![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D6)
![Python](https://img.shields.io/badge/python-3.10--3.12-3776AB)
![Offline](https://img.shields.io/badge/offline-100%25-success)
![Version](https://img.shields.io/badge/version-0.1.0-D4FF00?labelColor=171A21)
![Tests](https://img.shields.io/badge/pytest-30%20passed-brightgreen)

**EYE68** is an offline, standalone Windows desktop application that tracks eye movements using an ordinary laptop webcam and renders an **independent `#D4FF00` virtual cursor** on the screen—without moving, hiding, replacing, or clicking the real Windows mouse cursor.

> **Phase 1 safety invariant:** EYE68 never calls `SetCursorPos`, `mouse_event`, `SendInput`, `ShowCursor(False)`, `QCursor.setPos`, `pyautogui`, or `pynput`. This is enforced by an automated static check in `tests/test_overlay_and_safety.py`.

---

## Features

- **Decoupled webcam pipeline** (`camera/capture.py`) — auto-detects cameras, prefers MSMF on Windows, uses a dedicated capture thread with a single-slot latest-frame mailbox (no frame queue buildup), and reconnects gracefully.
- **Eye & head-pose tracking** (`tracking/`) — MediaPipe Tasks API `FaceLandmarker` (478 landmarks including irises + blendshapes + 4×4 transform matrix), local eye-corner orthonormal basis, 3D head-canonical de-rotation, EAR + blendshape blink hysteresis with recovery cooldown, occlusion checks, confidence-weighted binocular fusion, and a pluggable `GazeBackend` interface ready for future models such as **L2CS-Net** (`onnxruntime` included).
- **Calibration & regression comparison** (`calibration/`) — fullscreen DPI-aware 9-, 16-, and 25-point animated calibration grids, motion/blink/confidence sample rejection, MAD outlier pruning, automatic comparison of **Polynomial (deg 2)** vs **Ridge (linear, gaze + pose)** vs **Ridge (poly deg 2 + pose)** using both held-out validation samples and target-grouped cross-validation, and plain JSON profile persistence (no `pickle`).
- **Independent virtual cursor overlay** (`overlay/virtual_cursor.py`) — compact borderless, transparent, always-on-top, click-through, taskbar-less, no-activate PySide6 overlay (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`) styled in acid lime `#D4FF00` with a center dot and cached radial glow.
- **One Euro Filter stabilization** (`filters/one_euro.py`) — isotropic 2D One Euro Filter, outlier rejection with saccade confirmation, confidence-adaptive smoothing, blink freezing, tracking-loss fading, and screen boundary clamping.
- **Native Windows desktop integration** (`desktop/`, `config/paths.py`) — single-instance guard with IPC focus wake, system tray icon & menu, global emergency stop hotkey (`Ctrl+Alt+Shift+E`, configurable), opt-in per-user Windows startup (`HKCU\...\Run`, disabled by default), multi-monitor target selection with negative-origin DPI scaling, rotating logs, and per-user data storage in `%LOCALAPPDATA%\EYE68`.
- **Standalone packaging & installer** (`build.bat`, `packaging/`, `installer.iss`, `.github/workflows/windows-release.yml`) — Nuitka standalone build with PyInstaller fallback, automated `--self-test` verification, and per-user non-admin Inno Setup installer (`EYE68-Setup-x64.exe`).
- **Debug dashboard & evaluation tools** (`ui/dashboard.py`, `calibration/accuracy_test.py`, `benchmark.py`) — live annotated preview, FPS/latency/confidence/pose telemetry, model comparison table, tuning & desktop settings, randomized accuracy test, and CLI benchmark harness.

---

## Quick Start (Windows 11)

### 1. Setup

```cmd
setup.bat
```

Or include Nuitka & PyInstaller packaging tools:

```cmd
setup.bat --with-build
```

*(PowerShell alternative: `.\setup_windows.ps1 -RunTests`)*

### 2. Launch EYE68

```cmd
run-dev.bat
```

Useful CLI flags:

```powershell
.\.venv\Scripts\python.exe main.py --minimized
.\.venv\Scripts\python.exe main.py --self-test --self-test-out selftest.json
```

### 3. Build Standalone Executable & Installer

```cmd
build.bat               :: Auto: Nuitka standalone -> --self-test -> PyInstaller fallback
build.bat nuitka        :: Force Nuitka
build.bat pyinstaller   :: Force PyInstaller (packaging\eye68.spec)
```

With **Inno Setup 6** installed, `build.bat` outputs `dist\EYE68-Setup-x64.exe` (non-admin per-user installer).

**Phase 1 packaging findings (2026-12-19):**
- **Nuitka 4.4.4 + MSVC 14.5** compiled 1,608 C files cleanly (~26m42s) with ONNX Runtime, PySide6, OpenCV, scikit-learn, and SciPy bundled. `--self-test` exposed two `mediapipe 1.2.3` issues: eager `matplotlib.pyplot` import in `drawing_utils.py`, and `ctypes`-loaded `mediapipe\tasks\c\libmediapipe.dll` (69.3 MB). Both are now fixed in `tracking/face_tracker.py` (minimal stub only when `matplotlib` is excluded) and `build.bat`.
- **PyInstaller 6.22.3 fallback** built `dist\EYE68\EYE68.exe` (~520.6 MB unpacked, console disabled, embedded icon & `VERSIONINFO`) in ~2m16s and passed all `--self-test` checks (`data_dir_writable`, `icon_present`, `notices_present`, `onnxruntime 1.31.1`, `mediapipe_model`, `virtual_cursor_overlay` `ex_style=0x80800a8`, `system_tray`, `webcam`) — including with Python directories completely removed from `PATH`, empty `PYTHONPATH`/`PYTHONHOME`, and isolated `EYE68_DATA_DIR`.
- **Clean-machine note:** Validate `EYE68-Setup-x64.exe` on a separate clean Windows 10/11 VM/PC without Python installed before public release.

### 4. Calibrate Your Eyes

1. Sit naturally facing your webcam in even, front-facing lighting (avoid strong windows behind you).
2. Click **Start Tracking** and verify your eyes and iris circles are tracked clearly in the preview.
3. Choose **9-point (fast)**, **16-point (balanced)**, or **25-point (precise)** and click **Calibrate / Recalibrate**.
4. Keep your head steady and follow the glowing `#D4FF00` dot until calibration finishes.
   - `ESC` cancels; `R` restarts calibration.
5. EYE68 saves your personalized JSON profile under `%LOCALAPPDATA%\EYE68\profiles\`, compares Polynomial vs Ridge models, and automatically activates the winning model.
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
├── main.py                      # DPI-aware app entry point, CLI flags, --self-test, Eye68Controller
├── benchmark.py                 # Live camera, inference, and microbenchmark CLI
├── setup.bat / run-dev.bat      # Windows dev setup & launcher scripts
├── setup_windows.ps1            # PowerShell .venv setup script
├── build.bat / installer.iss    # Nuitka/PyInstaller build + Inno Setup x64 installer
├── pyproject.toml               # Package metadata & pytest config
├── requirements.txt             # Runtime dependencies (incl. onnxruntime, pillow)
├── config/
│   ├── paths.py                 # Asset resolution (dev/Nuitka/PyInstaller) & %LOCALAPPDATA%\EYE68
│   └── settings.py              # Typed settings, DesktopSettings, DPI-aware ScreenInfo
├── desktop/
│   ├── single_instance.py       # Named mutex + QLocalServer focus wake
│   ├── tray.py                  # Native Windows system tray icon & menu
│   ├── hotkey.py                # Global RegisterHotKey emergency stop (Ctrl+Alt+Shift+E)
│   └── startup.py               # Opt-in per-user HKCU Run auto-start
├── camera/capture.py            # Threaded capture, MSMF-preferred, latest-frame mailbox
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
├── ui/dashboard.py              # Live preview, telemetry, model table, settings UI
├── assets/                      # make_icon.py, eye68.png, eye68.ico
├── packaging/                   # eye68.spec (PyInstaller fallback), version_info.txt
├── models/face_landmarker.task  # Bundled offline MediaPipe model
├── tests/                       # 30 passing tests incl. desktop integration & safety audit
├── docs/                        # Detailed contributor docs & updates log
├── THIRD_PARTY_NOTICES.txt      # Bundled open-source component attributions
└── .github/                     # CI, Windows release workflow, PR & issue templates
```

---

## Documentation for Contributors

Start with **[docs/README.md](docs/README.md)**:

- **[docs/UPDATES.md](docs/UPDATES.md)** — quick log of what was **added, updated, and changed** per commit/module
- **[CHANGELOG.md](CHANGELOG.md)** — versioned release notes (Keep a Changelog format)
- **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** — pipeline diagram, desktop shell, packaging paths, DPI coordinates, `GazeBackend` plugin interface
- **[docs/CALIBRATION_AND_MATH.md](docs/CALIBRATION_AND_MATH.md)** — landmark indices, geometry, regression, One Euro math
- **[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)** — setup, packaging, testing, benchmarking, conventions
- **[docs/DECISIONS.md](docs/DECISIONS.md)** — Architecture Decision Records (ADRs 001–011)
- **[docs/LIMITATIONS_AND_ROADMAP.md](docs/LIMITATIONS_AND_ROADMAP.md)** — documented limitations & future phases
- **[CONTRIBUTING.md](CONTRIBUTING.md)** · **[SECURITY.md](SECURITY.md)** · **[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)**

---

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Latest run (2026-12-19): **`30 passed in 5.61s`**.

---

## Key Limitations

- Integrated laptop webcams typically cap at `~30 FPS`; vertical RGB gaze accuracy is constrained by eyelid occlusion and lack of IR illumination.
- Strong backlighting, dim lighting, glasses glare, and large head turns (`|yaw| > 22°–38°`, `|pitch| > 18°–30°`) reduce accuracy.
- Multi-monitor target selection is supported, but single-calibration spanning across multiple monitors simultaneously is not yet implemented.
- Phase 1 intentionally excludes OS mouse movement, clicking, gestures, magnetic snapping, screen understanding, and LLMs.

See [docs/LIMITATIONS_AND_ROADMAP.md](docs/LIMITATIONS_AND_ROADMAP.md) for the full list.

## License & Third-Party Notices

See [LICENSE](LICENSE) for EYE68 repository licensing terms (All rights reserved unless otherwise specified). Third-party open-source libraries and bundled models retain their respective licenses; see [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).
