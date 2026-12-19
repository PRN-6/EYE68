# Security & Privacy Policy

## Local-Only & Offline Design

- **No network calls at runtime:** EYE68 runs MediaPipe Face Landmarker locally from `models/face_landmarker.task`. No webcam frames, landmarks, or gaze coordinates leave your device.
- **No `pickle` deserialization:** Settings, calibration profiles, accuracy reports, and benchmark outputs use plain versioned JSON files.
- **No OS input injection (Phase 1):** EYE68 never invokes Windows mouse movement, cursor hiding, or click injection APIs. Automated checks in `tests/test_overlay_and_safety.py` verify this invariant.
- **No secrets or cloud APIs:** EYE68 does not use paid APIs, LLMs, or external telemetry services.

## Supported Versions

| Version | Supported |
| --- | --- |
| `main` / Phase 1 (`0.1.x`) | Yes |

## Reporting a Vulnerability

If you discover a security or privacy issue (for example, unsafe deserialization, accidental frame persistence, unintended input injection, or path traversal in profile handling):

1. Please **do not** open a public issue with exploit details.
2. Report it privately using GitHub **Security Advisories** (`https://github.com/PRN-6/EYE/security/advisories/new`) or contact the maintainer listed in the repository commit history.
3. Include affected file(s), reproduction steps, and expected vs actual behavior.
