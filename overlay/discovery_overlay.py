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

    def clear(self) -> None:
        self._visible_state = False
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
    ) -> None:
        self._visible_state = True
        self._center_phys = center_phys
        self._radius_phys = float(radius_phys)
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
        l, t, ri, b = cx - r, cy - r, cx + r, cy + r
        for e in self._elements:
            l = min(l, e.left - 18.0)
            t = min(t, e.top - 30.0)
            ri = max(ri, e.right + 18.0)
            b = max(b, e.bottom + 24.0)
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

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        now = time.perf_counter()

        # Draw outer discovery circle around the locked gaze anchor.
        center = self._phys_to_local(self._center_phys[0], self._center_phys[1])
        r_log = self._radius_phys / max(0.5, self.screen.device_pixel_ratio)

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
            pen = QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 105), 1.6, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 8))
            painter.drawEllipse(center, r_log, r_log)

        # Draw detected UI elements inside the ring.
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        for idx, elem in enumerate(self._elements):
            tl = self._phys_to_local(elem.left, elem.top)
            br = self._phys_to_local(elem.right, elem.bottom)
            rect = QRectF(tl, br)
            is_sel = idx == self._selected_index
            if is_sel:
                painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 38))
                painter.setPen(QPen(self.accent, 2.4))
                painter.drawRoundedRect(rect, 5.0, 5.0)

                # Compact floating label above selected element.
                lbl = f"{elem.element_id}: {elem.label}"
                lw = max(84.0, min(220.0, len(lbl) * 6.4 + 14.0))
                ly = max(2.0, rect.top() - 22.0)
                lx = max(2.0, min(rect.left(), self.width() - lw - 2.0))
                pill = QRectF(lx, ly, lw, 19.0)
                painter.setBrush(QColor(16, 18, 22, 220))
                painter.setPen(QPen(self.accent, 1.0))
                painter.drawRoundedRect(pill, 4.0, 4.0)
                painter.setPen(self.accent)
                painter.drawText(pill.adjusted(5, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, lbl)
            else:
                painter.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 12))
                painter.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 115), 1.3))
                painter.drawRoundedRect(rect, 4.0, 4.0)

                badge = QRectF(rect.left() - 6.0, rect.top() - 6.0, 15.0, 15.0)
                painter.setBrush(QColor(16, 18, 22, 210))
                painter.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 180), 1.0))
                painter.drawEllipse(badge)
                painter.setPen(self.accent)
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(elem.element_id))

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
