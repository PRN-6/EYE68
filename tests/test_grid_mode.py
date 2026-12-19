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


def test_select_best_grid_cell_hysteresis_prevents_border_flicker() -> None:
    screen = _sample_screen()
    cells = build_grid_cells(screen, 4, 4)  # Vertical border between col 1 and col 2 at x=960.
    c_left, _ = select_best_grid_cell(cells, 900.0, 405.0, 140.0)
    assert (c_left.row, c_left.col) == (1, 1)

    # Slight wobble just past border (968 px => ~3% overlap edge) keeps c_left!
    c_hold, _ = select_best_grid_cell(
        cells, 968.0, 405.0, 140.0, current_cell=c_left, switch_margin=0.08
    )
    assert (c_hold.row, c_hold.col) == (1, 1)

    # Deliberate look clearly into R2C3 (1010 px) switches immediately!
    c_switch, _ = select_best_grid_cell(
        cells, 1010.0, 405.0, 140.0, current_cell=c_left, switch_margin=0.08
    )
    assert (c_switch.row, c_switch.col) == (1, 2)


def test_virtual_cursor_smooth_glide_interpolates_and_settles() -> None:
    from PySide6.QtWidgets import QApplication
    from config.settings import OverlaySettings
    from overlay.virtual_cursor import VirtualCursorOverlay

    app = QApplication.instance() or QApplication([])
    screen = _sample_screen()
    ov = VirtualCursorOverlay(OverlaySettings(enabled=True), screen)
    try:
        # Place instantly at (240, 135) physical.
        ov.update_cursor_physical(240.0, 135.0, 1.0, smooth_glide=False, now_ts=0.0)
        start_lx, start_ly = ov._logical_pos

        # Smooth glide to (1200, 675) physical over 420 ms using calm smoothstep ease-in-out.
        ov.update_cursor_physical(1200.0, 675.0, 1.0, smooth_glide=True, glide_ms=420.0, now_ts=1.0)
        target_lx, target_ly = ov._glide_to
        assert ov._gliding is True

        # Early glide (t = 0.25 => smoothstep = 0.15625) starts gently instead of whipping across screen.
        ov.tick_animation(1.105)
        early_lx, _ = ov._logical_pos
        assert early_lx == pytest.approx(start_lx + (target_lx - start_lx) * 0.15625, abs=1.0)

        # Mid-glide (t = 0.5 => smoothstep = 0.5) is exactly halfway.
        ov.tick_animation(1.21)
        mid_lx, mid_ly = ov._logical_pos
        assert mid_lx == pytest.approx(0.5 * (start_lx + target_lx), abs=1.0)
        assert mid_ly == pytest.approx(0.5 * (start_ly + target_ly), abs=1.0)

        # Settled at t >= 1.0 lands on exact cell center with zero drift.
        ov.tick_animation(1.45)
        assert ov._gliding is False
        assert ov._logical_pos == pytest.approx((target_lx, target_ly), abs=1e-6)
    finally:
        ov.hide()
        ov.deleteLater()
        app.processEvents()


def test_select_grid_cell_calibrated_snaps_inward_corner_to_true_cell() -> None:
    import numpy as np
    from overlay.grid_overlay import CalibrationAnchor, select_grid_cell_calibrated

    screen = _sample_screen()
    cells = build_grid_cells(screen, 4, 4)

    class _DummyModel:
        feature_names = ("f0", "f1")

        @staticmethod
        def _build_design(X: np.ndarray) -> np.ndarray:
            return X

    anchors = [
        CalibrationAnchor(0, 0.06, 0.06, 480.0, np.array([-2.0, -2.0]), 0.30, 0.25),  # R1C1 corner
        CalibrationAnchor(1, 0.35, 0.35, 65.0, np.array([0.0, 0.0]), 0.35, 0.35),     # R2C2 inner
        CalibrationAnchor(2, 0.94, 0.94, 300.0, np.array([2.0, 2.0]), 0.78, 0.85),    # R4C4 corner
    ]

    # Suppose raw prediction pulled inward into R2C2 (540, 290), BUT live eye features
    # closely match the calibrated R1C1 corner anchor [-1.95, -2.02]!
    cell, score, eff_r = select_grid_cell_calibrated(
        cells,
        screen,
        540.0,
        290.0,
        140.0,
        feature_vector=np.array([-1.95, -2.02]),
        model=_DummyModel(),
        anchors=anchors,
        anchor_sigma=1.2,
        cv_mean_px=155.0,
        use_calibration_match=True,
    )
    assert (cell.row, cell.col) == (0, 0)
    assert cell.label == "R1C1"
    assert eff_r >= 135.0
    assert 0.3 < score <= 1.0

    # Disabling calibration matching falls back cleanly to pure circle overlap (R2C2).
    cell_raw, _, _ = select_grid_cell_calibrated(
        cells,
        screen,
        540.0,
        290.0,
        140.0,
        feature_vector=np.array([-1.95, -2.02]),
        model=_DummyModel(),
        anchors=anchors,
        anchor_sigma=1.2,
        cv_mean_px=0.0,
        use_calibration_match=False,
    )
    assert (cell_raw.row, cell_raw.col) == (1, 1)


def test_build_calibration_anchors_infers_existing_rbf_profile() -> None:
    import numpy as np
    from calibration.calibrator import CalibrationProfile
    from calibration.regression import FittedGazeModel, ModelMetrics

    screen = _sample_screen()
    pts = [(0.1, 0.1), (0.9, 0.1), (0.1, 0.9), (0.9, 0.9)]
    x_rows, targets = [], []
    for tid, (u, v) in enumerate(pts):
        cx, cy = (u - 0.5) * 4.0, (v - 0.5) * 4.0
        for _ in range(3):
            x_rows.append([cx, cy])
        targets.append({"target_id": tid, "u": u, "v": v, "cv_error_px": 95.0, "samples": 3})
    x_fit = np.asarray(x_rows, dtype=np.float64)
    a_sq = np.sum(x_fit * x_fit, axis=1, keepdims=True)
    K = np.exp(-0.25 * np.maximum(a_sq + a_sq.T - 2.0 * (x_fit @ x_fit.T), 0.0))
    tu = np.repeat([p[0] for p in pts], 3)
    tv = np.repeat([p[1] for p in pts], 3)
    coef_x = np.linalg.lstsq(K + 1e-4 * np.eye(len(x_fit)), tu - 0.5, rcond=None)[0]
    coef_y = np.linalg.lstsq(K + 1e-4 * np.eye(len(x_fit)), tv - 0.5, rcond=None)[0]
    model = FittedGazeModel(
        model_name="rbf_kernel_ridge",
        display_name="RBF",
        feature_names=("f0", "f1"),
        core_indices=(0, 1),
        pose_indices=(),
        poly_degree=1,
        raw_mean=np.zeros(2),
        raw_scale=np.ones(2),
        raw_active_mask=np.ones(2),
        design_mean=np.zeros(2),
        design_scale=np.ones(2),
        coef_x=coef_x,
        intercept_x=0.5,
        coef_y=coef_y,
        intercept_y=0.5,
        kernel_type="rbf",
        gamma=0.25,
        x_fit=x_fit,
    )
    prof = CalibrationProfile(
        name="t",
        created_at="",
        backend_name="dummy",
        grid_points=4,
        total_samples=12,
        rejected_samples={},
        screen=screen,
        model=model,
        model_comparison=[
            ModelMetrics("rbf_kernel_ridge", "RBF", 0.05, 20.0, 20.0, 40.0, 25.0, 95.0, 90.0, 150.0, 100.0, 10.0)
        ],
        per_target_errors=targets,
    )
    from overlay.grid_overlay import build_calibration_anchors

    anchors, sigma_d, cv_mean = build_calibration_anchors(prof)
    assert len(anchors) == 4
    assert cv_mean == pytest.approx(95.0)
    assert 0.85 <= sigma_d <= 2.4


def test_strict_grid_cell_ownership_excludes_neighbor_elements() -> None:
    from interaction.element_detector import _dedupe_and_sort

    # Grid cell R2C2: [480, 270, 960, 540]
    cl, ct, cr, cb = 480, 270, 960, 540
    in_cell = lambda l, t, r, b: cl <= 0.5 * (l + r) < cr and ct <= 0.5 * (t + b) < cb
    raw = [
        ("Inside Left", "Button", 500, 300, 620, 325),      # center (560, 312) -> IN
        ("Inside Right", "Button", 800, 300, 950, 325),     # center (875, 312) -> IN
        ("Border Straddle Right", "Button", 940, 350, 1120, 375),  # center (1030, 362) -> OUT (belongs to R2C3!)
        ("Border Straddle Bottom", "Button", 600, 530, 740, 575),  # center (670, 552) -> OUT (belongs to R3C2!)
        ("Border Straddle In", "Button", 900, 400, 1000, 425),     # center (950, 412) -> IN
    ]
    elems = _dedupe_and_sort(raw, cx=720.0, cy=405.0, max_elements=60, region_filter=in_cell)
    assert [e.name for e in elems] == ["Inside Left", "Inside Right", "Border Straddle In"]
    assert [e.element_id for e in elems] == [1, 2, 3]


def test_show_circle_toggle_hides_circles_and_roundtrips(tmp_path) -> None:
    from PySide6.QtWidgets import QApplication
    from overlay.discovery_overlay import DiscoveryRingOverlay

    app = QApplication.instance() or QApplication([])
    screen = _sample_screen()
    g = GridOverlay(GridSettings(enabled=True, rows=4, cols=4), screen)
    d = DiscoveryRingOverlay(screen)
    try:
        assert g._show_circle is True and d._show_circle is True
        g.set_show_circle(False)
        d.set_show_circle(False)
        assert g._show_circle is False and d._show_circle is False
        # Both widgets still paint cleanly without raising when circle outline is hidden.
        g.update_state(0, 0.5, circle_phys=(240.0, 135.0, 140.0), is_steering=True)
        d.update_state((240.0, 135.0), 140.0, [], -1, scanning=True)
        from PySide6.QtGui import QImage

        img_g = QImage(320, 200, QImage.Format.Format_ARGB32)
        img_d = QImage(320, 200, QImage.Format.Format_ARGB32)
        g.render(img_g)
        d.render(img_d)
    finally:
        g.hide_overlay()
        d.clear()
        g.deleteLater()
        d.deleteLater()
        app.processEvents()

    path = tmp_path / "settings.json"
    s = AppSettings()
    s.interaction.show_circle = False
    s.grid.show_grid_overlay = False
    s.save(path)
    loaded = AppSettings.load(path)
    assert loaded.interaction.show_circle is False
    assert loaded.grid.show_grid_overlay is False

    # Fresh default settings start in invisible grid mode (grid ON, overlay & circle hidden).
    fresh = AppSettings()
    assert fresh.grid.enabled is True
    assert fresh.grid.show_grid_overlay is False
    assert fresh.interaction.show_circle is False


def test_grid_visibility_toggle_hides_overlay_without_disabling_cells() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    screen = _sample_screen()
    cfg = GridSettings(enabled=True, rows=4, cols=4, show_grid_overlay=False)
    ov = GridOverlay(cfg, screen)
    try:
        assert len(ov.cells) == 16  # Grid targeting math still active!
        ov.update_state(5, 0.72, circle_phys=(720.0, 405.0, 140.0), is_steering=True)
        app.processEvents()
        assert not ov.isVisible()  # Overlay stays completely invisible!
    finally:
        ov.hide_overlay()
        ov.deleteLater()
        app.processEvents()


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
        switch_margin=0.18,
        cell_switch_dwell_ms=280.0,
        cursor_glide_ms=480.0,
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
    assert loaded.grid.switch_margin == pytest.approx(0.18)
    assert loaded.grid.cell_switch_dwell_ms == pytest.approx(280.0)
    assert loaded.grid.cursor_glide_ms == pytest.approx(480.0)


def test_grid_overlay_win32_styles() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    screen = _sample_screen()
    cfg = GridSettings(enabled=True, rows=4, cols=4, show_grid_overlay=True)
    ov = GridOverlay(cfg, screen)
    try:
        ov.update_state(5, 0.72, circle_phys=(720.0, 405.0, 140.0), is_steering=True)
        app.processEvents()
        assert ov.isVisible()
        if sys.platform == "win32" and app.platformName() == "windows":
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
