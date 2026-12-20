# Architecture Decision Records (ADRs)

Short records explaining non-obvious design choices in EYE68.

## ADR-001: Prefer MSMF over DirectShow on Windows
- **Context:** On the HP Wide Vision HD Camera, `cv2.CAP_DSHOW` capped at `16.6 FPS` while `cv2.CAP_MSMF` sustained `30.2–30.7 FPS` at both `640×480` and `1280×720`.
- **Decision:** Order backends `("msmf", "dshow", "default")` in `camera/capture.py` and acquire handles directly in `_acquire_capture()` without redundant close/reopen.

## ADR-002: MediaPipe Tasks API over legacy `mp.solutions`
- **Context:** `mediapipe 1.2.3` removes `mp.solutions` and exposes only `mediapipe.tasks`.
- **Decision:** Use `vision.FaceLandmarker` and `vision.HandLandmarker` in `RunningMode.VIDEO` with local offline `.task` models.

## ADR-003: Pass Unflipped Frames to MediaPipe
- **Context:** Flipping before inference swaps left/right landmarks and mismatches `eyeBlinkLeft`/`eyeBlinkRight` blendshapes.
- **Decision:** Keep MediaPipe inference unflipped; mirror only the preview display (`mirror_preview=True`) and inside `_crop_face_for_nn` for Gaze360 ONNX conventions.

## ADR-004: Plain JSON Serialization (No `pickle`)
- **Context:** Profiles and settings are persisted and loaded automatically.
- **Decision:** Use versioned JSON files exclusively (including RBF `KernelRidge` dual coefficients and `x_fit` arrays) — inspectable, safe from arbitrary code execution, and fast pure-NumPy inference.

## ADR-005: Compact Floating Layered Overlays
- **Context:** Updating fullscreen transparent ARGB surfaces unnecessarily wastes DWM bandwidth.
- **Decision:** Size `VirtualCursorOverlay` tightly around the cursor glow with a cached oversampled `QPixmap`, bound `DiscoveryRingOverlay` tightly around the ring and detected boxes, and only show `GridOverlay` when Grid Mode is enabled.

## ADR-006: Target-Grouped Cross-Validation Alongside Held-Out Split
- **Context:** Random frame splits leak adjacent frames from the same target and hide overfitting.
- **Decision:** Report both per-target stratified held-out error and target-grouped CV (`LeaveOneGroupOut` / `GroupKFold`), selecting models primarily by unseen-target CV error with a regularization tie-breaker.

## ADR-007: Strict OS Input Safety Isolation
- **Context:** Gaze jitter should never hijack the user's real mouse pointer.
- **Decision:** Keep cursor rendering independent from the Windows pointer at all times. Isolate Win32 `SendInput` exclusively inside `interaction/click_executor.py` (enforced by static audit in `tests/test_overlay_and_safety.py`).

## ADR-008: Per-User Writable Data in `%LOCALAPPDATA%\EYE68`
- **Context:** Installed executables cannot safely write profiles, reports, or logs beside binaries.
- **Decision:** Centralize bundle vs user-data paths in `config/paths.py` (`EYE68_DATA_DIR` override) and resolve models dynamically via `resolved_model_path()`, `resolved_hand_model_path()`, and `resolved_gaze_onnx_path()`.

## ADR-009: Nuitka Standalone + PyInstaller Fallback + `--self-test` Gate
- **Context:** Bundling MediaPipe, OpenCV, scikit-learn, ONNX Runtime, and PySide6 is prone to native-DLL and hidden-import edge cases.
- **Decision:** Try Nuitka standalone first (explicitly including `libmediapipe.dll`), run `dist\EYE68\EYE68.exe --self-test --self-test-out dist\selftest.json`, and fall back automatically to PyInstaller (`packaging/eye68.spec`). Package with non-admin Inno Setup (`PrivilegesRequired=lowest`).

## ADR-010: Single-Instance Guard, System Tray & Opt-In HKCU Auto-Start
- **Context:** Relaunching desktop tools shouldn't fight over the webcam, and startup entries shouldn't require admin rights.
- **Decision:** Use a Win32 named mutex + `QLocalServer` IPC wake, minimize to tray by default, and keep auto-start off by default (`HKCU\...\Run` only).

## ADR-011: Global Emergency Stop Hotkey
- **Context:** Users need an immediate stop even when another app has focus.
- **Decision:** Register a modifier-required Win32 `RegisterHotKey` shortcut (default `Ctrl+Alt+Shift+E`) without installing low-level keyboard hooks.

## ADR-012: Jump-and-Park Fixation-Lock Over Heavy Low-Pass Smoothing
- **Context:** Pure low-pass filtering forces a trade-off between micro-shaking during fixations and sluggish lag on saccades.
- **Decision:** Hold the exact anchor pixel (`0.00 px` shake) once settled; break lock only when rolling-median gaze (7-frame window, immune to spikes) leaves the lock radius, then perform a single deterministic cubic ease-out glide (`160 ms`) at 60 FPS and re-lock. Support `hold_ring_anchor()` and `snap_to_element()`.

## ADR-013: Share Single Webcam Stream & Stub Unused `matplotlib`
- **Context:** Opening the webcam twice fails on Windows drivers, and `mediapipe 1.2.3` eagerly imports `matplotlib.pyplot` in `drawing_utils.py`.
- **Decision:** Share `CameraCapture` between `TrackingPipeline` and `HandTrackerWorker` (throttling hand inference to `~15 Hz` when idle), and install a minimal placeholder module via `_ensure_mediapipe_drawing_stub()` only when `matplotlib` is excluded from standalone builds.

## ADR-014: Isolate `SendInput` & Guard Against Accidental Gesture Clicks
- **Context:** Adding hand-gesture clicking must not erode gaze safety or produce accidental clicks right after pinching.
- **Decision:** Route all clicking exclusively through `ClickExecutor` (opt-in toggle in dashboard & tray), require an explicit one-finger tap (never gaze alone), keep `pinch_repeat_hold_ms=0.0` (one element per deliberate pinch), and enforce `post_pinch_click_guard_ms=550.0` after both pinch press and release.

## ADR-015: Hybrid MobileOne-S0 Gaze360 ONNX + MediaPipe Blendshapes + RBF KernelRidge + Drift Fix
- **Context:** Geometric iris landmarks alone struggle under natural head turns, vertical eyelid motion, and lighting changes, while full recalibration takes ~25–40 seconds when posture shifts slightly.
- **Decision:** Fuse MobileOne-S0 Gaze360 ONNX (`4.97 MB`, CPUExecutionProvider) with bounded Timm & Barth sub-pixel pupil refinement and MediaPipe `eyeLook*` blendshapes (`mobileone_hybrid_v1`, 19 features, auto-fallback to 15-feature `iris_landmark_v1`). Add `rbf_kernel_ridge` to regression comparison, surface a post-calibration error heatmap (`CalibrationResultDialog`), and add a 4-point `DriftCalibrationSession`.

## ADR-016: Optional `R×C` Grid Mode & Batched UIA `FindAllBuildCache`
- **Context:** Dense desktop apps and slight residual gaze inaccuracy make pixel-precise targeting harder than region selection; recursive per-node UIA RPCs are slow.
- **Decision:** Add optional `GridOverlay` (`4×4` default, off by default, toggleable in dashboard/tray) selecting the cell with highest circle-rectangle overlap area (with border-flicker hysteresis), and upgrade `ElementDetector` to issue a single batched `FindAllBuildCache` per top-level window with optional full-cell `clip_rect` scanning and wrapper pruning.

## ADR-017: Calibration-Anchored Grid Matching, Dwell Hysteresis & Smoothstep Glide
- **Context:** Regression predictions near extreme screen corners can pull slightly inward even when the user's raw gaze features closely match their corner calibration samples, and instantaneous cell jumps feel twitchy.
- **Decision:** Persist per-target design-space centroids in `CalibrationProfile.calibration_anchors` (and infer them backward-compatibly from `model.x_fit` for older RBF profiles). Blend Gaussian anchor similarity (with slightly broader sigma on higher-error corner targets) with `cv_mean_px`-scaled circle-overlap area, require `switch_margin=0.14` + `cell_switch_dwell_ms=220 ms` before switching cells, run One Euro filtering strictly once per frame, and animate `VirtualCursorOverlay` with a 60 Hz smoothstep ease-in-out glide (`cursor_glide_ms=420 ms`).

## ADR-018: Hold-Debounced 1-/2-Finger Click Gestures, Strict Cell Ownership & Circle Toggle
- **Context:** Downward finger-tap timers introduce `420 ms` single-click lag and noisy tap velocity detection; rectangle-intersection scanning in Grid Mode bleeds controls across adjacent cells; and some users want clean element boxes without dashed circle outlines.
- **Decision:** Replace downward-tap timing with hold-debounced, latched poses (**1 finger = single click once**, **2 fingers = double click once**, `hold=5`, `release=3` neutral frames, open-hand transition guard). Enforce strict center-in-cell ownership (`cl <= ecx < cr and ct <= ecy < cb`) with `max_elements_per_cell=80`, anchor the discovery status pill below the active cell, and expose `InteractionSettings.show_circle` synced across dashboard Controls, Settings, tray, and both overlays.

## ADR-019: Invisible-by-Default 4×4 Grid Snap, Hidden Circle & Free-Mode Dead-Zone
- **Context:** Grid Snap makes webcam gaze targeting noticeably steadier than raw coordinates, but permanently drawn grid lines and dashed circles add visual clutter during everyday desktop work.
- **Decision:** Default fresh installs to `GridSettings.enabled=True`, `GridSettings.show_grid_overlay=False`, and `InteractionSettings.show_circle=False` — preserving full grid-cell snapping and strict-cell UI discovery with zero visual clutter. Add independent **Show Grid Overlay** and **Show Circle** toggles across dashboard Controls, Settings, and the system tray, plus a gentle `24 px` dead-zone and `140 ms` smooth glide when Grid Snap is turned off.

## ADR-020: Desktop Shell `SysListView32` Resolution, `GA_ROOT` & Foreground Re-scan
- **Context:** Walking 18 UIA parent hops stops inside nested Chromium/Electron containers, while Windows Desktop probes hit empty wallpaper, `WorkerW`, or `#32769` — missing desktop icons — and minimizing a window under the active grid cell never triggered a re-scan.
- **Decision:** Resolve top-level windows via `win32gui.GetAncestor(hwnd, GA_ROOT)` (64-hop fallback), route desktop-shell and empty probe hits directly to `_find_desktop_listview_hwnd()` (`Progman`/`WorkerW` → `SHELLDLL_DefView` → `SysListView32`) while skipping `#32769`, exempt compact named icon tiles (`w ≤ 160`, `h ≤ 140`) from the pattern-less row height filter, and re-scan the active cell on external foreground HWND changes plus a single `0.65 s` empty retry.

## ADR-021: Two-Hand Standby Toggle, 3-Finger Pinch Cycling & Strict Index-Pinch Clicking
- **Context:** Users wanted hands-free start/stop without touching the mouse, a clear physical separation between stepping through detected elements (**3-finger pinch: thumb + index + middle**) and single clicking (**2-finger pinch: thumb + index only**), and zero stray clicks from splayed thumbs or half-open fingers.
- **Decision:** Upgrade MediaPipe `HandLandmarker` to `num_hands=2` with a lighter `~10 Hz` idle standby mode (`two_hand_start_enabled=True` default). Start tracking on 2 hands (`4` frames), stop back to standby on 2 open hands (`5` frames, `≥ 0.55 s`, release-latched with `2.0 s` cooldown), and keep **Emergency Stop (`Ctrl+Alt+Shift+E`)** / errors hard-stopping with the camera released. Map **thumb + index + middle pinch → `PINCH_CYCLE`** (latched until both fingers open past `pinch_open_ratio`) and **thumb + index pinch ONLY → `SINGLE_CLICK`** (`middle_pinch_ratio >= max(open_ratio, close_ratio + 0.14)`, `4`-frame confirmation hold so staggered 3-finger pinches cancel click buildup), keeping strict closed-thumb / curled-finger 1- and 2-finger pose clicks with separate `550 ms` release guards (`enable_click_actions` defaults to `False` for new configs).
