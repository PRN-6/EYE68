# Architecture Decision Records (ADRs)

Short records explaining non-obvious design choices made in EYE68 Phase 1.

## ADR-001: Prefer MSMF over DirectShow on Windows

- **Context:** Probing the laptop's HP Wide Vision HD Camera showed `cv2.CAP_DSHOW` delivering only `16.6 FPS` even when requesting `30 FPS`, while `cv2.CAP_MSMF` sustained `30.2–30.7 FPS` at both `640×480` and `1280×720`.
- **Decision:** `camera/capture.py` orders backends as `("msmf", "dshow", "default")` when `backend="auto"`, and acquires the handle directly in `_acquire_capture()` without a redundant close/reopen.
- **Consequence:** Full webcam frame rate on modern Windows 11 laptops with automatic fallback if MSMF fails on older drivers.

## ADR-002: MediaPipe Tasks API (`FaceLandmarker`) over legacy `mp.solutions`

- **Context:** `mediapipe 1.2.3` removes legacy `mp.solutions` and exposes only the `mediapipe.tasks` API.
- **Decision:** Use `vision.FaceLandmarker` in `RunningMode.VIDEO` with `output_face_blendshapes=True`, `output_facial_transformation_matrixes=True`, and a bundled local `models/face_landmarker.task`.
- **Consequence:** Future-proof API, native blendshape blink probabilities, canonical 3D transformation matrices at minimal extra cost, and 100% offline inference.

## ADR-003: Pass Unflipped Frames to MediaPipe

- **Context:** Mirroring the image before inference swaps image-left/right and mismatches anatomical `eyeBlinkLeft` / `eyeBlinkRight` blendshapes and pretrained left/right assumptions.
- **Decision:** Run MediaPipe on unflipped frames; apply mirroring only when rendering the preview image (`mirror_preview=True`) and map horizontal outputs explicitly to screen-facing sign conventions (`+u` / `+yaw` = screen right).
- **Consequence:** Eliminates subtle left/right mirror bugs across blink detection, asymmetric eye fusion, and pose compensation.

## ADR-004: Plain JSON Serialization (No `pickle`)

- **Context:** Calibration profiles are saved locally and loaded on startup.
- **Decision:** Store settings, calibration profiles (scalers, masks, coefficients, intercepts, metrics), and benchmark/accuracy reports strictly as versioned JSON.
- **Consequence:** Safe, human-inspectable, git-diffable files with zero arbitrary-code-execution risk and fast pure-NumPy inference (`18 µs`).

## ADR-005: Compact Floating Virtual Cursor Window

- **Context:** Updating a fullscreen `1920×1080` transparent layered ARGB window at 60 Hz consumes substantial DWM compositing bandwidth.
- **Decision:** Render the `#D4FF00` cursor inside a small square translucent window sized to `2 * (radius + glow_padding)` using a cached oversampled `QPixmap`, moving it with `widget.move(x, y)`.
- **Consequence:** Very low CPU/GPU overhead and crisp HiDPI anti-aliasing while maintaining click-through, topmost, tool-window, and no-activate Win32 styles.

## ADR-006: Target-Grouped Cross-Validation Alongside Held-Out Validation

- **Context:** Splitting random frames across the same calibration target puts near-identical neighboring frames in both train and test sets, hiding overfitting.
- **Decision:** Report both per-target stratified held-out validation error **and** target-grouped CV (`LeaveOneGroupOut` / `GroupKFold`), selecting the winning model primarily by unseen-target CV error with a small regularization preference.
- **Consequence:** Honest error metrics and safer generalization across unseen screen regions, especially on 9-point grids.

## ADR-007: Strict Phase 1 OS Cursor Non-Interference

- **Context:** Phase 1 evaluates gaze tracking quality safely before any system-level control is introduced.
- **Decision:** Render an independent virtual cursor and forbid all cursor movement, hiding, replacement, and click-injection APIs. Enforce this with an automated static check in `tests/test_overlay_and_safety.py`.
- **Consequence:** Users can test EYE68 freely without risking unintended clicks or hijacking their mouse pointer.

## ADR-008: Per-User Writable Data in `%LOCALAPPDATA%\EYE68`

- **Context:** Compiled apps installed under per-user or protected directories cannot reliably write settings, calibration profiles, reports, or logs beside the executable.
- **Decision:** Centralize asset vs user-data resolution in `config/paths.py`, keeping read-only bundled assets resolved across source/Nuitka/PyInstaller and storing writable state in `%LOCALAPPDATA%\EYE68` (`~/.eye68` elsewhere, overridable via `EYE68_DATA_DIR`), with `TrackingSettings.model_path` defaulting to `""` for dynamic lookup.
- **Consequence:** Non-admin installs work cleanly, upgrades never overwrite user profiles, and relocated builds never hold stale hard-coded paths.

## ADR-009: Nuitka Standalone + PyInstaller Fallback + `--self-test` Gate

- **Context:** Compiling MediaPipe, OpenCV, scikit-learn, ONNX Runtime, and PySide6 into a standalone Windows bundle can hit toolchain or runtime-hook issues.
- **Decision:** `build.bat` compiles with Nuitka standalone first, executes `dist\EYE68\EYE68.exe --self-test --self-test-out dist\selftest.json`, and automatically falls back to PyInstaller (`packaging/eye68.spec`) if Nuitka build or runtime self-test fails. Inno Setup 6 (`installer.iss`) packages the verified bundle with `PrivilegesRequired=lowest`.
- **Consequence:** Resilient, repeatable release builds verified before packaging an installer.

## ADR-010: Single-Instance Guard, System Tray & Opt-In HKCU Auto-Start

- **Context:** Background desktop apps risk duplicate webcam claims when users click the desktop icon twice, and startup entries should never require admin privileges or run unexpectedly.
- **Decision:** Guard startup with a Win32 named mutex + `QLocalServer` IPC (`ACTIVATE` wakes the existing window), minimize to a native system tray icon on close by default, and keep Windows auto-start disabled by default using only the per-user `HKCU\...\Run` key.
- **Consequence:** Predictable Windows desktop UX with zero admin prompts and clean camera ownership.

## ADR-011: Global Emergency Stop Hotkey

- **Context:** Users need a reliable way to stop tracking and hide the overlay immediately even when the dashboard is minimized to the tray or another app has focus.
- **Decision:** Register a system-wide `RegisterHotKey` shortcut (default `Ctrl+Alt+Shift+E`, modifier required) filtered via `QAbstractNativeEventFilter` in `desktop/hotkey.py`.
- **Consequence:** Instant keyboard kill-switch without installing low-level keyboard hooks.
