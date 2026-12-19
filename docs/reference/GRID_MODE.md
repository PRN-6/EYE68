# Grid Mode Reference (`overlay/grid_overlay.py`)

Optional screen-partitioning targeting mode (`a3e87e1`, upgraded with calibration-anchored matching in `e5b99b3`) that makes eye-gaze region selection accurate and flicker-free even on dense UIs or near inward-pulled screen corners.

## 1. Concept

Instead of aiming a tiny cursor directly at small icons, **Grid Mode** splits the active display into an `R×C` grid (default **`4×4`**, clamped to `2`–`8` per axis) and selects the winning cell using:

1. **Calibration target anchor matching** (when calibrated and `use_calibration_matching=True`): compares the live standardized design-space feature vector `d_live` directly against saved per-target calibration centroids (`CalibrationProfile.calibration_anchors`), catching inward-pulled corners even when raw regression predictions land slightly short.
2. **Accuracy-weighted circle-rectangle overlap:** scales the effective overlap radius dynamically using `cv_mean_px` (`clamp(max(eff_r * 0.9, cv_mean_px * 0.90), 95, 240)` px) and computes the covered fraction per cell.
3. **Stability controls:** requires a competing cell to beat the current cell by `switch_margin` (`0.14`) and stay ahead for `cell_switch_dwell_ms` (`220 ms`) before switching, then smoothly glides the virtual cursor (`cursor_glide_ms = 420 ms` smoothstep ease-in-out at 60 Hz).

## 2. Core Functions & Types

| Symbol | Purpose |
| --- | --- |
| `GridCell` | Immutable physical-pixel cell (`index`, `row`, `col`, `left/top/right/bottom`, `center_phys`, `enclosing_radius_phys`, `rect_tuple`, `label` e.g. `R2C3`). |
| `CalibrationAnchor` | Design-space prototype (`target_id`, `u`, `v`, `cv_error_px`, `centroid_design`, `pred_u`, `pred_v`) saved per calibrated target in `CalibrationProfile.calibration_anchors`. |
| `build_grid_cells(screen, rows, cols)` | Partitions `screen.physical_width × screen.physical_height` evenly into `R×C` cells. |
| `build_calibration_anchors(profile)` | Returns `(anchors, sigma_d, cv_mean_px)`. Uses explicit `profile.calibration_anchors` when present, and infers centroids from `model.x_fit` + `per_target_errors` for previously saved RBF profiles. |
| `circle_rect_overlap_area(cx, cy, r, l, t, r_, b, samples=15)` | Vectorized NumPy grid-sampling estimate of `circle ∩ rectangle` area in px². |
| `select_best_grid_cell(cells, cx, cy, r, *, current_cell=None, switch_margin=0.0)` | Pure circle-overlap cell selector with optional border-flicker hysteresis. |
| `select_grid_cell_calibrated(cells, screen, cx, cy, r, *, feature_vector, model, anchors, anchor_sigma, cv_mean_px, current_cell, switch_margin=0.14, use_calibration_match=True)` | Blends Gaussian design-space anchor probabilities (slightly broader sigma on high-error corner targets) with overlap fractions: `score = (1 - α) * overlap + α * cell_prob` where `α = 0.65 * clamp(match_conf * 1.15, 0.30, 1.0)`. Returns `(winning_cell, score_fraction, effective_radius_px)` and falls back cleanly to pure overlap when uncalibrated or disabled. |
| `GridOverlay` | Click-through fullscreen PySide6 overlay (`WS_EX_LAYERED \| WS_EX_TRANSPARENT \| WS_EX_TOPMOST \| WS_EX_TOOLWINDOW \| WS_EX_NOACTIVATE`). |

## 3. Visual States

- **Active cell:** `#D4FF00` border fill (`alpha 42` steering / `26` parked), dashed enclosing circle centered on the cell, label with score/overlap percentage (e.g. `R2C3 (68%)`).
- **Inactive cells:** subtle grid lines controlled by `show_grid_lines` and `grid_line_opacity`.
- **While steering:** draws the dashed live gaze overlap circle at the effective radius so users see which cell covers the most area.

## 4. Integration with UIA Element Discovery

When `GridSettings.enabled` and `GridSettings.scan_full_cell` are both `True`, `Eye68Controller` passes:
- `center = active_cell.center_phys`
- `radius_override = active_cell.enclosing_radius_phys`
- `clip_rect = active_cell.rect_tuple`

`ElementDetector` then scans the entire selected cell via batched `FindAllBuildCache`, allowing pinch-cycling through every interactive button/link inside that region.

## 5. `GridSettings` Defaults (`config/settings.py`)

| Setting | Default | Description |
| --- | ---: | --- |
| `enabled` | `False` | Toggleable in dashboard Controls, Settings, and system tray (`4×4 Grid Mode`) |
| `rows` / `cols` | `4` / `4` | Grid dimensions (`2`–`8`) |
| `show_grid_lines` | `True` | Draw inactive cell borders |
| `show_cell_labels` | `True` | Show `R#C#` labels (and percentage on active cell) |
| `grid_line_opacity` | `0.24` | Opacity of inactive grid lines (`0.05`–`0.8`) |
| `scan_full_cell` | `True` | Clip UIA discovery to full active cell bounds |
| `switch_margin` | `0.14` | Score margin required to switch off the current cell |
| `cell_switch_dwell_ms` | `220.0` | Hold delay before committing a cell switch (configurable `0`–`800 ms`) |
| `cursor_glide_ms` | `420.0` | Smoothstep ease-in-out cursor glide duration (configurable `120`–`1000 ms`) |
| `use_calibration_matching` | `True` | Blend design-space calibration anchors with overlap area |

## 6. Verification

Tested in `tests/test_grid_mode.py` (**`11` tests**): screen partitioning, overlap area accuracy, border selection, hysteresis preventing flicker, smoothstep cursor glide interpolation/settling, calibration-anchored snapping of inward-pulled corners, backward-compatible RBF profile anchor inference, `GridSettings` JSON roundtrip, and Win32 extended overlay styles.
