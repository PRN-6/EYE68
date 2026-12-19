# Limitations & Roadmap

## Current Limitations

1. **Webcam frame-rate ceiling:** Standard laptop webcams (e.g. HP Wide Vision HD Camera) cap around `~30 FPS`. Higher rates require a 60 FPS external camera.
2. **RGB vertical gaze ambiguity:** Even with MobileOne-S0 Gaze360 ONNX + sub-pixel pupil refinement + `eyeLook*` blendshapes, RGB webcams lack IR corneal-reflection illumination, so downward eyelid droop still limits vertical accuracy near screen corners. Use 16/25-point calibration, Quick Drift Fix, or optional **Grid Mode** to compensate.
3. **Head-movement envelope:** Large turns (`|yaw| > 22°–38°`, `|pitch| > 18°–30°`) or major distance changes degrade accuracy; use the 4-point **Quick Drift Fix** or recalibrate after moving chair or monitor.
4. **Lighting & eyewear sensitivity:** Strong backlighting, dim rooms, tinted glasses, or lens reflections lower both iris and hand-landmark confidence.
5. **One active target monitor at a time:** Monitor selection, hot-plug handling, and negative-origin DPI mapping are supported, but spanning one calibration seamlessly across multiple monitors simultaneously is not yet implemented.
6. **Personal profiles:** Calibration models are user-, camera-, and seating-distance-specific.
7. **Single-face / single-hand tracking:** `num_faces=1` and `num_hands=1` keep CPU overhead low; extra faces or hands in frame may disrupt detection.
8. **UI Automation coverage varies by app:** Custom-drawn canvases, games, and some GPU-rendered UIs expose limited Windows UIA controls to `ElementDetector`.
9. **Post-Phase-2 rebuild & benchmark pending:** `dist\EYE68-Setup-x64.exe` and `data/reports/benchmark_20261219_142106.json` were captured prior to `ac6a68b`, `a3e87e1`, `e5b99b3`, `60dd140`, and `d35edbb`. Rebuild and re-benchmark to measure `mobileone_hybrid_v1` + `HandTrackerWorker` in the packaged executable, and verify the installer on a clean Windows 10/11 VM without Python.

## Status & Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| **Phase 1** | Webcam pipeline, MediaPipe iris + pose tracking, 9/16/25-pt calibration, regression comparison, One Euro Filter, `#D4FF00` virtual cursor overlay, debug dashboard, accuracy test, benchmarks, desktop integration, standalone packaging & installer | Complete (`59 passed` tests; rebuild recommended for latest commits) |
| **Hybrid Gaze Upgrade** | MobileOne-S0 Gaze360 ONNX (`mobileone_hybrid_v1`), Timm & Barth sub-pixel pupil refinement, `eyeLook*` blendshapes, `rbf_kernel_ridge`, 4-point Quick Drift Fix, error heatmap dialog, Jump-and-Park stabilization | Implemented & unit-tested (`ac6a68b`); live benchmark refresh pending |
| **Phase 2 Interaction & Grid Mode** | Batched UIA `FindAllBuildCache` discovery ring (strict cell ownership, `max_elements_per_cell=80`, hidden-by-default circle), parallel `HandLandmarker` gestures (open-hand move, pinch cycle, hold-debounced 1-finger click / 2-finger double-click), isolated `ClickExecutor`, invisible-by-default `4×4` calibration-anchored Grid Snap (`show_grid_overlay` toggle) & smoothstep glide | Implemented & unit-tested (`a14c981`–`d35edbb` + working tree); live tuning & packaging verification pending |
| **Phase 3 (Planned)** | Cross-monitor cursor spanning, code signing for SmartScreen, multi-condition accuracy plotting scripts, optional right-click/scroll gestures, GPU/DirectML execution provider option for ONNX Runtime | Planned |
