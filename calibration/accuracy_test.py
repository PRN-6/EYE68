"""Randomized gaze accuracy & stationary jitter evaluation suite."""

from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QPainter, QPen, QScreen
from PySide6.QtWidgets import QWidget

from config.settings import FilterSettings, ScreenInfo
from filters.one_euro import GazeStabilizer


@dataclass(frozen=True)
class AccuracyTargetResult:
    index: int
    target_px: tuple[float, float]
    mean_error_px: float
    median_error_px: float
    p95_error_px: float
    raw_jitter_rms_px: float
    filtered_jitter_rms_px: float
    sample_count: int


@dataclass(frozen=True)
class AccuracyReport:
    created_at: str
    condition_label: str
    screen: ScreenInfo
    num_targets: int
    total_samples: int
    mean_error_px: float
    median_error_px: float
    p95_error_px: float
    raw_jitter_rms_px: float
    filtered_jitter_rms_px: float
    mean_latency_ms: float
    p95_latency_ms: float
    model_name: str
    per_target: list[AccuracyTargetResult]

    def to_dict(self) -> dict[str, Any]:
        return {
            "created_at": self.created_at,
            "condition_label": self.condition_label,
            "screen": self.screen.to_dict(),
            "num_targets": self.num_targets,
            "total_samples": self.total_samples,
            "mean_error_px": round(self.mean_error_px, 2),
            "median_error_px": round(self.median_error_px, 2),
            "p95_error_px": round(self.p95_error_px, 2),
            "raw_jitter_rms_px": round(self.raw_jitter_rms_px, 2),
            "filtered_jitter_rms_px": round(self.filtered_jitter_rms_px, 2),
            "mean_latency_ms": round(self.mean_latency_ms, 2),
            "p95_latency_ms": round(self.p95_latency_ms, 2),
            "model_name": self.model_name,
            "per_target": [asdict(t) for t in self.per_target],
        }


def save_accuracy_report(report: AccuracyReport, reports_dir: Path) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    label = "".join(c if c.isalnum() or c in "-_" else "_" for c in report.condition_label).strip("_") or "test"
    path = reports_dir / f"accuracy_{label}_{ts}.json"
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return path


def generate_random_targets(
    num_targets: int = 10,
    margin_ratio: float = 0.08,
    min_spacing: float = 0.16,
    seed: int | None = None,
) -> list[tuple[float, float]]:
    rng = random.Random(seed)
    m = min(max(margin_ratio, 0.05), 0.2)
    pts: list[tuple[float, float]] = []
    attempts = 0
    while len(pts) < num_targets and attempts < num_targets * 80:
        attempts += 1
        cand = (rng.uniform(m, 1.0 - m), rng.uniform(m, 1.0 - m))
        if not pts or math.hypot(cand[0] - pts[-1][0], cand[1] - pts[-1][1]) >= min_spacing:
            if all(math.hypot(cand[0] - p[0], cand[1] - p[1]) >= min_spacing * 0.55 for p in pts):
                pts.append(cand)
    while len(pts) < num_targets:
        pts.append((rng.uniform(m, 1.0 - m), rng.uniform(m, 1.0 - m)))
    return pts


@dataclass
class _RecordedTarget:
    target_norm: tuple[float, float]
    raw_pts: list[tuple[float, float]] = field(default_factory=list)
    filtered_pts: list[tuple[float, float]] = field(default_factory=list)
    latencies_ms: list[float] = field(default_factory=list)


class AccuracyTestSession:
    """Headless state machine measuring pixel error, jitter, and latency."""

    def __init__(
        self,
        screen: ScreenInfo,
        model_name: str,
        num_targets: int = 10,
        condition_label: str = "normal",
        settle_ms: float = 550.0,
        collect_ms: float = 950.0,
        seed: int | None = None,
    ) -> None:
        self.screen = screen
        self.model_name = model_name
        self.condition_label = condition_label
        self.settle_ms = float(settle_ms)
        self.collect_ms = float(collect_ms)
        if num_targets < 1:
            raise ValueError("At least one target is required.")
        self.targets = generate_random_targets(num_targets=num_targets, seed=seed)
        self.current_index = 0
        self.phase = "idle"  # idle | settling | collecting | complete | cancelled
        self._phase_start_ts = 0.0
        self._current = _RecordedTarget(target_norm=self.targets[0]) if self.targets else None
        self._completed: list[_RecordedTarget] = []
        self.report: AccuracyReport | None = None

    @property
    def current_target(self) -> tuple[float, float] | None:
        if 0 <= self.current_index < len(self.targets):
            return self.targets[self.current_index]
        return None

    @property
    def collect_progress(self) -> float:
        return 0.0 if self.phase != "collecting" else min(1.0, len(self._current.filtered_pts) / 22.0)

    def start(self, now_ts: float) -> None:
        self.current_index = 0
        self._completed.clear()
        self.report = None
        self._current = _RecordedTarget(target_norm=self.targets[0])
        self.phase = "settling"
        self._phase_start_ts = float(now_ts)

    def cancel(self) -> None:
        self.phase = "cancelled"

    def record(
        self,
        raw_px: tuple[float, float] | None,
        filtered_px: tuple[float, float] | None,
        latency_ms: float,
        is_valid: bool,
        now_ts: float,
    ) -> str:
        if self.phase not in ("settling", "collecting") or self._current is None:
            return self.phase
        elapsed_ms = (float(now_ts) - self._phase_start_ts) * 1000.0
        if self.phase == "settling":
            if elapsed_ms >= self.settle_ms:
                self.phase = "collecting"
                self._phase_start_ts = float(now_ts)
            return self.phase

        if is_valid and filtered_px is not None and all(map(math.isfinite, filtered_px)):
            self._current.filtered_pts.append((float(filtered_px[0]), float(filtered_px[1])))
            if raw_px is not None:
                self._current.raw_pts.append((float(raw_px[0]), float(raw_px[1])))
            self._current.latencies_ms.append(float(latency_ms))

        if elapsed_ms >= self.collect_ms:
            if len(self._current.filtered_pts) < 3:
                if elapsed_ms < self.collect_ms + 1500.0:
                    return self.phase
                self.phase = "failed"
                return self.phase
            self._completed.append(self._current)
            self.current_index += 1
            if self.current_index >= len(self.targets):
                self._build_report()
            else:
                self._current = _RecordedTarget(target_norm=self.targets[self.current_index])
                self.phase = "settling"
                self._phase_start_ts = float(now_ts)
        return self.phase

    def _build_report(self) -> None:
        all_errs: list[float] = []
        all_lat: list[float] = []
        raw_jitters: list[float] = []
        filt_jitters: list[float] = []
        per_target: list[AccuracyTargetResult] = []
        total_samples = 0

        for idx, rec in enumerate(self._completed):
            tx, ty = self.screen.norm_to_physical(rec.target_norm[0], rec.target_norm[1])
            f_arr = np.asarray(rec.filtered_pts, dtype=np.float64)
            errs = np.hypot(f_arr[:, 0] - tx, f_arr[:, 1] - ty)
            all_errs.extend(errs.tolist())
            all_lat.extend(rec.latencies_ms)
            total_samples += int(f_arr.shape[0])

            f_center = np.mean(f_arr, axis=0)
            f_rms = float(math.sqrt(float(np.mean(np.sum((f_arr - f_center) ** 2, axis=1)))))
            filt_jitters.append(f_rms)

            if rec.raw_pts:
                r_arr = np.asarray(rec.raw_pts, dtype=np.float64)
                r_center = np.mean(r_arr, axis=0)
                r_rms = float(math.sqrt(float(np.mean(np.sum((r_arr - r_center) ** 2, axis=1)))))
            else:
                r_rms = f_rms
            raw_jitters.append(r_rms)

            per_target.append(
                AccuracyTargetResult(
                    index=idx,
                    target_px=(round(tx, 1), round(ty, 1)),
                    mean_error_px=float(np.mean(errs)),
                    median_error_px=float(np.median(errs)),
                    p95_error_px=float(np.percentile(errs, 95)),
                    raw_jitter_rms_px=r_rms,
                    filtered_jitter_rms_px=f_rms,
                    sample_count=int(f_arr.shape[0]),
                )
            )

        err_arr = np.asarray(all_errs, dtype=np.float64)
        lat_arr = np.asarray(all_lat, dtype=np.float64)
        self.report = AccuracyReport(
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            condition_label=self.condition_label,
            screen=self.screen,
            num_targets=len(self._completed),
            total_samples=total_samples,
            mean_error_px=float(np.mean(err_arr)),
            median_error_px=float(np.median(err_arr)),
            p95_error_px=float(np.percentile(err_arr, 95)),
            raw_jitter_rms_px=float(np.mean(raw_jitters)) if raw_jitters else 0.0,
            filtered_jitter_rms_px=float(np.mean(filt_jitters)) if filt_jitters else 0.0,
            mean_latency_ms=float(np.mean(lat_arr)),
            p95_latency_ms=float(np.percentile(lat_arr, 95)),
            model_name=self.model_name,
            per_target=per_target,
        )
        self.phase = "complete"


class AccuracyTestWindow(QWidget):
    """Fullscreen UI showing randomized gaze accuracy targets and live cursor feedback."""

    test_completed = Signal(object)  # AccuracyReport
    test_cancelled = Signal()
    test_failed = Signal(str)

    def __init__(
        self,
        session: AccuracyTestSession,
        target_screen: QScreen | None = None,
        accent_hex: str = "#D4FF00",
        filter_settings: FilterSettings | None = None,
    ) -> None:
        super().__init__(None)
        self.session = session
        # Measure the gaze estimate independently of an anchored cursor,
        # gesture gate, grid or discovery selection.
        continuous = replace(filter_settings or FilterSettings(), open_hand_move_enabled=False,
                             blink_to_move_enabled=False, fixation_lock_enabled=False,
                             fixation_deadzone_px=0.0)
        self._filter = GazeStabilizer(continuous, session.screen)
        self.accent = QColor(accent_hex)
        self._last_gaze_local: QPointF | None = None

        self.setWindowTitle("EYE68 Accuracy Test")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if target_screen is not None:
            self.setGeometry(target_screen.geometry())
        else:
            self.setGeometry(
                session.screen.logical_x,
                session.screen.logical_y,
                session.screen.logical_width,
                session.screen.logical_height,
            )

        self._timer = QTimer(self)
        self._timer.setInterval(20)
        self._timer.timeout.connect(self.update)

    def start_test(self, now_ts: float) -> None:
        self.session.start(now_ts)
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self._timer.start()

    def feed_sample(
        self,
        raw_px: tuple[float, float] | None,
        confidence: float,
        latency_ms: float,
        is_valid: bool,
        now_ts: float,
    ) -> None:
        x, y = raw_px or (None, None)
        gaze = self._filter.update(x, y, confidence, now_ts, is_valid=is_valid)
        is_valid = is_valid and raw_px is not None and gaze.valid and not gaze.is_outlier
        filtered_px = (gaze.x, gaze.y) if is_valid else None
        self._last_gaze_local = None
        if filtered_px is not None:
            lx, ly = self.session.screen.physical_to_logical(filtered_px[0], filtered_px[1])
            self._last_gaze_local = QPointF(
                lx - self.session.screen.logical_x,
                ly - self.session.screen.logical_y,
            )
        phase = self.session.record(raw_px, filtered_px, latency_ms, is_valid, now_ts)
        if phase == "failed":
            self._timer.stop()
            self.hide()
            self.test_failed.emit("Too few valid samples. Check your lighting and keep both eyes visible.")
        elif phase == "complete" and self.session.report is not None:
            self._timer.stop()
            self.hide()
            self.test_completed.emit(self.session.report)

    def closeEvent(self, event: Any) -> None:
        self.session.cancel()
        self._timer.stop()
        self.test_cancelled.emit()
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.session.cancel()
            self._timer.stop()
            self.hide()
            self.test_cancelled.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(14, 16, 20))

        painter.setPen(QColor(180, 188, 198))
        painter.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))
        idx = min(self.session.current_index + 1, len(self.session.targets))
        painter.drawText(
            QRectF(0, 26, self.width(), 34),
            Qt.AlignmentFlag.AlignCenter,
            f"EYE68 Accuracy Test ({self.session.condition_label})  •  Target {idx}/{len(self.session.targets)}",
        )
        painter.setPen(QColor(110, 118, 128))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(
            QRectF(0, self.height() - 46, self.width(), 28),
            Qt.AlignmentFlag.AlignCenter,
            "Look steadily at each crosshair target  •  ESC to cancel",
        )

        # Target crosshair (white/cyan) so user sees both target and live lime virtual cursor.
        t = self.session.current_target
        if t is not None:
            pt = QPointF(t[0] * self.width(), t[1] * self.height())
            ring_color = QColor(90, 220, 255) if self.session.phase == "collecting" else QColor(220, 228, 236)
            painter.setPen(QPen(ring_color, 2.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(pt, 18.0, 18.0)
            painter.drawLine(QPointF(pt.x() - 26, pt.y()), QPointF(pt.x() + 26, pt.y()))
            painter.drawLine(QPointF(pt.x(), pt.y() - 26), QPointF(pt.x(), pt.y() + 26))
            painter.setBrush(ring_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(pt, 4.0, 4.0)

        # Subtle live filtered gaze marker for visual sanity during evaluation.
        if self._last_gaze_local is not None:
            painter.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 190), 2.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(self._last_gaze_local, 10.0, 10.0)
            painter.setBrush(self.accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(self._last_gaze_local, 2.5, 2.5)
