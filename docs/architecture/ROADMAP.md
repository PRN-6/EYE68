# Limitations & Roadmap

## Current Limitations

1. **Webcam frame-rate ceiling:** Standard laptop webcams (e.g. HP Wide Vision HD Camera) cap around `~30 FPS`. Higher rates require a 60 FPS external camera.
2. **RGB vertical gaze ambiguity:** Even with MobileOne-S0 Gaze360 ONNX + sub-pixel pupil refinement + `eyeLook*` blendshapes, RGB webcams lack IR corneal-reflection illumination, so downward eyelid droop still limits vertical accuracy near screen corners. Use 16/25-point calibration, Quick Drift Fix, or optional **Grid Mode** to compensate.
3. **Head-movement envelope:** Large turns (`|yaw| > 22°–38°`, `|pitch| > 18°–30°`) or major distance changes degrade accuracy; use the 4-point **Quick Drift Fix** or recalibrate after moving chair or monitor.
4. **Lighting & eyewear sensitivity:** Strong backlighting, dim rooms, tinted glasses, or lens reflections lower both iris and hand-landmark confidence.
5. **One active target monitor at a time:** Monitor selection, hot-plug handling, and negative-origin DPI mapping are supported, but spanning one calibration seamlessly across multiple monitors simultaneously is not yet implemented.
6. **Personal profiles:** Calibration models are user-, camera-, and seating-distance-specific.
7. **Single-face / up-to-2-hand tracking:** `num_faces=1` keeps face tracking overhead low; `HandLandmarker` uses `num_hands=2` for 2-hand start/stop while single-hand gestures read the primary detected hand (`[0]`). Extra faces or background hands in frame may disrupt detection.
8. **UI Automation coverage varies by app:** Custom-drawn canvases, games, and some GPU-rendered UIs expose limited Windows UIA controls to `ElementDetector`.
9. **Benchmark refresh & clean-VM check pending:** `dist\EYE68-Setup-x64.exe` was rebuilt and self-tested for **`v0.1.0`** (`489d336`), but `data/reports/benchmark_20261219_142106.json` still predates `ac6a68b`–`dd98033`. Re-benchmark `mobileone_hybrid_v1` + `HandTrackerWorker`, code-sign the installer, and verify installation on a clean Windows 10/11 VM without Python.

## Status & Roadmap

| Phase / Version | Scope | Status |
| --- | --- | --- |
| **Phase 1 (`v0.1.0`)** | Webcam pipeline, MediaPipe iris + pose tracking, 9/16/25-pt calibration, regression comparison, One Euro Filter, `#D4FF00` virtual cursor overlay, debug dashboard, accuracy test, benchmarks, desktop integration, standalone packaging & installer | Shipped in **`v0.1.0`** (pre-release; **`75 passed`** on `feat/three-finger-pinch-and-two-hand-control`) |
| **Hybrid Gaze Upgrade (`v0.1.0`)** | MobileOne-S0 Gaze360 ONNX (`mobileone_hybrid_v1`), Timm & Barth sub-pixel pupil refinement, `eyeLook*` blendshapes, `rbf_kernel_ridge`, 4-point Quick Drift Fix, error heatmap dialog, Jump-and-Park stabilization | Shipped in **`v0.1.0`** (`ac6a68b`); live benchmark refresh pending |
| **Phase 2 Interaction & Grid Snap (`v0.1.0` + post-tag)** | Batched UIA `FindAllBuildCache` discovery ring (`GA_ROOT`, Desktop `SysListView32` icons, foreground re-scan + 1-shot retry, strict cell ownership, `max_elements_per_cell=80`), `HandLandmarker` (`num_hands=2`: 2-hand start / 2-open-hand stop, 1-open-hand move, **3-finger pinch** cycle, index-pinch / strict 1-finger click, strict 2-finger double-click), isolated `ClickExecutor` (default OFF), invisible-by-default `4×4` Grid Snap, Free gaze & session dashboard | `v0.1.0` shipped; desktop discovery (`cfda772`), 2-hand toggle, 3-finger pinch, strict click checks & session dashboard on `feat/three-finger-pinch-and-two-hand-control` (live webcam & installer rebuild pending) |
| **Phase 3 (post-`v0.1.0`, Planned)** | Cross-monitor cursor spanning, code signing for SmartScreen, multi-condition accuracy plotting scripts, optional right-click/scroll gestures, GPU/DirectML execution provider option for ONNX Runtime | Planned |
