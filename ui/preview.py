"""Camera viewport with a scalable alignment guide when no frame is available."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget


class CameraPreview(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._frame: QPixmap | None = None
        self._title = "Camera preview"
        self._hint = "Start tracking to check your position"
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Camera preview")

    def idle(self, title: str, hint: str) -> None:
        self._frame = None
        self._title, self._hint = title, hint
        self.setAccessibleDescription(f"{title}. {hint}")
        self.update()

    def set_frame(self, frame: QPixmap) -> None:
        self._frame = frame
        self.setAccessibleDescription("Live camera preview")
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(self.rect())
        edge = QPainterPath()
        edge.addRoundedRect(bounds, 9, 9)
        p.setClipPath(edge)
        p.fillRect(self.rect(), QColor("#090C0F"))
        w, h = self.width(), self.height()
        if self._frame is not None:
            size = self._frame.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            rect = QRectF(0, 0, size.width(), size.height())
            rect.moveCenter(bounds.center())
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(rect, self._frame, QRectF(self._frame.rect()))
            return

        center = QPointF(w / 2, h / 2 - 28)
        glow = QRadialGradient(center, min(w, h) * 0.63)
        glow.setColorAt(0, QColor("#1D2825"))
        glow.setColorAt(1, QColor("#0B1014"))
        p.fillRect(self.rect(), glow)
        p.setPen(QPen(QColor(135, 173, 170, 42), 1.5))
        p.drawPoints([QPointF(x, y) for x in range(w // 2 % 22, w, 22)
                      for y in range(h // 2 % 22, h, 22)])
        p.save()
        p.translate(center)
        p.scale(min(1.0, h / 280), min(1.0, h / 280))
        p.setPen(QPen(QColor("#35413B"), 1))
        p.drawEllipse(QPointF(), 53, 53)
        p.setPen(QPen(QColor("#76837A"), 1.6))
        for x in (-1, 1):
            for y in (-1, 1):
                p.drawLine(72*x, 43*y, 72*x, 31*y)
                p.drawLine(72*x, 43*y, 60*x, 43*y)
        eye = QPainterPath(QPointF(-35, 0))
        eye.cubicTo(-14, -29, 14, -29, 35, 0)
        eye.cubicTo(14, 29, -14, 29, -35, 0)
        p.setPen(QPen(QColor("#D4FF00"), 2.4))
        p.drawPath(eye)
        p.drawEllipse(QPointF(), 12, 12)
        p.setBrush(QColor("#D4FF00"))
        p.drawEllipse(QPointF(), 4, 4)
        p.restore()
        y = center.y() + min(68, h * 0.21)
        p.setPen(QColor("#F3F6F8"))
        p.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))
        p.drawText(QRectF(0, y, w, 26), Qt.AlignmentFlag.AlignCenter, self._title)
        p.setPen(QColor("#A2AFBA"))
        p.setFont(QFont("Segoe UI", 10))
        p.drawText(QRectF(0, y + 28, w, 24), Qt.AlignmentFlag.AlignCenter, self._hint)
