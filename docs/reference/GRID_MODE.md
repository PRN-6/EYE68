# Grid Mode Reference (`overlay/grid_overlay.py`)

Optional screen-partitioning targeting mode introduced in commit `a3e87e1` to make eye-gaze region selection effortless and rock-steady even on dense UIs or when webcam vertical precision varies.

## 1. Concept

Instead of aiming a tiny cursor directly at small icons, **Grid Mode** splits the active display into an `R×C` grid (default **`4×4`**, clamped to `2`–`8` per axis) and selects the cell with the **largest covered area** of the user's live gaze circle `(cx, cy, radius_px)`.

## 2. Core Functions

| Symbol | Purpose |
| --- | --- |
| `GridCell` | Immutable physical-pixel cell (`index`, `row`, `col`, `left/top/right/bottom`, `center_phys`, `enclosing_radius_phys`, `rect_tuple`, `label` e.g. `R2C3`). |
| `build_grid_cells(screen, rows, cols)` | Partitions `screen.physical_width × screen.physical_height` evenly into `R×C` cells. |
| `circle_rect_overlap_area(cx, cy, r, l, t, r_, b, samples=15)` | Vectorized NumPy grid-sampling estimate of `circle ∩ rectangle` area in px². |
| `select_best_grid_cell(cells, cx, cy, r, *, current_cell=None, switch_margin=0.0)` | Returns `(winning_cell, overlap_fraction_of_circle)`. Optional `switch_margin` requires a competing cell to exceed the current cell's overlap fraction before switching, preventing border flicker. |
| `GridOverlay` | Click-through fullscreen PySide6 overlay (`WS_EX_LAYERED \| WS_EX_TRANSPARENT \| WS_EX_TOPMOST \| WS_EX_TOOLWINDOW \| WS_EX_NOACTIVATE`). |

## 3. Visual States

- **Active cell:** `#D4FF00` border fill (`alpha 42` steering / `26` parked), dashed enclosing circle centered on the cell, label with overlap percentage (e.g. `R2C3 (68%)`).
- **Inactive cells:** subtle grid lines controlled by `show_grid_lines` and `grid_line_opacity`.
- **While steering:** draws the dashed live gaze overlap circle so users immediately see which cell covers the most area.

## 4. Integration with UIA Element Discovery

When `GridSettings.enabled` and `GridSettings.scan_full_cell` are both `True`, `Eye68Controller` passes:
- `center = active_cell.center_phys`
- `radius_override = active_cell.enclosing_radius_phys`
- `clip_rect = active_cell.rect_tuple`

`ElementDetector` then scans the entire selected cell cleanly via batched `FindAllBuildCache`, allowing pinch-cycling through every interactive button/link inside that region.

## 5. `GridSettings` Defaults (`config/settings.py`)

| Setting | Default | Description |
| --- | ---: | --- |
| `enabled` | `False` | Toggleable in dashboard Controls, Settings, and system tray (`4×4 Grid Mode`) |
| `rows` / `cols` | `4` / `4` | Grid dimensions (`2`–`8`) |
| `show_grid_lines` | `True` | Draw inactive cell borders |
| `show_cell_labels` | `True` | Show `R#C#` labels (and overlap `%` on active cell) |
| `grid_line_opacity` | `0.24` | Opacity of inactive grid lines (`0.05`–`0.8`) |
| `scan_full_cell` | `True` | Clip UIA discovery to full active cell bounds |

## 6. Verification

Tested in `tests/test_grid_mode.py` (`7` tests): screen partitioning, overlap area accuracy, highest-area border selection, `GridSettings` JSON roundtrip, and Win32 extended overlay styles.
