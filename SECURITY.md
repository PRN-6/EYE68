# Security & Privacy Policy

## Local-Only & Offline Design

- **No network calls at runtime:** EYE68 runs MediaPipe Face Landmarker locally from the bundled `models/face_landmarker.task`. No webcam frames, landmarks, or gaze coordinates leave your device.
- **Per-user writable storage & non-admin install:** Settings, JSON calibration profiles, accuracy/benchmark reports, and rotating logs (`1 MB × 3`) live in `%LOCALAPPDATA%\EYE68` (`~/.eye68` on non-Windows; overridable via `EYE68_DATA_DIR`). The Inno Setup installer (`installer.iss`) defaults to `PrivilegesRequired=lowest`, and Windows auto-start is disabled by default (opt-in via per-user `HKCU\...\Run` only).
- **No `pickle` deserialization:** All persisted files use plain versioned JSON.
- **No OS input injection (Phase 1):** EYE68 never invokes Windows mouse movement, cursor hiding, or click injection APIs. Automated checks in `tests/test_overlay_and_safety.py` verify this invariant.
- **Global emergency stop hotkey:** Default `Ctrl+Alt+Shift+E` uses Win32 `RegisterHotKey` (no low-level keyboard hook) to stop tracking and hide the overlay immediately.
- **No secrets or cloud APIs:** EYE68 does not use paid APIs, LLMs, or external telemetry services.

## Supported Versions

| Version | Supported |
| --- | --- |
| `main` / Phase 1 (`0.1.x`) | Yes |

## Reporting a Vulnerability

If you discover a security or privacy issue (for example, unsafe deserialization, accidental frame persistence, unintended input injection, installer privilege issues, or path traversal in profile handling):

1. Please **do not** open a public issue with exploit details.
2. Report it privately using GitHub **Security Advisories** (`https://github.com/PRN-6/EYE/security/advisories/new`) or contact the maintainer listed in the repository commit history.
3. Include affected file(s), reproduction steps, and expected vs actual behavior.
