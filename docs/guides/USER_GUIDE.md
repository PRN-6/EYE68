# User Guide

A practical guide to launching, calibrating, and using **EYE68** day-to-day on Windows 11.

## 1. Launch & System Tray

- **From installer:** Run `EYE68-Setup-x64.exe` (non-admin per-user install) and launch **EYE68** from the Start Menu or optional Desktop shortcut.
- **From source:** Run `run-dev.bat` (or `.\.venv\Scripts\python.exe main.py`).
- Launching EYE68 a second time brings the existing window to the front instead of claiming the webcam twice.
- Closing the dashboard minimizes EYE68 to the **system tray** by default. Right-click the tray icon for **Open EYE68**, **Start/Stop Tracking**, **Calibrate**, **Toggle Virtual Cursor**, **4×4 Grid Mode**, **Show Grid Overlay**, **Show Circle**, **Enable Click Actions**, **Settings**, and **Exit**.
- **2-hand start / 2-open-hand stop (standby):** On launch (when enabled in Settings, default ON), EYE68 starts in **`STANDBY (2 HANDS)`**. Show **both hands** briefly (`4` frames) to start tracking smoothly without reopening the webcam. While tracking, hold **2 open hands** (`5` frames, `≥ 0.55 s`) to return to standby. Clicking **Stop Tracking** re-arms standby after a `2.0 s` cooldown; **Emergency Stop (`Ctrl+Alt+Shift+E`)** stops everything and releases the webcam immediately.
- **Emergency stop hotkey:** Press **`Ctrl+Alt+Shift+E`** from any app to stop tracking, release the webcam, and hide overlays immediately (customizable in Settings; requires at least one modifier key).

## 2. Lighting & Camera Positioning

- Sit comfortably facing your laptop webcam with even, **front-facing** lighting.
- Avoid bright windows or lamps directly behind your head.
- Click **Start Tracking** and verify your iris rings and eye contours track smoothly in the live preview.
- By default (`gaze_backend = "auto"`), EYE68 uses the hybrid **MobileOne-S0 Gaze360 ONNX + MediaPipe** backend when `models/mobileone_s0_gaze.onnx` is present, falling back cleanly to `iris_landmark_v1` (iris + `eyeLook*` blendshapes).

## 3. Calibration, Error Heatmap & Quick Drift Fix

1. Choose a target monitor in **Settings → Windows** if you have multiple displays.
2. Select a calibration grid size (default: **16-point (balanced)**):
   - **9-point (fast):** quick baseline.
   - **16-point (balanced):** recommended default.
   - **25-point (precise):** densest corner coverage.
3. Click **Calibrate** or **Recalibrate**, keep your head naturally still (watch the head-drift guide; warning threshold `7.0°`), and follow the glowing `#D4FF00` dot.
   - `ESC` cancels; `R` restarts calibration.
4. On completion, EYE68 evaluates polynomial, ridge, and **RBF KernelRidge** models with target-grouped cross-validation, displays the **per-target error heatmap dialog**, and saves your plain JSON profile to `%LOCALAPPDATA%\EYE68\profiles\`.
5. Select **Correct drift** when posture shifts slightly during a session. It uses four points and keeps the previous correction if it performs better on those points.

## 4. Choose how to move the cursor

| Mode | How it works |
| --- | --- |
| **Free gaze** | Follows your gaze continuously and switches off grid snap. Choose this for direct screen positioning. |
| **Fixation** | Holds a point until your gaze stays outside the lock radius. Adjust the radius in Settings under Smoothing. |
| **Open hand** | The default mode. Show an open hand to move and lower it to park. Requires hand gestures. |
| **Blink** | Look at a new location and blink. The cursor moves after several stable samples. |

The cursor pauses during blinks by default and fades on tracking loss. **Show cursor** controls visibility. Gesture clicks have a separate switch.

## 5. Grid Snap Mode (`4×4` Invisible Default)

**Grid Snap** is **enabled by default** (`4×4`) with both the **grid overlay and circle outline hidden by default** so your screen stays clutter-free. Change **Grid snap**, **Show grid**, and **Show circle** under Cursor movement or in the tray.

- Divides the active monitor into an `R×C` grid (choose 3×3, 4×4 or 5×5 in Settings, default `4×4`).
- Matches your live gaze features directly against your **calibration target anchors** (blended with accuracy-weighted circle-overlap area), helping inward-pulled corners still land cleanly in the right cell.
- Hold gaze briefly on a competing cell (`Cell hold delay`, default `220 ms`, with `0.14` switch margin) to switch without border flicker; the virtual cursor glides smoothly to the cell center (`Cursor glide time`, default `420 ms`).
- With grid snap off, the cursor can follow small corrections without a fixed 24-pixel dead zone.
- When **Scan full cell** is enabled (default), the UI element detector scans all interactive controls inside the selected cell (including Windows Desktop icons via `SysListView32` and deep Chromium/Electron apps via `GA_ROOT`) and automatically re-scans if the foreground window changes beneath the same cell, so you can 3-finger-pinch-cycle straight through dense toolbars, desktop icons, or page links.

## 6. Discovery Ring & Hand Gestures

Windows clicks are off for new configurations. Enable **Allow gesture clicks in Windows** in Settings or **Enable Click Actions** in the tray to use click gestures. The selected control or displayed cursor position determines the click location.

- **2 hands (in standby) → Start / 2 open hands (while tracking) → Stop:** Hands-free start/stop toggle (uncheck **Use two hands to start and stop** in Settings to keep the webcam fully off when stopped).
- **1 Open Hand (all 4 fingers extended, thumb separated):** unlocks and steers the cursor smoothly with your eyes. Close into a **fist** or lower your hand to park/lock instantly at `0.00 px` shake.
- **Discovery Ring:** after locking onto a spot (`~160 ms` delay) or cell, EYE68 scans interactive Windows controls using batched UI Automation (strictly owned by the active cell in Grid Mode, up to `80` items per cell, including Windows Desktop icons) and places non-overlapping numbered badges. Toggle **Show circle** under Cursor movement, Settings, or the system tray (`Show Circle`) to hide the dashed circle outlines while keeping boxes and numbers.
- **3-finger pinch (thumb + index + middle tips touch):** cycles the virtual cursor strictly **one element per deliberate pinch** (stays latched until both fingers open before pinching again).
- **Index pinch (thumb tip + index tip touch, middle finger apart):** dispatches a **single left click** strictly **once per pinch** (`4`-frame confirmation hold so staggered 3-finger pinches cancel click buildup; release before pinching again).
- **1 finger (index open; thumb, middle, ring, and pinky ALL closed, held `5` frames):** *(still active alongside index pinch)* dispatches a **single left click** once per hold. Lower your hand to neutral (`3` frames) to re-arm.
- **2 fingers (index + middle open; thumb, ring, and pinky ALL closed, held `5` frames):** dispatches a **double left click** once per hold. Lower your hand to neutral (`3` frames) to re-arm.
- Separate `550 ms` post-pinch release guards prevent cross-triggers between 3-finger cycling and index-pinch / 1-/2-finger clicking, fist guards block closed-hand misfires, and raising/lowering an open palm blocks stray clicks.
- **Quick disable:** Uncheck **Allow gesture clicks in Windows** in **Settings** or disable **Enable Click Actions** in the tray at any time to keep EYE68 in preview-only mode.

## 7. Accuracy Testing

In **Session**, click **Run test** (pick a condition tag: `normal`, `bright`, `dim`, or `head_movement`) and fixate on each randomized crosshair target. EYE68 saves a JSON report in `%LOCALAPPDATA%\EYE68\reports\` with mean, median, and p95 pixel error, raw vs filtered stationary jitter RMS, and tracking latency.

The test uses a separate continuously moving filter. Hand and blink movement modes, selected controls and grid centers cannot pin the test marker. Watch the crosshair, even when the lime marker is offset. If the app cannot collect enough samples on a target, it ends the test without reporting a misleading score.

Use the median error for typical pointing distance. The 95th percentile (p95) shows how large the error gets on less reliable samples. Compare two runs under similar conditions. The processing latency excludes display and animation time.
