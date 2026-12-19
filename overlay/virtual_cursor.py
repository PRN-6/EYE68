"""Independent, transparent, click-through PySide6 virtual cursor overlay.

Renders EYE68's own acid-lime (#D4FF00) circular outline, small center dot, and
subtle radial glow in a compact floating layered window. Never moves, hides,
replaces, or injects events into the real Windows mouse cursor.
"""

from __future__ import annotations

import logging
import math
import sys
import time
from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from config.settings import OverlaySettings, ScreenInfo

logger = logging.getLogger(__name__)


def _win32_required_ex_styles() -> int:
    if sys.platform != "win32":
        return 0
    import win32con

    return (
        win32con.WS_EX_LAYERED
        | win32con.WS_EX_TRANSPARENT
        | win32con.WS_EX_TOPMOST
        | win32con.WS_EX_TOOLWINDOW
        | win32con.WS_EX_NOACTIVATE
    )


def get_win32_ex_style(hwnd: int) -> int:
    """Read current Win32 extended window style flags for ``hwnd``."""
    if sys.platform != "win32":
        return 0
    import win32con
    import win32gui

    return int(win32gui.GetWindowLong(int(hwnd), win32con.GWL_EXSTYLE))


def apply_win32_overlay_styles(hwnd: int) -> int:
    """Apply click-through, topmost, tool-window, and no-activate Win32 styles.

    Returns the resulting GWL_EXSTYLE bitmask.
    """
    if sys.platform != "win32":
        return 0
    import win32con
    import win32gui

    handle = int(hwnd)
    current = win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE)
    target = current | _win32_required_ex_styles()
    # Ensure WS_EX_APPWINDOW is cleared so no taskbar icon ever appears.
    target &= ~win32con.WS_EX_APPWINDOW
    win32gui.SetWindowLong(handle, win32con.GWL_EXSTYLE, target)
    win32gui.SetWindowPos(
        handle,
        win32con.HWND_TOPMOST,
        0,
        0,
        0,
        0,
        win32con.SWP_NOMOVE
        | win32con.SWP_NOSIZE
        | win32con.SWP_NOACTIVATE
        | win32con.SWP_FRAMECHANGED,
    )
    return int(win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE))


class VirtualCursorOverlay(QWidget):
    """Compact always-on-top, click-through virtual cursor rendered independently of OS mouse."""

    def __init__(
        self,
        settings: OverlaySettings,
        screen: ScreenInfo,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.screen = screen
        self._fade_opacity: float = 0.0
        self._is_frozen: bool = False
        self._logical_pos: tuple[float, float] = (
            screen.logical_x + screen.logical_width * 0.5,
            screen.logical_y + screen.logical_height * 0.5,
        )
        self._gliding: bool = False
        self._glide_start_ts: float = 0.0
        self._glide_duration_s: float = 0.16
        self._glide_from: tuple[float, float] = self._logical_pos
        self._glide_to: tuple[float, float] = self._logical_pos
        self._pixmap_cache: QPixmap | None = None
        self._cache_key: tuple[Any, ...] | None = None

        self.setWindowTitle("EYE68 Virtual Cursor")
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

        self._rebuild_size_and_cache()
        self._reposition_widget()

    def _window_extent(self) -> int:
        # Extra padding guarantees glow never clips at widget borders.
        pad = max(8, int(self.settings.glow_radius_px)) + int(self.settings.outline_width_px) + 4
        return int((self.settings.radius_px + pad) * 2)

    def _rebuild_size_and_cache(self) -> None:
        ext = self._window_extent()
        key = (
            ext,
            self.settings.color_hex,
            int(self.settings.radius_px),
            round(float(self.settings.outline_width_px), 2),
            round(float(self.settings.center_dot_radius_px), 2),
            round(float(self.settings.glow_intensity), 2),
            int(self.settings.glow_radius_px),
            self._is_frozen,
        )
        if key == self._cache_key and self._pixmap_cache is not None:
            return
        self._cache_key = key
        self.setFixedSize(ext, ext)

        # Render at 2x oversampling for razor-sharp outline on HiDPI displays.
        scale = max(2, int(round(self.screen.device_pixel_ratio * 1.5)))
        pm = QPixmap(ext * scale, ext * scale)
        pm.setDevicePixelRatio(scale)
        pm.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        center = QPointF(ext * 0.5, ext * 0.5)
        color = QColor(self.settings.color_hex)
        if not color.isValid():
            color = QColor("#D4FF00")

        r = float(self.settings.radius_px)
        glow_r = r + max(4.0, float(self.settings.glow_radius_px))
        glow_alpha = int(max(0.0, min(1.0, self.settings.glow_intensity)) * 95.0)

        # Subtle radial halo around the ring.
        if glow_alpha > 0:
            grad = QRadialGradient(center, glow_r)
            c_mid = QColor(color)
            c_mid.setAlpha(glow_alpha)
            c_soft = QColor(color)
            c_soft.setAlpha(int(glow_alpha * 0.25))
            c_zero = QColor(color)
            c_zero.setAlpha(0)
            stop_ring = min(0.85, max(0.1, r / max(glow_r, 1.0)))
            grad.setColorAt(0.0, c_soft)
            grad.setColorAt(stop_ring * 0.88, c_mid)
            grad.setColorAt(min(0.95, stop_ring + 0.08), c_soft)
            grad.setColorAt(1.0, c_zero)
            painter.setBrush(grad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(center, glow_r, glow_r)

        # Subtle dark micro-stroke beneath the acid-lime outline for visibility on white pages.
        outline_w = float(self.settings.outline_width_px)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(0, 0, 0, 88), outline_w + 1.4))
        painter.drawEllipse(center, r, r)

        # Main #D4FF00 circular outline.
        painter.setPen(QPen(color, outline_w))
        painter.drawEllipse(center, r, r)

        # Small crisp center dot (with faint dark rim for contrast on bright backgrounds).
        dot_r = float(self.settings.center_dot_radius_px)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 100))
        painter.drawEllipse(center, dot_r + 0.9, dot_r + 0.9)
        painter.setBrush(color)
        painter.drawEllipse(center, dot_r, dot_r)

        # Tiny subtle bracket indicator when frozen during a blink.
        if self._is_frozen:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 135), 1.4))
            painter.drawEllipse(center, r + 4.0, r + 4.0)

        painter.end()
        self._pixmap_cache = pm

    def _reposition_widget(self) -> None:
        ext = self.width()
        lx, ly = self._logical_pos
        top_left_x = int(round(lx - ext * 0.5))
        top_left_y = int(round(ly - ext * 0.5))
        self.move(top_left_x, top_left_y)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        try:
            apply_win32_overlay_styles(int(self.winId()))
        except Exception as exc:
            logger.warning("Could not apply Win32 extended overlay styles: %s", exc)

    def ensure_overlay_styles(self) -> int:
        """Re-apply and return Win32 extended window styles."""
        return apply_win32_overlay_styles(int(self.winId()))

    def update_settings(self, settings: OverlaySettings, screen: ScreenInfo | None = None) -> None:
        self.settings = settings
        if screen is not None:
            self.screen = screen
        self._rebuild_size_and_cache()
        self._reposition_widget()
        self.update()
        if not settings.enabled:
            self.hide()
        elif self._fade_opacity > 0.01 and not self.isVisible():
            self.show()

    def tick_animation(self, now_ts: float | None = None) -> None:
        """Advance calm smoothstep ease-in-out glide at UI refresh rate (60 Hz)."""
        if not self._gliding:
            return
        now = time.perf_counter() if now_ts is None else float(now_ts)
        t = min(1.0, max(0.0, (now - self._glide_start_ts) / max(0.04, self._glide_duration_s)))
        eased = t * t * (3.0 - 2.0 * t)
        lx = self._glide_from[0] + (self._glide_to[0] - self._glide_from[0]) * eased
        ly = self._glide_from[1] + (self._glide_to[1] - self._glide_from[1]) * eased
        self._logical_pos = (lx, ly)
        if t >= 1.0:
            self._logical_pos = self._glide_to
            self._gliding = False
        if self.isVisible():
            self._reposition_widget()

    def update_cursor_physical(
        self,
        phys_x: float,
        phys_y: float,
        fade_opacity: float,
        is_frozen: bool = False,
        *,
        smooth_glide: bool = False,
        glide_ms: float = 160.0,
        now_ts: float | None = None,
    ) -> None:
        """Move and fade the virtual cursor using physical screen pixel coordinates."""
        lx, ly = self.screen.physical_to_logical(phys_x, phys_y)
        target = self.screen.clamp_logical(lx, ly)
        self._fade_opacity = max(0.0, min(1.0, float(fade_opacity)))
        now = time.perf_counter() if now_ts is None else float(now_ts)

        if smooth_glide:
            dist_target = math.hypot(target[0] - self._glide_to[0], target[1] - self._glide_to[1])
            dist_cur = math.hypot(target[0] - self._logical_pos[0], target[1] - self._logical_pos[1])
            if dist_cur >= 4.0 and (not self._gliding or dist_target >= 2.0):
                self._glide_from = self._logical_pos
                self._glide_to = target
                self._glide_start_ts = now
                self._glide_duration_s = max(0.06, float(glide_ms) / 1000.0)
                self._gliding = True
            if self._gliding:
                self.tick_animation(now)
            else:
                self._logical_pos = target
        else:
            self._gliding = False
            self._glide_to = target
            self._logical_pos = target

        if is_frozen != self._is_frozen:
            self._is_frozen = is_frozen
            self._rebuild_size_and_cache()

        effective_alpha = self._fade_opacity * max(0.0, min(1.0, float(self.settings.opacity)))
        if not self.settings.enabled or effective_alpha <= 0.01:
            if self.isVisible():
                self.hide()
            return

        if not self.isVisible():
            self.show()
        self._reposition_widget()
        self.setWindowOpacity(effective_alpha)
        self.update()

    def paintEvent(self, _event: Any) -> None:
        if self._pixmap_cache is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(0, 0, self._pixmap_cache)
