# Architecture Decision Records (ADRs)

Short records explaining non-obvious design choices made in EYE68 Phase 1.

## ADR-001: Prefer MSMF over DirectShow on Windows

- **Context:** Probing the laptop's HP Wide Vision HD Camera showed `cv2.CAP_DSHOW` delivering only `16.6 FPS` even when requesting `30 FPS`, while `cv2.CAP_MSMF` sustained `30.2–30.7 FPS` at both `640×480` and `1280×720`.
- **Decision:** `camera/capture.py` orders backends as `("msmf", "dshow", "default")` when `backend="auto"`.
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
