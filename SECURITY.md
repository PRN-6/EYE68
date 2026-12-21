# Security & Privacy Policy

## Local-Only & Offline Design

- **No network calls at runtime:** EYE68 runs MediaPipe `FaceLandmarker`, MediaPipe `HandLandmarker`, and MobileOne-S0 Gaze360 ONNX locally from `models/`. No webcam frames, landmarks, or gaze coordinates leave your device.
- **Per-user writable storage & non-admin install:** Settings, JSON calibration profiles, accuracy/benchmark reports, and rotating logs (`1 MB × 3`) live in `%LOCALAPPDATA%\EYE68` (`~/.eye68` on non-Windows; overridable via `EYE68_DATA_DIR`). `installer.iss` uses `PrivilegesRequired=lowest`, and Windows auto-start is disabled by default (opt-in via per-user `HKCU\...\Run` only).
- **No `pickle` deserialization:** All persisted files use plain versioned JSON.
- **Strict OS input isolation:** Only `interaction/click_executor.py` may dispatch Win32 `SendInput` left clicks, gated by `InteractionSettings.enable_click_actions` (defaults to `False` for new configs; toggleable in Settings and the system tray) and triggered only by explicit **thumb + index pinch** (middle apart, 4-frame hold), strict **1-finger** (click), or strict **2-finger** (double-click) gestures — protected by `550 ms` mutual post-pinch release guards and audited automatically by `tests/test_overlay_and_safety.py`.
- **Global emergency stop hotkey:** Default `Ctrl+Alt+Shift+E` uses Win32 `RegisterHotKey` (no low-level keyboard hook) to stop tracking and hide all overlays immediately.
- **No secrets or cloud APIs:** EYE68 does not use paid APIs, LLMs, or external telemetry services.

## Supported Versions

| Version | Supported |
| --- | --- |
| `v0.1.1` (`0.1.x`, pre-release) | Yes |

## Reporting a Vulnerability

If you discover a security or privacy issue (unsafe deserialization, accidental frame persistence, unintended input injection, installer privilege issues, or path traversal in profile handling):

1. Please **do not** open a public issue with exploit details.
2. Report it privately using GitHub **Security Advisories** (`https://github.com/PRN-6/EYE/security/advisories/new`) or contact the maintainer listed in the repository commit history.
3. Include affected file(s), reproduction steps, and expected vs actual behavior.
