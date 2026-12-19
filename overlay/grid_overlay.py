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
    *,
    current_cell: GridCell | None = None,
    switch_margin: float = 0.0,
) -> tuple[GridCell, float]:
    """Return ``(winning_cell, overlap_fraction_of_circle)`` with highest covered area.

    When ``current_cell`` and ``switch_margin`` (> 0) are supplied, requires a competing
    cell to exceed the current cell's overlap fraction by ``switch_margin`` before switching,
    preventing rapid border flicker while keeping deliberate moves immediate.
    """
    if not cells:
        raise ValueError("Grid cells list cannot be empty.")
    safe_r = max(12.0, float(radius))
    circle_area = math.pi * safe_r * safe_r
    best_cell = cells[0]
    best_area = -1.0
    best_dist = float("inf")
    cur_area = -1.0
    cur_match: GridCell | None = None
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
        if current_cell is not None and cell.index == current_cell.index:
            cur_area = area
            cur_match = cell
        ccx, ccy = cell.center_phys
        dist = math.hypot(ccx - cx, ccy - cy)
        if area > best_area + 1e-3 or (abs(area - best_area) <= 1e-3 and dist < best_dist):
            best_area = area
            best_cell = cell
            best_dist = dist

    best_frac = min(1.0, max(0.0, best_area / max(circle_area, 1.0)))
    if cur_match is not None and cur_match.index != best_cell.index and switch_margin > 0.0:
        cur_frac = min(1.0, max(0.0, cur_area / max(circle_area, 1.0)))
        if cur_frac > 0.05 and (best_frac - cur_frac) < float(switch_margin):
            return cur_match, cur_frac
    return best_cell, best_frac


@dataclass(frozen=True)
class CalibrationAnchor:
    """Compact design-space prototype for one calibrated screen target."""

    target_id: int
    u: float
    v: float
    cv_error_px: float
    centroid_design: np.ndarray
    pred_u: float
    pred_v: float


def _median_anchor_sigma(anchors: list[CalibrationAnchor]) -> float:
    if len(anchors) < 2:
        return 1.3
    mat = np.vstack([a.centroid_design for a in anchors])
    a_sq = np.sum(mat * mat, axis=1, keepdims=True)
    d2 = np.maximum(a_sq + a_sq.T - 2.0 * (mat @ mat.T), 0.0)
    np.fill_diagonal(d2, np.inf)
    nn = np.sqrt(np.min(d2, axis=1))
    med = float(np.median(nn))
    return float(min(2.4, max(0.85, med * 0.65)))


def build_calibration_anchors(profile: Any | None) -> tuple[list[CalibrationAnchor], float, float]:
    """Extract ``(anchors, sigma_d, cv_mean_px)`` from a ``CalibrationProfile``.

    Uses explicit ``profile.calibration_anchors`` when present, and cleanly infers
    exact per-target centroids from ``model.x_fit`` on already-saved RBF profiles
    (verifying each block's predicted mean stays close to its target position).
    """
    if profile is None:
        return [], 1.3, 0.0
    cv_mean = float(profile.winner_metrics.cv_mean_px) if profile.model_comparison else 0.0
    anchors: list[CalibrationAnchor] = []
    raw_anchors = getattr(profile, "calibration_anchors", None) or []
    for item in raw_anchors:
        vec = item.get("centroid_design")
        if not vec:
            continue
        anchors.append(
            CalibrationAnchor(
                target_id=int(item["target_id"]),
                u=float(item["u"]),
                v=float(item["v"]),
                cv_error_px=float(item.get("cv_error_px", cv_mean)),
                centroid_design=np.asarray(vec, dtype=np.float64),
                pred_u=float(item.get("pred_u", item["u"])),
                pred_v=float(item.get("pred_v", item["v"])),
            )
        )
    if anchors:
        return anchors, _median_anchor_sigma(anchors), cv_mean

    # Backward-compatible inference for existing saved RBF profiles with x_fit + per_target_errors.
    model = getattr(profile, "model", None)
    targets = list(getattr(profile, "per_target_errors", None) or [])
    x_fit = getattr(model, "x_fit", None) if model is not None else None
    if (
        model is not None
        and targets
        and x_fit is not None
        and getattr(model, "kernel_type", "") == "rbf"
        and getattr(model, "gamma", None) is not None
        and sum(int(t.get("samples", 0)) for t in targets) == len(x_fit)
    ):
        a_sq = np.sum(x_fit * x_fit, axis=1, keepdims=True)
        d2 = np.maximum(a_sq + a_sq.T - 2.0 * (x_fit @ x_fit.T), 0.0)
        K = np.exp(-float(model.gamma) * d2)
        ux = (K @ model.coef_x + model.intercept_x - 0.5) * model.drift_scale_x + 0.5 + model.drift_offset_x
        uy = (K @ model.coef_y + model.intercept_y - 0.5) * model.drift_scale_y + 0.5 + model.drift_offset_y
        cum = 0
        inferred: list[CalibrationAnchor] = []
        aligned = True
        for t in targets:
            n = int(t.get("samples", 0))
            if n <= 0:
                continue
            pu = float(np.mean(ux[cum : cum + n]))
            pv = float(np.mean(uy[cum : cum + n]))
            tu, tv = float(t["u"]), float(t["v"])
            if math.hypot(pu - tu, pv - tv) > 0.15:
                aligned = False
                break
            inferred.append(
                CalibrationAnchor(
                    target_id=int(t["target_id"]),
                    u=tu,
                    v=tv,
                    cv_error_px=float(t.get("cv_error_px", cv_mean)),
                    centroid_design=np.mean(x_fit[cum : cum + n], axis=0).astype(np.float64),
                    pred_u=pu,
                    pred_v=pv,
                )
            )
            cum += n
        if aligned and len(inferred) >= 4:
            return inferred, _median_anchor_sigma(inferred), cv_mean

    return [], 1.3, cv_mean


def _cell_index_for_norm(cells: list[GridCell], screen: ScreenInfo, u: float, v: float) -> int:
    px, py = screen.norm_to_physical(u, v)
    px = min(max(px, 0.0), float(screen.physical_width - 1))
    py = min(max(py, 0.0), float(screen.physical_height - 1))
    for c in cells:
        if c.left <= px < c.right and c.top <= py < c.bottom:
            return c.index
    return cells[-1].index


def select_grid_cell_calibrated(
    cells: list[GridCell],
    screen: ScreenInfo,
    cx: float,
    cy: float,
    radius: float,
    *,
    feature_vector: np.ndarray | None = None,
    model: Any | None = None,
    anchors: list[CalibrationAnchor] | None = None,
    anchor_sigma: float = 1.3,
    cv_mean_px: float = 0.0,
    current_cell: GridCell | None = None,
    switch_margin: float = 0.14,
    use_calibration_match: bool = True,
) -> tuple[GridCell, float, float]:
    """Select the winning grid cell using calibration target similarity + accuracy-weighted overlap.

    Returns ``(winning_cell, score_fraction, effective_radius_px)``.
    Falls back cleanly to pure circle overlap when uncalibrated or disabled.
    """
    if not cells:
        raise ValueError("Grid cells list cannot be empty.")
    eff_r = max(12.0, float(radius))
    if cv_mean_px > 0.0:
        eff_r = float(min(240.0, max(95.0, max(eff_r * 0.9, cv_mean_px * 0.90))))

    circle_area = math.pi * eff_r * eff_r
    overlap_fracs = [
        min(
            1.0,
            max(
                0.0,
                circle_rect_overlap_area(
                    cx, cy, eff_r, float(c.left), float(c.top), float(c.right), float(c.bottom)
                )
                / max(circle_area, 1.0),
            ),
        )
        for c in cells
    ]

    scores = list(overlap_fracs)
    if (
        use_calibration_match
        and anchors
        and model is not None
        and feature_vector is not None
        and len(feature_vector) == len(model.feature_names)
    ):
        try:
            d_live = model._build_design(np.asarray(feature_vector, dtype=np.float64).reshape(1, -1))[0]
            mat = np.vstack([a.centroid_design for a in anchors])
            if mat.shape[1] == d_live.shape[0] and np.all(np.isfinite(d_live)):
                d2 = np.sum((mat - d_live[None, :]) ** 2, axis=1)
                # Slightly broaden Gaussian sigma on high-error corner anchors so inward-pulled
                # corner looks still register strongly on their true calibration target.
                base_s = max(0.75, float(anchor_sigma))
                sigmas = np.array(
                    [base_s * (1.0 + 0.18 * min(1.5, a.cv_error_px / 220.0)) for a in anchors],
                    dtype=np.float64,
                )
                weights = np.exp(-d2 / (2.0 * sigmas * sigmas))
                w_sum = float(np.sum(weights))
                if w_sum > 1e-9:
                    probs = weights / w_sum
                    cell_probs = np.zeros(len(cells), dtype=np.float64)
                    for idx_a, anchor in enumerate(anchors):
                        c_idx = _cell_index_for_norm(cells, screen, anchor.u, anchor.v)
                        cell_probs[c_idx] += probs[idx_a]
                    match_conf = float(np.max(weights))
                    alpha = 0.65 * min(1.0, max(0.30, match_conf * 1.15))
                    scores = [
                        (1.0 - alpha) * overlap_fracs[i] + alpha * float(cell_probs[i])
                        for i in range(len(cells))
                    ]
        except Exception as exc:
            logger.debug("Calibration anchor matching fell back to overlap: %s", exc)

    best_idx = 0
    best_score = -1.0
    best_dist = float("inf")
    cur_idx = -1
    for i, cell in enumerate(cells):
        if current_cell is not None and cell.index == current_cell.index:
            cur_idx = i
        ccx, ccy = cell.center_phys
        dist = math.hypot(ccx - cx, ccy - cy)
        sc = scores[i]
        if sc > best_score + 1e-4 or (abs(sc - best_score) <= 1e-4 and dist < best_dist):
            best_score = sc
            best_idx = i
            best_dist = dist

    if cur_idx >= 0 and cur_idx != best_idx and switch_margin > 0.0:
        cur_score = scores[cur_idx]
        if cur_score > 0.05 and (best_score - cur_score) < float(switch_margin):
            return cells[cur_idx], float(min(1.0, max(0.0, cur_score))), eff_r
    return cells[best_idx], float(min(1.0, max(0.0, best_score))), eff_r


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
        self._show_circle: bool = True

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
        if (not settings.enabled or not settings.show_grid_overlay) and self.isVisible():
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
        if not self.settings.enabled or not self.settings.show_grid_overlay:
            if self.isVisible():
                self.hide()
            return
        if not self.isVisible():
            self.show()
        self.update()

    def set_show_circle(self, visible: bool) -> None:
        self._show_circle = bool(visible)
        if self.isVisible():
            self.update()

    def hide_overlay(self) -> None:
        if self.isVisible():
            self.hide()

    def _phys_to_local(self, px: float, py: float) -> QPointF:
        lx, ly = self.screen.physical_to_logical(px, py)
        return QPointF(lx - self.x(), ly - self.y())

    def paintEvent(self, _event: Any) -> None:
        if not self.settings.enabled or not self.settings.show_grid_overlay:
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
                fill_a = 24 if self._is_steering else 14
                painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), fill_a))
                painter.setPen(QPen(self.accent, 2.8 if self._is_steering else 2.2))
                painter.drawRect(rect.adjusted(1.0, 1.0, -1.0, -1.0))

                if self._show_circle:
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
        if self._show_circle and self._is_steering and self._circle_phys is not None:
            gx, gy, gr = self._circle_phys
            gc = self._phys_to_local(gx, gy)
            gr_l = gr / dpr
            painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 22))
            painter.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 165), 1.6, Qt.PenStyle.DashLine))
            painter.drawEllipse(gc, gr_l, gr_l)
