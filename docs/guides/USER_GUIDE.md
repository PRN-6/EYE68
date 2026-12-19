# User Guide

A practical guide to launching, calibrating, and using **EYE68** day-to-day on Windows 11.

## 1. Launch & System Tray

- **From installer:** Run `EYE68-Setup-x64.exe` (non-admin per-user install) and launch **EYE68** from the Start Menu or optional Desktop shortcut.
- **From source:** Run `run-dev.bat` (or `.\.venv\Scripts\python.exe main.py`).
- Launching EYE68 a second time brings the existing window to the front instead of claiming the webcam twice.
- Closing the dashboard minimizes EYE68 to the **system tray** by default (configurable in Settings). Right-click the tray icon for **Open EYE68**, **Start/Stop Tracking**, **Calibrate**, **Toggle Virtual Cursor**, **Enable OS Click Actions**, **Settings**, and **Exit**.
- **Emergency stop hotkey:** Press **`Ctrl+Alt+Shift+E`** from any app to stop tracking and hide overlays immediately (customizable in Settings; requires at least one modifier key).

## 2. Lighting & Camera Positioning

- Sit comfortably facing the laptop screen with even, **front-facing** lighting.
- Avoid bright windows or lamps directly behind your head.
- Click **Start Tracking** and verify your iris rings and contours lock smoothly in the live preview.
- Keep your head near the same distance and angle during calibration and normal use.

## 3. Calibration (9 / 16 / 25 Points)

1. Choose a target monitor in **Settings → Windows Desktop Integration** if you have multiple displays.
2. Select a grid size:
   - **9-point (fast):** quick baseline.
   - **16-point (balanced):** recommended for everyday use.
   - **25-point (precise):** best coverage across corners.
3. Click **Calibrate / Recalibrate**, keep your head naturally still, and follow the glowing `#D4FF00` dot.
   - Frames with blinks, occlusion, low confidence, or excessive head motion are rejected automatically.
   - Press **`ESC`** to cancel or **`R`** to restart.
4. On completion, EYE68 compares **Polynomial (deg 2)**, **Ridge (linear, gaze + pose)**, and **Ridge (poly deg 2 + pose)**, selects the best model using unseen-target cross-validation, and saves your profile as plain JSON under `%LOCALAPPDATA%\EYE68\profiles\`.

## 4. Virtual Cursor & Fixation-Lock

- The **`#D4FF00` circular outline + center dot** floats above apps as a click-through overlay without moving the real Windows mouse pointer.
- **Fixation-Lock** (`enabled` by default) moves smoothly to where you look, then locks dead-still (`0.00 px` shake) once gaze settles. Look deliberately past the lock radius to move to a new area.
- **Blink handling:** cursor freezes in place during blinks without jumping on reopen.
- **Tracking loss:** cursor fades smoothly when your face leaves the frame or confidence drops.

## 5. Discovery Ring & Hand Gestures (Phase 2)

When **Element Discovery Ring** and **Hand Gestures** are enabled in Settings:

- Once the cursor locks onto a spot (`~160 ms` delay), a dashed **discovery ring** appears and scans nearby interactive Windows controls (buttons, checkboxes, links, tabs, etc.), numbering each control inside the ring.
- **Pinch (thumb tip + index tip touch):** cycles the virtual cursor smoothly onto the next detected element (release before pinching again to advance).
- **One-finger downward tap** (index extended, ≥2 other fingers curled, thumb separated):
  - Single tap → waits `420 ms` for a possible second tap, then dispatches a **single left click**.
  - Double tap within `420 ms` → dispatches a **double left click**.
  - An expanding ripple confirms each dispatched click.
- **Quick disable:** Uncheck **OS Click Actions** in the **Settings** tab or **system tray menu** at any time to keep gaze + discovery ring in preview-only mode.

## 6. Accuracy Testing

Click **Run Accuracy Test** (pick a condition tag: `normal`, `bright`, `dim`, or `head_movement`) and fixate on each randomized crosshair target. EYE68 saves a JSON report in `%LOCALAPPDATA%\EYE68\reports\` with mean, median, and p95 pixel error, raw vs filtered stationary jitter RMS, and tracking latency.
