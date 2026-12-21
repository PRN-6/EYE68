# EYE68 — Eye-Controlled Virtual Cursor & Assistive Interaction

![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D6)
![Python](https://img.shields.io/badge/python-3.10--3.12-3776AB)
![Offline](https://img.shields.io/badge/offline-100%25-success)
![Version](https://img.shields.io/badge/version-v0.1.1--prerelease-D4FF00?labelColor=171A21)
![Tests](https://img.shields.io/badge/pytest-75%20passed-brightgreen)

**EYE68** is a 100% offline Windows desktop application that tracks eye gaze using an ordinary laptop webcam and renders an **independent `#D4FF00` virtual cursor**, paired with **Jump-and-Park stabilization**, an optional **`4×4` Grid Mode**, a **batched UI Automation discovery ring**, and **opt-in hand-gesture clicking**.

> **OS input safety isolation:** Gaze tracking, overlays, dashboard, calibration, and desktop modules **never** call `SetCursorPos`, `mouse_event`, `SendInput`, `ShowCursor(False)`, `QCursor.setPos`, `pyautogui`, or `pynput`. Only `interaction/click_executor.py` may dispatch opt-in `SendInput` left clicks on explicit **thumb + index pinch**, hold-debounced **1-finger** (click), or **2-finger** (double-click) gestures (toggleable in Settings and the system tray). Enforced automatically by `tests/test_overlay_and_safety.py`.

---

## Screenshots

### Desktop dashboard
![EYE68 session dashboard with camera preview, movement modes and calibration](docs/images/dashboard-session.png)

### Live Element Discovery & Numbered Selection
| `4×4` Grid Cell Element Numbering (`R1C4`) | Discovery Ring & Highlighted Target |
| :---: | :---: |
| ![EYE68 Grid Element Discovery](docs/images/grid-element-discovery.png) | ![EYE68 Discovery Ring Selection](docs/images/discovery-ring-selection.png) |

### Documentation Website & Interactive `4×4` Optical Bench
| Landing Plate (`prn-6.github.io/EYE68`) | Interactive `4×4` Invisible Grid Simulator |
| :---: | :---: |
| ![EYE68 Website Hero](docs/images/website-hero.png) | ![EYE68 Interactive 4x4 Optical Bench](docs/images/website-optical-bench.png) |

---

## Key Features

- **Hybrid neural + landmark gaze tracking** (`tracking/`) — combines **MobileOne-S0 Gaze360 ONNX** (`mobileone_hybrid_v1`, 19 features on `CPUExecutionProvider`) with MediaPipe `FaceLandmarker` (478 landmarks + `eyeLook*` blendshapes + 4×4 transform matrix), bounded Timm & Barth sub-pixel pupil refinement, EAR + blendshape blink hysteresis, and automatic fallback to `iris_landmark_v1` (15 features).
- **Zero-shake Jump-and-Park stabilization** (`filters/one_euro.py`) — isotropic 2D One Euro Filter upgraded with rolling-median lock (`7` frames), deterministic cubic ease-out glide (`160 ms`), ring/element anchoring, blink freeze, tracking-loss fade, and outlier rejection.
- **Calibration, error heatmap & quick drift fix** (`calibration/`) — DPI-aware 9-, 16- (default), and 25-point animated calibration, 4-point **Quick Drift Fix**, MAD outlier pruning, head-drift guidance, automatic comparison of **Polynomial (deg 2)**, **Ridge**, and **RBF KernelRidge** with target-grouped CV, per-target error heatmap dialog, and plain JSON profiles (no `pickle`).
- **Invisible-by-default `4×4` Grid Snap** (`overlay/grid_overlay.py`) — **enabled by default** (`enabled=True`, `show_grid_overlay=False`, `show_circle=False`) for clutter-free targeting combining **calibration-anchored feature matching** (`CalibrationProfile.calibration_anchors`) with `cv_mean_px`-scaled circle-overlap area, `0.14` switch-margin + `220 ms` dwell hysteresis, `420 ms` smoothstep cursor glide, and full-cell UI scanning. **Free gaze** disables grid snapping and follows small corrections with adaptive smoothing.
- **Batched UIA discovery ring & hand gestures** (`interaction/`, `tracking/hand_tracker.py`, `overlay/discovery_overlay.py`) — single cross-process `FindAllBuildCache` per window with `GA_ROOT` resolution (64-hop fallback), Windows Desktop `SysListView32` (`Progman`/`WorkerW`) icon discovery, foreground-change re-scans + 1-shot `0.65 s` empty retry, strict cell ownership in Grid Mode (up to `80` items/cell), non-overlapping numbered badges, toggleable circle outlines (`Show Circle`), **2-hand start / 2-open-hand stop**, **1-open-hand** unlock/steer (fist locks), **3-finger pinch (`thumb + index + middle`)** to cycle (1 step per pinch), **thumb + index pinch** (middle apart; or strict 1-finger) single click, and strict 2-finger double-click (`550 ms` mutual release guards; Windows clicks default OFF for new configs).
- **Native Windows desktop shell & installer** (`desktop/`, `config/paths.py`, `build.bat`, `installer.iss`) — single-instance guard, system tray (Quick toggles for Grid Mode, Show Grid Overlay, Show Circle & Click Actions), global emergency stop hotkey (`Ctrl+Alt+Shift+E`), opt-in per-user auto-start (`HKCU\...\Run`), multi-monitor DPI scaling, `%LOCALAPPDATA%\EYE68` storage, and Nuitka/PyInstaller + Inno Setup packaging.

---

## Quick Start (Windows 11)

### 1. Setup

```cmd
setup.bat
```

Downloads all 3 offline models (`face_landmarker.task`, `hand_landmarker.task`, `mobileone_s0_gaze.onnx`) and generates `assets/eye68.ico`. Add `--with-build` to install Nuitka and PyInstaller packaging tools. *(PowerShell alternative: `.\setup_windows.ps1 -RunTests`)*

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

**Packaging findings (`v0.1.0` pre-release, 2026-12-19):**
- **PyInstaller 6.22.3 (default tag builder)** built `dist\EYE68\EYE68.exe` bundling all 3 offline models (`face_landmarker.task`, `hand_landmarker.task`, `mobileone_s0_gaze.onnx`) and passed all `--self-test` checks (`all_required_passed: true`) both normally and with Python stripped from `PATH`/`PYTHONPATH`/`PYTHONHOME`, producing `dist\EYE68-Setup-x64.exe` (`156,009,026` bytes / **`148.78 MB`**, SHA-256 `7D5862E7EBF1161DD695BA58BC4931136D79B8233270D2BF6A7524BB92649105`).
- **Nuitka 4.4.4 + MSVC 14.5** (prior baseline, 1,608 C files, ~26m42s) exposed two `mediapipe 1.2.3` issues (eager `matplotlib.pyplot` import and `ctypes`-loaded `libmediapipe.dll`), both fixed via `_ensure_mediapipe_drawing_stub()` and explicit DLL bundling in `build.bat`.
- See [docs/guides/PACKAGING_AND_RELEASE.md](docs/guides/PACKAGING_AND_RELEASE.md) for full details (unsigned installer; clean-VM test pending).

### 4. Calibrate & Test

1. Sit in even light, select **Start tracking** and check that the iris outlines follow both eyes.
2. Choose **Free gaze** for continuous pointing. This switches off grid snap and removes the hand and blink requirements. The original **Open hand** and grid controls remain available for assisted targeting.
3. Under **Session**, choose **16 points** or **25 points** and select **Calibrate**. Keep your head steady and follow the dots. Esc cancels and R restarts. Use the heatmap to retry weak points.
4. Select **Run test** to measure error on 10 new targets. The test uses continuous filtered gaze in every movement mode. Use **Correct drift** after a small posture change, then repeat the test.
5. Windows gesture clicks are off for new configurations. Check **Settings → Gaze and gestures** before enabling them. Existing saved preferences still apply.

Webcam gaze is an estimate. Lighting, viewing distance, camera quality and posture affect pointing error. Recalibrate after changing cameras, displays or gaze engines. Compare live test results under the same conditions to judge improvement.

---

## Measured Baseline Benchmark

Captured on Windows 11 (`10.0.26300`), Python `3.12.10`, 6C/12T Ryzen 5 8645HS class CPU, `15.2 GB` RAM, `HP Wide Vision HD Camera` (`data/reports/benchmark_20261219_142106.json`, *pre-MobileOne-S0 / Phase-2 baseline*):

| Resolution (MSMF) | Camera FPS | Processing FPS | Inference (mean / p95) | Latency (mean / p95) | CPU (norm.) | RAM RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `640×480` | 30.21 | 29.99 | 8.03 ms / 9.80 ms | 12.04 ms / 16.45 ms | 3.9% | 388.8 MB |
| `1280×720` | 30.22 | 30.02 | 9.14 ms / 10.93 ms | 14.60 ms / 19.00 ms | 8.8% | 407.5 MB |

Reproduce on your machine:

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
├── setup_windows.ps1            # PowerShell setup script
├── build.bat / installer.iss    # Nuitka/PyInstaller build + Inno Setup x64 installer
├── config/                      # paths.py (asset & %LOCALAPPDATA%\EYE68) + settings.py
├── desktop/                     # single_instance.py, tray.py, hotkey.py, startup.py
├── camera/capture.py            # Threaded capture, MSMF-preferred, latest-frame mailbox
├── tracking/                    # face_tracker, head_pose, eye_tracker, gaze_estimator, hand_tracker, pipeline
├── calibration/                 # regression.py, calibrator.py (incl. drift fix & heatmap), accuracy_test.py
├── interaction/                 # element_detector.py (batched UIA), gesture_controller.py, click_executor.py
├── filters/one_euro.py          # 1D/2D One Euro Filter + Jump-and-Park GazeStabilizer
├── overlay/                     # virtual_cursor.py, discovery_overlay.py, grid_overlay.py
├── ui/                          # Camera preview, session controls, tracking details and settings
├── assets/                      # make_icon.py, eye68.png, eye68.ico
├── packaging/                   # eye68.spec, version_info.txt
├── models/                      # face_landmarker.task, hand_landmarker.task, mobileone_s0_gaze.onnx
├── tests/                       # Tracking, calibration, motion, UI and input safety tests
├── docs/                        # Organized documentation (architecture/, guides/, reference/)
├── THIRD_PARTY_NOTICES.txt      # Bundled open-source component & model attributions
└── .github/                     # CI, Windows release workflow, PR & issue templates
```

---

## Documentation

Start at **[docs/README.md](docs/README.md)**:

- **[docs/UPDATES.md](docs/UPDATES.md)** — quick **Added / Updated / Changed** log per commit
- **[CHANGELOG.md](CHANGELOG.md)** — versioned release notes
- **[docs/guides/USER_GUIDE.md](docs/guides/USER_GUIDE.md)** — calibration, drift fix, Grid Mode, gestures, tray & hotkey
- **[docs/architecture/OVERVIEW.md](docs/architecture/OVERVIEW.md)** — data-flow diagram, threads, DPI, models, `GazeBackend`
- **[docs/reference/CALIBRATION_AND_MATH.md](docs/reference/CALIBRATION_AND_MATH.md)** — landmarks, MobileOne-S0 hybrid, regression, Jump-and-Park math
- **[docs/reference/INTERACTION_AND_GESTURES.md](docs/reference/INTERACTION_AND_GESTURES.md)** — batched UIA discovery, gestures, click isolation
- **[docs/reference/GRID_MODE.md](docs/reference/GRID_MODE.md)** — optional `R×C` grid overlay & overlap selection
- **[docs/guides/DEVELOPMENT.md](docs/guides/DEVELOPMENT.md)** · **[docs/guides/PACKAGING_AND_RELEASE.md](docs/guides/PACKAGING_AND_RELEASE.md)**
- **[docs/architecture/DECISIONS.md](docs/architecture/DECISIONS.md)** (ADRs 001–021) · **[docs/architecture/ROADMAP.md](docs/architecture/ROADMAP.md)**
- **[CONTRIBUTING.md](CONTRIBUTING.md)** · **[SECURITY.md](SECURITY.md)** · **[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)**

---

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Use `python main.py --self-test --no-camera` to verify the runtime without opening the webcam. Run `python benchmark.py --no-camera` for a seeded motion benchmark. The report separates synthetic stationary noise and step response from real webcam measurements.

## License & Third-Party Notices

See [LICENSE](LICENSE) for EYE68 repository licensing terms. Third-party open-source libraries and bundled models retain their respective licenses; see [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).
