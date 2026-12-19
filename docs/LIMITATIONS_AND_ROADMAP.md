# Limitations & Roadmap

## Documented Phase 1 Limitations

1. **Webcam frame-rate ceiling:** Standard integrated laptop webcams (e.g., HP Wide Vision HD Camera) cap at `~30 FPS`. Higher tracking rates require a 60 FPS external camera.
2. **RGB iris resolution limits:** Ordinary 720p/480p webcams without infrared corneal-reflection illumination have fundamental vertical gaze ambiguity because eyelids move downward alongside downward eye rotation. Expect noticeable pixel error (especially near screen corners) compared to dedicated IR eye trackers.
3. **Head-movement envelope:** Calibration compensates for natural posture shifts, but large turns (`|yaw| > 22°–38°` or `|pitch| > 18°–30°`), leaning far out of frame, or moving significantly closer/farther from the calibration position degrades accuracy. Recalibration is recommended after moving the laptop or chair.
4. **Lighting & eyewear sensitivity:** Strong backlighting, dim rooms, tinted glasses, or bright screen reflections on lenses can reduce iris landmark confidence and increase jitter.
5. **One active target monitor at a time:** Multi-monitor selection, hot-plug handling, and negative-origin DPI coordinate mapping are implemented (`DesktopSettings.target_monitor_name`), but seamless single-calibration spanning of the virtual cursor across multiple monitors simultaneously is not yet implemented.
6. **Personal profiles:** Calibration models are user-, camera-, and seating-distance-specific; they are not intended to transfer across different people or monitors.
7. **Single-face tracking:** Only `num_faces=1` is enabled; another face entering the frame may disrupt tracking.
8. **No OS interaction by design:** Phase 1 strictly excludes mouse cursor control, clicking, dwell-click, finger gestures, magnetic target snapping, screen understanding, and LLM integration.

## Roadmap (Future Phases)

- **Dedicated neural gaze backend:** Plug in **L2CS-Net** (via `onnxruntime`, already included in `requirements.txt` and packaging specs) through the existing `GazeBackend` interface in `tracking/gaze_estimator.py` for improved accuracy under wider head poses and varied lighting.
- **Cross-monitor virtual cursor spanning:** Extend calibration and `VirtualCursorOverlay` to seamlessly span virtual desktop geometries across mixed-DPI monitors without switching the active target monitor.
- **Code signing & installer polish:** Sign `EYE68.exe` and `EYE68-Setup-x64.exe` for release distribution to suppress SmartScreen warnings.
- **Expanded evaluation reports:** Add comparative visualization scripts to plot accuracy and jitter reports across lighting conditions (`normal`, `bright`, `dim`, `head_movement`).
- **Phase 2+ interaction features:** Only after Phase 1 accuracy targets are validated, consider separate opt-in modules for gestures, clicking, or target assistance.
