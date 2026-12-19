"""Screen grid overlay and highest circle-overlap cell selection.

Divides the active display into an R×C grid (default 4×4). Given a gaze circle
``(cx, cy, radius_px)``, selects the cell containing the largest covered area of
that circle, snaps the virtual cursor cleanly to the cell center, and highlights
the winning cell plus its enclosing circle.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from config.settings import GridSettings, ScreenInfo
from overlay.virtual_cursor import apply_win32_overlay_styles

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GridCell:
    index: int
    row: int
    col: int
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(1, self.right - self.left)

    @property
    def height(self) -> int:
        return max(1, self.bottom - self.top)

    @property
    def center_phys(self) -> tuple[float, float]:
        return (0.5 * (self.left + self.right), 0.5 * (self.top + self.bottom))

    @property
    def enclosing_radius_phys(self) -> float:
        return math.hypot(self.width * 0.5, self.height * 0.5)

    @property
    def rect_tuple(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.right, self.bottom)

    @property
    def label(self) -> str:
        return f"R{self.row + 1}C{self.col + 1}"


def build_grid_cells(screen: ScreenInfo, rows: int = 4, cols: int = 4) -> list[GridCell]:
    """Partition ``screen`` physical pixels evenly into ``rows × cols`` cells."""
    r = max(2, min(8, int(rows)))
    c = max(2, min(8, int(cols)))
    w = float(screen.physical_width)
    h = float(screen.physical_height)
    cells: list[GridCell] = []
    idx = 0
    for row in range(r):
        top = int(round(row * h / r))
        bottom = int(round((row + 1) * h / r))
        for col in range(c):
            left = int(round(col * w / c))
            right = int(round((col + 1) * w / c))
            cells.append(GridCell(idx, row, col, left, top, right, bottom))
            idx += 1
    return cells


def circle_rect_overlap_area(
    cx: float,
    cy: float,
    radius: float,
    left: float,
    top: float,
    right: float,
    bottom: float,
    samples: int = 15,
) -> float:
    """Fast vectorized estimate of circle ∩ rectangle area in square pixels."""
    ix1 = max(left, cx - radius)
    ix2 = min(right, cx + radius)
    iy1 = max(top, cy - radius)
    iy2 = min(bottom, cy + radius)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    xs = np.linspace(ix1, ix2, samples, endpoint=False) + (ix2 - ix1) / (2.0 * samples)
    ys = np.linspace(iy1, iy2, samples, endpoint=False) + (iy2 - iy1) / (2.0 * samples)
    dx2 = (xs - cx) ** 2
    dy2 = (ys - cy) ** 2
    inside = (dy2[:, None] + dx2[None, :]) <= (radius * radius)
    box_area = (ix2 - ix1) * (iy2 - iy1)
    return float(np.mean(inside) * box_area)


def select_best_grid_cell(
    cells: list[GridCell],
    cx: float,
    cy: float,
    radius: float,
) -> tuple[GridCell, float]:
    """Return ``(winning_cell, overlap_fraction_of_circle)`` with highest covered area."""
    if not cells:
        raise ValueError("Grid cells list cannot be empty.")
    safe_r = max(12.0, float(radius))
    circle_area = math.pi * safe_r * safe_r
    best_cell = cells[0]
    best_area = -1.0
    best_dist = float("inf")
    for cell in cells:
        area = circle_rect_overlap_area(
            cx,
            cy,
            safe_r,
            float(cell.left),
            float(cell.top),
            float(cell.right),
            float(cell.bottom),
        )
        ccx, ccy = cell.center_phys
        dist = math.hypot(ccx - cx, ccy - cy)
        if area > best_area + 1e-3 or (abs(area - best_area) <= 1e-3 and dist < best_dist):
            best_area = area
            best_cell = cell
            best_dist = dist
    frac = min(1.0, max(0.0, best_area / max(circle_area, 1.0)))
    return best_cell, frac


class GridOverlay(QWidget):
    """Click-through fullscreen R×C grid overlay highlighting the active gaze cell."""

    def __init__(self, settings: GridSettings, screen: ScreenInfo, accent_hex: str = "#D4FF00") -> None:
        super().__init__(None)
        self.settings = settings
        self.screen = screen
        self.accent = QColor(accent_hex)
        self._cells: list[GridCell] = build_grid_cells(screen, settings.rows, settings.cols)
        self._active_index: int = -1
        self._overlap_frac: float = 0.0
        self._circle_phys: tuple[float, float, float] | None = None
        self._is_steering: bool = False

        self.setWindowTitle("EYE68 Grid Overlay")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._sync_geometry()

    def _sync_geometry(self) -> None:
        self.setGeometry(
            self.screen.logical_x,
            self.screen.logical_y,
            self.screen.logical_width,
            self.screen.logical_height,
        )

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        try:
            apply_win32_overlay_styles(int(self.winId()))
        except Exception as exc:
            logger.debug("Grid overlay Win32 style failed: %s", exc)

    def update_config(self, settings: GridSettings, screen: ScreenInfo | None = None) -> None:
        self.settings = settings
        if screen is not None:
            self.screen = screen
            self._sync_geometry()
        self._cells = build_grid_cells(self.screen, settings.rows, settings.cols)
        if not settings.enabled and self.isVisible():
            self.hide()
        self.update()

    @property
    def cells(self) -> list[GridCell]:
        return self._cells

    def update_state(
        self,
        active_index: int,
        overlap_frac: float = 0.0,
        circle_phys: tuple[float, float, float] | None = None,
        is_steering: bool = False,
    ) -> None:
        self._active_index = int(active_index)
        self._overlap_frac = float(overlap_frac)
        self._circle_phys = circle_phys
        self._is_steering = bool(is_steering)
        if self.settings.enabled and not self.isVisible():
            self.show()
        self.update()

    def hide_overlay(self) -> None:
        if self.isVisible():
            self.hide()

    def _phys_to_local(self, px: float, py: float) -> QPointF:
        lx, ly = self.screen.physical_to_logical(px, py)
        return QPointF(lx - self.x(), ly - self.y())

    def paintEvent(self, _event: Any) -> None:
        if not self.settings.enabled:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        line_alpha = int(max(0.05, min(0.8, float(self.settings.grid_line_opacity))) * 255)
        dpr = max(0.5, self.screen.device_pixel_ratio)

        # Subtle grid cell borders & optional cell labels (1..16 / R1C1).
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        for cell in self._cells:
            tl = self._phys_to_local(cell.left, cell.top)
            br = self._phys_to_local(cell.right, cell.bottom)
            rect = QRectF(tl, br)
            is_active = cell.index == self._active_index

            if is_active:
                fill_a = 42 if self._is_steering else 26
                painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), fill_a))
                painter.setPen(QPen(self.accent, 2.8 if self._is_steering else 2.2))
                painter.drawRect(rect.adjusted(1.0, 1.0, -1.0, -1.0))

                # Complete enclosing circle around the selected grid cell.
                cc = self._phys_to_local(*cell.center_phys)
                cr = cell.enclosing_radius_phys / dpr
                painter.setBrush(Qt.BrushStyle.NoBrush)
                cpen = QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 110 if self._is_steering else 70), 1.4, Qt.PenStyle.DashLine)
                painter.setPen(cpen)
                painter.drawEllipse(cc, cr, cr)
            elif self.settings.show_grid_lines:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), line_alpha), 1.0))
                painter.drawRect(rect)

            if self.settings.show_cell_labels:
                pct = f" ({int(round(self._overlap_frac * 100))}%)" if is_active and self._overlap_frac > 0.0 else ""
                tag = f"{cell.label}{pct}"
                tag_col = self.accent if is_active else QColor(200, 210, 220, max(55, line_alpha + 25))
                painter.setPen(tag_col)
                painter.drawText(rect.adjusted(8, 6, -6, -6), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, tag)

        # While actively steering, draw the live gaze overlap circle so user sees which cell covers most area.
        if self._is_steering and self._circle_phys is not None:
            gx, gy, gr = self._circle_phys
            gc = self._phys_to_local(gx, gy)
            gr_l = gr / dpr
            painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 22))
            painter.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 165), 1.6, Qt.PenStyle.DashLine))
            painter.drawEllipse(gc, gr_l, gr_l)
