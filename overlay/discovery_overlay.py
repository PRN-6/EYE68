"""Click-through outer discovery ring, detected element boxes, and click ripple overlay."""

from __future__ import annotations

import logging
import math
import time
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from config.settings import ScreenInfo
from interaction.element_detector import DetectedElement
from overlay.virtual_cursor import apply_win32_overlay_styles

logger = logging.getLogger(__name__)


class DiscoveryRingOverlay(QWidget):
    """Shows the outer scan ring around the locked cursor and highlights UI elements inside it."""

    def __init__(self, screen: ScreenInfo, accent_hex: str = "#D4FF00") -> None:
        super().__init__(None)
        self.screen = screen
        self.accent = QColor(accent_hex)
        self._center_phys: tuple[float, float] = (
            screen.physical_width * 0.5,
            screen.physical_height * 0.5,
        )
        self._radius_phys: float = 140.0
        self._clip_rect_phys: tuple[int, int, int, int] | None = None
        self._show_circle: bool = True
        self._elements: list[DetectedElement] = []
        self._selected_index: int = -1
        self._scanning: bool = False
        self._visible_state: bool = False
        self._ripple_start_ts: float = 0.0
        self._ripple_pos_phys: tuple[float, float] = self._center_phys
        self._ripple_double: bool = False

        self.setWindowTitle("EYE68 Discovery Ring")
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

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        try:
            apply_win32_overlay_styles(int(self.winId()))
        except Exception as exc:
            logger.debug("Discovery ring Win32 style failed: %s", exc)

    def set_screen(self, screen: ScreenInfo) -> None:
        self.screen = screen
        if self._visible_state:
            self._update_geometry()
            self.update()

    def set_show_circle(self, visible: bool) -> None:
        self._show_circle = bool(visible)
        if self.isVisible():
            self.update()

    def clear(self) -> None:
        self._visible_state = False
        self._clip_rect_phys = None
        self._elements = []
        self._selected_index = -1
        self._scanning = False
        if self.isVisible():
            self.hide()

    def update_state(
        self,
        center_phys: tuple[float, float],
        radius_phys: float,
        elements: list[DetectedElement],
        selected_index: int,
        scanning: bool,
        *,
        clip_rect_phys: tuple[int, int, int, int] | None = None,
    ) -> None:
        self._visible_state = True
        self._center_phys = center_phys
        self._radius_phys = float(radius_phys)
        self._clip_rect_phys = clip_rect_phys
        self._elements = list(elements)
        self._selected_index = int(selected_index)
        self._scanning = bool(scanning)
        self._update_geometry()
        if not self.isVisible():
            self.show()
        self.update()

    def trigger_ripple(self, phys_x: float, phys_y: float, double: bool = False) -> None:
        self._ripple_start_ts = time.perf_counter()
        self._ripple_pos_phys = (float(phys_x), float(phys_y))
        self._ripple_double = bool(double)
        self._update_geometry()
        if not self.isVisible():
            self.show()
        self.update()

    def _compute_bounds_phys(self) -> tuple[float, float, float, float]:
        cx, cy = self._center_phys
        r = self._radius_phys + 28.0
        # Extra horizontal/bottom/top room guarantees badges and the bottom pill never clip.
        l, t, ri, b = cx - max(r, 175.0) - 8.0, cy - r - 8.0, cx + max(r, 175.0) + 8.0, cy + r + 40.0
        for e in self._elements:
            l = min(l, e.left - 24.0)
            t = min(t, e.top - 24.0)
            ri = max(ri, e.right + 22.0)
            b = max(b, e.bottom + 36.0)
        return l, t, ri, b

    def _update_geometry(self) -> None:
        l, t, ri, b = self._compute_bounds_phys()
        lx1, ly1 = self.screen.physical_to_logical(l, t)
        lx2, ly2 = self.screen.physical_to_logical(ri, b)
        x = int(math.floor(lx1))
        y = int(math.floor(ly1))
        w = max(64, int(math.ceil(lx2 - lx1)))
        h = max(64, int(math.ceil(ly2 - ly1)))
        self.setGeometry(x, y, w, h)

    def _phys_to_local(self, px: float, py: float) -> QPointF:
        lx, ly = self.screen.physical_to_logical(px, py)
        return QPointF(lx - self.x(), ly - self.y())

    def _place_badge(
        self,
        elem_rect: QRectF,
        element_id: int,
        placed: list[QRectF],
        *,
        selected: bool = False,
    ) -> QRectF:
        digits = len(str(max(0, int(element_id))))
        bw = (16.0 if digits == 1 else (21.0 if digits == 2 else 26.0)) + (2.0 if selected else 0.0)
        bh = 15.0 + (2.0 if selected else 0.0)
        max_x = max(1.0, float(self.width()) - bw - 1.0)
        max_y = max(1.0, float(self.height()) - bh - 1.0)
        candidates = (
            (elem_rect.left() - 5.0, elem_rect.top() - bh * 0.55),
            (elem_rect.left() + 1.0, elem_rect.top() + 1.0),
            (elem_rect.left() - bw - 1.0, elem_rect.center().y() - bh * 0.5),
            (elem_rect.right() - bw + 4.0, elem_rect.top() - bh * 0.55),
            (elem_rect.left() - 5.0, elem_rect.bottom() - bh + 5.0),
            (elem_rect.left() + bw * 0.8, elem_rect.top() - bh * 0.55),
            (elem_rect.center().x() - bw * 0.5, elem_rect.top() - bh - 1.0),
        )
        first_clamped: QRectF | None = None
        for cx, cy in candidates:
            bx = max(1.0, min(cx, max_x))
            by = max(1.0, min(cy, max_y))
            rect = QRectF(bx, by, bw, bh)
            if first_clamped is None:
                first_clamped = rect
            if not any(rect.intersects(other.adjusted(-1.0, -1.0, 1.0, 1.0)) for other in placed):
                placed.append(rect)
                return rect
        assert first_clamped is not None
        placed.append(first_clamped)
        return first_clamped

    def _draw_badge(
        self,
        painter: QPainter,
        badge: QRectF,
        element_id: int,
        *,
        selected: bool,
        has_selection: bool,
    ) -> None:
        rad = min(badge.width(), badge.height()) * 0.5
        if selected:
            painter.setBrush(self.accent)
            painter.setPen(QPen(QColor(14, 16, 20), 1.4))
            painter.drawRoundedRect(badge, rad, rad)
            painter.setPen(QColor(14, 16, 20))
        else:
            painter.setBrush(QColor(16, 18, 22, 205 if has_selection else 235))
            painter.setPen(
                QPen(
                    QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 135 if has_selection else 225),
                    1.1,
                )
            )
            painter.drawRoundedRect(badge, rad, rad)
            painter.setPen(
                QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 195 if has_selection else 255)
            )
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(element_id))

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        now = time.perf_counter()

        # Draw outer discovery circle around the locked gaze anchor.
        center = self._phys_to_local(self._center_phys[0], self._center_phys[1])
        r_log = self._radius_phys / max(0.5, self.screen.device_pixel_ratio)

        if self._show_circle:
            if self._scanning:
                pen = QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 145), 2.0, Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 14))
                painter.drawEllipse(center, r_log, r_log)
                # Rotating radar arc.
                sweep_start = int((-now * 320.0) * 16.0)
                arc_rect = QRectF(center.x() - r_log, center.y() - r_log, r_log * 2.0, r_log * 2.0)
                painter.setPen(QPen(self.accent, 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawArc(arc_rect, sweep_start, 75 * 16)
            elif self._visible_state:
                pen = QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 115), 1.6, Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 8))
                painter.drawEllipse(center, r_log, r_log)

        # Draw detected UI element boxes first, then non-overlapping number badges on top,
        # and finally the active selected element LAST so nothing overlaps or obscures it.
        has_sel = 0 <= self._selected_index < len(self._elements)
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        local_rects: list[QRectF] = [
            QRectF(self._phys_to_local(e.left, e.top), self._phys_to_local(e.right, e.bottom))
            for e in self._elements
        ]
        placed_badges: list[QRectF] = []

        # Pass 1: unselected boxes.
        for idx, elem in enumerate(self._elements):
            if idx == self._selected_index:
                continue
            rect = local_rects[idx]
            border_a = 80 if has_sel else 145
            fill_a = 7 if has_sel else 16
            painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), fill_a))
            painter.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), border_a), 1.2))
            painter.drawRoundedRect(rect, 4.0, 4.0)

        # Reserve selected badge position first so unselected numbers never cover it.
        sel_badge: QRectF | None = None
        if has_sel:
            sel_elem = self._elements[self._selected_index]
            sel_badge = self._place_badge(
                local_rects[self._selected_index],
                sel_elem.element_id,
                placed_badges,
                selected=True,
            )

        # Pass 2: unselected numbered badges (collision-avoided).
        for idx, elem in enumerate(self._elements):
            if idx == self._selected_index:
                continue
            badge = self._place_badge(local_rects[idx], elem.element_id, placed_badges, selected=False)
            self._draw_badge(painter, badge, elem.element_id, selected=False, has_selection=has_sel)

        # Pass 3: active highlighted element + filled badge cleanly on top.
        if has_sel and sel_badge is not None:
            elem = self._elements[self._selected_index]
            rect = local_rects[self._selected_index]
            # Soft dark outer frame for crisp contrast over bright or busy UI.
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(0, 0, 0, 155), 5.0))
            painter.drawRoundedRect(rect, 6.0, 6.0)
            # Bright electric #D4FF00 highlight fill + border.
            painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 58))
            painter.setPen(QPen(self.accent, 3.0))
            painter.drawRoundedRect(rect, 6.0, 6.0)
            self._draw_badge(painter, sel_badge, elem.element_id, selected=True, has_selection=True)

            # Place compact status pill snugly BELOW the active grid cell (or ring) so it never covers items!
            pill_base_y = (
                self._phys_to_local(self._clip_rect_phys[0], self._clip_rect_phys[3]).y() + 6.0
                if self._clip_rect_phys is not None
                else center.y() + r_log + 6.0
            )
            short_name = (elem.name or elem.control_type).strip()
            if len(short_name) > 26:
                short_name = short_name[:25] + "…"
            lbl = f"{elem.element_id}/{len(self._elements)} • {short_name}  |  idx-pinch/1-finger=click  2-finger=double"
            lw = max(170.0, min(self.width() - 8.0, len(lbl) * 5.9 + 18.0))
            lx = max(2.0, min(center.x() - lw * 0.5, self.width() - lw - 2.0))
            ly = max(2.0, min(self.height() - 24.0, pill_base_y))
            pill = QRectF(lx, ly, lw, 20.0)
            painter.setBrush(QColor(16, 18, 22, 238))
            painter.setPen(QPen(self.accent, 1.3))
            painter.drawRoundedRect(pill, 5.0, 5.0)
            painter.setPen(self.accent)
            painter.drawText(pill.adjusted(6, 0, -5, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignCenter, lbl)
        elif self._visible_state and not self._scanning and self._elements:
            pill_base_y = (
                self._phys_to_local(self._clip_rect_phys[0], self._clip_rect_phys[3]).y() + 6.0
                if self._clip_rect_phys is not None
                else center.y() + r_log + 6.0
            )
            hint = f"{len(self._elements)} items numbered • Pinch thumb+index+middle to cycle"
            hw = max(215.0, min(self.width() - 8.0, len(hint) * 6.0 + 18.0))
            hx = max(2.0, min(center.x() - hw * 0.5, self.width() - hw - 2.0))
            hy = max(2.0, min(self.height() - 24.0, pill_base_y))
            hpill = QRectF(hx, hy, hw, 20.0)
            painter.setBrush(QColor(16, 18, 22, 220))
            painter.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 170), 1.0))
            painter.drawRoundedRect(hpill, 5.0, 5.0)
            painter.setPen(self.accent)
            painter.drawText(hpill, Qt.AlignmentFlag.AlignCenter, hint)

        # Expanding click ripple feedback.
        ripple_age = now - self._ripple_start_ts
        if 0.0 <= ripple_age <= 0.45:
            p = ripple_age / 0.45
            rp = self._phys_to_local(self._ripple_pos_phys[0], self._ripple_pos_phys[1])
            alpha = int((1.0 - p) * 230)
            col = QColor(self.accent)
            col.setAlpha(alpha)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(col, 3.0 * (1.0 - 0.5 * p)))
            rr = 10.0 + p * 46.0
            painter.drawEllipse(rp, rr, rr)
            if self._ripple_double:
                rr2 = max(2.0, rr - 14.0)
                painter.drawEllipse(rp, rr2, rr2)
