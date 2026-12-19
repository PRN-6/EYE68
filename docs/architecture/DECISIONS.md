# Architecture Decision Records (ADRs)

Short records explaining non-obvious design choices in EYE68.

## ADR-001: Prefer MSMF over DirectShow on Windows
- **Context:** On the HP Wide Vision HD Camera, `cv2.CAP_DSHOW` capped at `16.6 FPS` while `cv2.CAP_MSMF` sustained `30.2–30.7 FPS` at both `640×480` and `1280×720`.
- **Decision:** Order backends `("msmf", "dshow", "default")` in `camera/capture.py` and acquire handles directly in `_acquire_capture()` without redundant close/reopen.

## ADR-002: MediaPipe Tasks API over legacy `mp.solutions`
- **Context:** `mediapipe 1.2.3` removes `mp.solutions` and exposes only `mediapipe.tasks`.
- **Decision:** Use `vision.FaceLandmarker` (and `vision.HandLandmarker`) in `RunningMode.VIDEO` with bundled offline `.task` models.

## ADR-003: Pass Unflipped Frames to MediaPipe
- **Context:** Flipping before inference swaps left/right landmarks and mismatches `eyeBlinkLeft`/`eyeBlinkRight` blendshapes.
- **Decision:** Keep inference unflipped; mirror only the preview display (`mirror_preview=True`) and apply explicit screen-facing sign conventions.

## ADR-004: Plain JSON Serialization (No `pickle`)
- **Context:** Profiles and settings are persisted and loaded automatically.
- **Decision:** Use versioned JSON files exclusively — inspectable, safe from arbitrary code execution, and fast pure-NumPy inference (`18 µs`).

## ADR-005: Compact Floating Layered Overlays
- **Context:** Fullscreen `1920×1080` transparent ARGB windows waste DWM bandwidth.
- **Decision:** Size `VirtualCursorOverlay` tightly around the cursor glow with a cached oversampled `QPixmap`, and bound `DiscoveryRingOverlay` tightly around the ring and detected element boxes.

## ADR-006: Target-Grouped Cross-Validation Alongside Held-Out Split
- **Context:** Random frame splits leak adjacent frames from the same target and hide overfitting.
- **Decision:** Report both per-target stratified held-out error and target-grouped CV (`LeaveOneGroupOut` / `GroupKFold`), selecting models primarily by unseen-target CV error with a regularization tie-breaker.

## ADR-007: Strict OS Input Safety Isolation
- **Context:** Gaze jitter should never hijack the user's real mouse pointer.
- **Decision:** Keep cursor rendering independent from the Windows pointer at all times. Even after introducing Phase 2 click actions, isolate Win32 `SendInput` exclusively inside `interaction/click_executor.py` (enforced by static audit in `tests/test_overlay_and_safety.py`).

## ADR-008: Per-User Writable Data in `%LOCALAPPDATA%\EYE68`
- **Context:** Installed executables cannot safely write profiles, reports, or logs beside binaries.
- **Decision:** Centralize bundle vs user-data paths in `config/paths.py` (`EYE68_DATA_DIR` override) and resolve models dynamically via `resolved_model_path()`.

## ADR-009: Nuitka Standalone + PyInstaller Fallback + `--self-test` Gate
- **Context:** Bundling MediaPipe, OpenCV, scikit-learn, ONNX Runtime, and PySide6 is prone to native-DLL and hidden-import edge cases.
- **Decision:** Try Nuitka standalone first, run `dist\EYE68\EYE68.exe --self-test --self-test-out dist\selftest.json`, and fall back automatically to PyInstaller (`packaging/eye68.spec`). Package with non-admin Inno Setup (`PrivilegesRequired=lowest`).

## ADR-010: Single-Instance Guard, System Tray & Opt-In HKCU Auto-Start
- **Context:** Relaunching desktop tools shouldn't fight over the webcam, and startup entries shouldn't require admin rights.
- **Decision:** Use a Win32 named mutex + `QLocalServer` IPC wake, minimize to tray by default, and keep auto-start off by default (`HKCU\...\Run` only).

## ADR-011: Global Emergency Stop Hotkey
- **Context:** Users need an immediate stop even when another app has focus.
- **Decision:** Register a modifier-required Win32 `RegisterHotKey` shortcut (default `Ctrl+Alt+Shift+E`) without installing low-level keyboard hooks.

## ADR-012: Fixation-Lock Stabilization Over Heavy Low-Pass Smoothing
- **Context:** Pure low-pass filtering forces a trade-off between micro-shaking during fixations and sluggish lag on saccades.
- **Decision:** Add a fixation-lock state machine to `GazeStabilizer` (`filters/one_euro.py`) that holds the exact median anchor pixel (`0.00 px` shake) once gaze settles, unlocking only on deliberate shifts exceeding `fixation_lock_radius_px` for `fixation_break_ms` (widened by `element_break_multiplier` when snapped to a UI element).

## ADR-013: Share Single Webcam Stream & Stub Unused `matplotlib`
- **Context:** Opening the webcam twice fails on Windows drivers, and `mediapipe 1.2.3` eagerly imports `matplotlib.pyplot` in `drawing_utils.py`.
- **Decision:** Share `CameraCapture` between `TrackingPipeline` and `HandTrackerWorker` (throttling hand inference to `~15 Hz` when idle), and install a minimal placeholder module via `_ensure_mediapipe_drawing_stub()` only when `matplotlib` is excluded from standalone builds.

## ADR-014: Isolate `SendInput` to `interaction/click_executor.py` (Phase 2)
- **Context:** Adding opt-in hand-gesture clicking must not erode gaze-tracking safety guarantees.
- **Decision:** Route all clicking exclusively through `ClickExecutor`, gated by `InteractionSettings.enable_click_actions` (toggleable in both dashboard and tray) and triggered only by explicit one-finger tap gestures — never by gaze alone.
