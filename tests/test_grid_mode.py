"""Tests for optional screen grid targeting mode (highest circle-overlap cell)."""

from __future__ import annotations

import math
import sys

import pytest

from config.settings import AppSettings, GridSettings, ScreenInfo
from overlay.grid_overlay import (
    GridOverlay,
    build_grid_cells,
    circle_rect_overlap_area,
    select_best_grid_cell,
)


def _sample_screen() -> ScreenInfo:
    return ScreenInfo(
        name="TEST",
        logical_x=0,
        logical_y=0,
        logical_width=1536,
        logical_height=864,
        physical_width=1920,
        physical_height=1080,
        device_pixel_ratio=1.25,
    )


@pytest.mark.parametrize("rows,cols", [(3, 3), (4, 4), (5, 5)])
def test_build_grid_cells_partitions_screen_cleanly(rows: int, cols: int) -> None:
    screen = _sample_screen()
    cells = build_grid_cells(screen, rows, cols)
    assert len(cells) == rows * cols
    assert [c.index for c in cells] == list(range(rows * cols))

    total_area = sum(c.width * c.height for c in cells)
    assert total_area == screen.physical_width * screen.physical_height

    # Verify exact edge coverage and non-overlapping boundaries.
    assert min(c.left for c in cells) == 0
    assert min(c.top for c in cells) == 0
    assert max(c.right for c in cells) == screen.physical_width
    assert max(c.bottom for c in cells) == screen.physical_height
    for i, a in enumerate(cells):
        for b in cells[i + 1 :]:
            ox = max(0, min(a.right, b.right) - max(a.left, b.left))
            oy = max(0, min(a.bottom, b.bottom) - max(a.top, b.top))
            assert ox * oy == 0
        cx, cy = a.center_phys
        assert a.left < cx < a.right
        assert a.top < cy < a.bottom
        assert a.enclosing_radius_phys > 0.5 * math.hypot(a.width, a.height) - 1e-6


def test_circle_rect_overlap_area_accuracy() -> None:
    r = 100.0
    full_area = math.pi * r * r
    inside = circle_rect_overlap_area(500.0, 500.0, r, 0.0, 0.0, 1000.0, 1000.0, samples=41)
    assert abs(inside - full_area) / full_area < 0.03

    disjoint = circle_rect_overlap_area(150.0, 150.0, 40.0, 300.0, 300.0, 600.0, 600.0)
    assert disjoint == 0.0

    # Circle centered on vertical border covers half area in each side.
    left_half = circle_rect_overlap_area(500.0, 500.0, r, 0.0, 0.0, 500.0, 1000.0, samples=41)
    right_half = circle_rect_overlap_area(500.0, 500.0, r, 500.0, 0.0, 1000.0, 1000.0, samples=41)
    assert abs(left_half - right_half) / full_area < 0.03
    assert abs((left_half + right_half) - full_area) / full_area < 0.03


def test_select_best_grid_cell_picks_highest_area_across_borders() -> None:
    screen = _sample_screen()
    cells = build_grid_cells(screen, 4, 4)  # Each cell is 480x270.

    # Circle fully inside R2C3 (row 1, col 2 => x in [960,1440], y in [270,540]).
    cell, frac = select_best_grid_cell(cells, 1200.0, 405.0, 120.0)
    assert (cell.row, cell.col) == (1, 2)
    assert cell.label == "R2C3"
    assert frac > 0.95

    # Circle straddling border between R2C2 (x<=960) and R2C3 (x>=960), slightly favoring R2C3.
    cell_r, frac_r = select_best_grid_cell(cells, 995.0, 405.0, 140.0)
    assert (cell_r.row, cell_r.col) == (1, 2)
    assert 0.5 < frac_r < 0.85

    # Straddling 4 cells near (480, 270), pushed slightly into bottom-right (R2C2).
    cell_4, frac_4 = select_best_grid_cell(cells, 510.0, 295.0, 140.0)
    assert (cell_4.row, cell_4.col) == (1, 1)
    assert 0.25 < frac_4 < 0.6

    # Top-left corner clips outside screen, still selects R1C1.
    cell_tl, frac_tl = select_best_grid_cell(cells, 20.0, 20.0, 140.0)
    assert (cell_tl.row, cell_tl.col) == (0, 0)
    assert 0.1 < frac_tl < 0.6


def test_grid_settings_roundtrip(tmp_path) -> None:
    path = tmp_path / "settings.json"
    s = AppSettings()
    s.grid = GridSettings(
        enabled=True,
        rows=5,
        cols=5,
        show_grid_lines=False,
        show_cell_labels=True,
        grid_line_opacity=0.35,
        scan_full_cell=False,
    )
    s.save(path)

    loaded = AppSettings.load(path)
    assert loaded.grid.enabled is True
    assert loaded.grid.rows == 5
    assert loaded.grid.cols == 5
    assert loaded.grid.show_grid_lines is False
    assert loaded.grid.show_cell_labels is True
    assert loaded.grid.grid_line_opacity == pytest.approx(0.35)
    assert loaded.grid.scan_full_cell is False


def test_grid_overlay_win32_styles() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    screen = _sample_screen()
    cfg = GridSettings(enabled=True, rows=4, cols=4)
    ov = GridOverlay(cfg, screen)
    try:
        ov.update_state(5, 0.72, circle_phys=(720.0, 405.0, 140.0), is_steering=True)
        app.processEvents()
        assert ov.isVisible()
        if sys.platform == "win32":
            import win32con
            from overlay.virtual_cursor import get_win32_ex_style

            ex_style = get_win32_ex_style(int(ov.winId()))
            required = (
                win32con.WS_EX_LAYERED
                | win32con.WS_EX_TRANSPARENT
                | win32con.WS_EX_TOPMOST
                | win32con.WS_EX_TOOLWINDOW
                | win32con.WS_EX_NOACTIVATE
            )
            assert (ex_style & required) == required
            assert not (ex_style & win32con.WS_EX_APPWINDOW)
    finally:
        ov.hide_overlay()
        ov.deleteLater()
        app.processEvents()
