# Limitations & Roadmap

## Current Limitations

1. **Webcam frame-rate ceiling:** Standard laptop webcams (e.g. HP Wide Vision HD Camera) cap around `~30 FPS`. Higher rates require a 60 FPS external camera.
2. **RGB iris vertical ambiguity:** Without IR corneal-reflection illumination, eyelids move downward alongside downward eye rotation, limiting vertical accuracy near screen edges.
3. **Head-movement envelope:** Large turns (`|yaw| > 22°–38°`, `|pitch| > 18°–30°`) or major distance changes degrade gaze accuracy; recalibrate after moving chair or display.
4. **Lighting & eyewear sensitivity:** Strong backlighting, dim rooms, tinted glasses, or lens reflections lower iris and hand-landmark confidence.
5. **One active target monitor at a time:** Monitor selection, hot-plug handling, and negative-origin DPI mapping are supported, but spanning one calibration seamlessly across multiple monitors simultaneously is not yet implemented.
6. **Personal profiles:** Calibration models are user-, camera-, and seating-distance-specific.
7. **Single-face / single-hand tracking:** `num_faces=1` and `num_hands=1` keep CPU usage low; extra faces or hands in frame may disrupt detection.
8. **UI Automation coverage varies by app:** Custom-drawn canvases, games, and some GPU-rendered UIs may expose limited Windows UIA controls to `ElementDetector`.
9. **Clean-machine installer verification pending:** `EYE68-Setup-x64.exe` needs testing on a separate clean Windows 10/11 VM without Python before public release. Also update `THIRD_PARTY_NOTICES.txt` to include `uiautomation`, `comtypes`, `Pillow`, and `hand_landmarker.task`.

## Status & Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| **Phase 1** | Webcam pipeline, MediaPipe iris + pose tracking, 9/16/25-pt calibration, Polynomial vs Ridge comparison, One Euro + Fixation-Lock, `#D4FF00` virtual cursor overlay, debug dashboard, accuracy test, benchmarks, desktop integration, standalone packaging & installer | Complete (packaging verification ongoing for Phase 2 additions) |
| **Phase 2** | Circular UIA discovery ring (`DiscoveryRingOverlay`), parallel `HandLandmarker` gesture recognition (pinch = cycle, 1-finger tap = click / double-click), isolated `ClickExecutor` | Implemented in working tree (`tests/test_interaction.py` passing; pending post-Phase-2 rebuild & live UX tuning) |
| **Phase 3 (Planned)** | **L2CS-Net** ONNX gaze backend via `GazeBackend`, cross-monitor cursor spanning, code signing for SmartScreen, multi-condition accuracy plotting tools, optional right-click/scroll gestures | Planned |
