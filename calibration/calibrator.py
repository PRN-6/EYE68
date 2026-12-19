"""Calibration session state machine, profile persistence, and fullscreen Qt UI."""

from __future__ import annotations

import json
import math
import random
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QPainter, QPen, QRadialGradient, QScreen
from PySide6.QtWidgets import QWidget

from calibration.regression import FittedGazeModel, ModelMetrics, compare_and_train_models
from config.settings import CalibrationSettings, ScreenInfo
from tracking.gaze_estimator import GazeFeatures
from tracking.head_pose import HeadPose

PROFILE_SCHEMA_VERSION = 1


class CalibrationState(str, Enum):
    IDLE = "idle"
    SETTLING = "settling"
    COLLECTING = "collecting"
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class CalibrationProfile:
    name: str
    created_at: str
    backend_name: str
    grid_points: int
    total_samples: int
    rejected_samples: dict[str, int]
    screen: ScreenInfo
    model: FittedGazeModel
    model_comparison: list[ModelMetrics]
    schema_version: int = PROFILE_SCHEMA_VERSION

    @property
    def winner_metrics(self) -> ModelMetrics:
        for m in self.model_comparison:
            if m.model_name == self.model.model_name:
                return m
        return self.model_comparison[0]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "created_at": self.created_at,
            "backend_name": self.backend_name,
            "grid_points": self.grid_points,
            "total_samples": self.total_samples,
            "rejected_samples": dict(self.rejected_samples),
            "screen": self.screen.to_dict(),
            "model": self.model.to_dict(),
            "model_comparison": [m.to_dict() for m in self.model_comparison],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CalibrationProfile":
        return cls(
            name=str(data["name"]),
            created_at=str(data.get("created_at", "")),
            backend_name=str(data.get("backend_name", "iris_landmark_v1")),
            grid_points=int(data.get("grid_points", 9)),
            total_samples=int(data.get("total_samples", 0)),
            rejected_samples={k: int(v) for k, v in data.get("rejected_samples", {}).items()},
            screen=ScreenInfo.from_dict(data["screen"]),
            model=FittedGazeModel.from_dict(data["model"]),
            model_comparison=[ModelMetrics.from_dict(m) for m in data.get("model_comparison", [])],
            schema_version=int(data.get("schema_version", PROFILE_SCHEMA_VERSION)),
        )


def _sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
    return cleaned or "default"


def save_profile(profile: CalibrationProfile, profiles_dir: Path) -> Path:
    profiles_dir.mkdir(parents=True, exist_ok=True)
    safe = _sanitize_name(profile.name)
    path = profiles_dir / f"{safe}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(profile.to_dict(), indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def load_profile(name_or_path: str | Path, profiles_dir: Path | None = None) -> CalibrationProfile:
    p = Path(name_or_path)
    if not p.is_file():
        if profiles_dir is None:
            raise FileNotFoundError(f"Calibration profile not found: {name_or_path}")
        p = profiles_dir / f"{_sanitize_name(str(name_or_path))}.json"
    raw = json.loads(p.read_text(encoding="utf-8"))
    return CalibrationProfile.from_dict(raw)


def list_profiles(profiles_dir: Path) -> list[str]:
    if not profiles_dir.is_dir():
        return []
    return sorted(p.stem for p in profiles_dir.glob("*.json"))


def delete_profile(name: str, profiles_dir: Path) -> bool:
    p = profiles_dir / f"{_sanitize_name(name)}.json"
    if p.is_file():
        p.unlink()
        return True
    return False


def generate_calibration_grid(
    num_points: int = 9,
    margin_ratio: float = 0.06,
    randomize: bool = False,
    seed: int | None = None,
) -> list[tuple[float, float]]:
    """Generate normalized [0, 1]^2 target points for 9, 16, or 25-point calibration."""
    grid_map = {9: 3, 16: 4, 25: 5}
    if num_points not in grid_map:
        raise ValueError(f"Unsupported calibration grid size {num_points}. Choose 9, 16, or 25.")
    n = grid_map[num_points]
    m = min(max(float(margin_ratio), 0.03), 0.25)
    coords = np.linspace(m, 1.0 - m, n)

    # Serpentine ordering reduces huge cross-screen jump fatigue while keeping smooth fixation flow.
    pts: list[tuple[float, float]] = []
    for row in range(n):
        xs = coords if row % 2 == 0 else coords[::-1]
        for x in xs:
            pts.append((float(x), float(coords[row])))

    if randomize:
        rng = random.Random(seed)
        rng.shuffle(pts)
    return pts


def mad_filter_samples(
    samples: list[np.ndarray],
    sigma_threshold: float = 2.5,
) -> tuple[list[np.ndarray], int]:
    """Prune intra-target gaze outliers using Median Absolute Deviation on (u_iris, v_corner)."""
    if len(samples) < 5:
        return samples, 0
    arr = np.vstack(samples)
    uv = arr[:, :2]
    med = np.median(uv, axis=0)
    abs_dev = np.abs(uv - med)
    mad = np.median(abs_dev, axis=0)
    # Convert MAD to robust sigma equivalent; impose tiny floor so zero-noise data stays kept.
    scale = np.maximum(1.4826 * mad, 1e-4)
    z = np.max(abs_dev / scale, axis=1)
    mask = z <= float(sigma_threshold)
    # Never prune below 55% of collected points.
    if int(np.sum(mask)) < max(4, int(len(samples) * 0.55)):
        return samples, 0
    kept = [samples[i] for i in range(len(samples)) if mask[i]]
    dropped = len(samples) - len(kept)
    return kept, dropped


@dataclass
class _TargetBuffer:
    target_id: int
    norm_xy: tuple[float, float]
    samples: list[np.ndarray] = field(default_factory=list)


class CalibrationSession:
    """Headless, testable calibration state machine decoupled from UI rendering."""

    def __init__(
        self,
        settings: CalibrationSettings,
        screen: ScreenInfo,
        backend_name: str,
        feature_names: tuple[str, ...],
        min_confidence: float = 0.28,
        profile_name: str | None = None,
    ) -> None:
        self.settings = settings
        self.screen = screen
        self.backend_name = backend_name
        self.feature_names = feature_names
        self.min_confidence = float(min_confidence)
        self.profile_name = profile_name or settings.active_profile_name or "default"

        self.targets: list[tuple[float, float]] = generate_calibration_grid(
            num_points=settings.grid_points,
            margin_ratio=settings.margin_ratio,
            randomize=settings.randomize_order,
        )
        self.state: CalibrationState = CalibrationState.IDLE
        self.current_index: int = 0
        self._phase_start_ts: float = 0.0
        self._current_samples: list[np.ndarray] = []
        self._completed: list[_TargetBuffer] = []
        self.rejected: dict[str, int] = {
            "blink": 0,
            "invalid": 0,
            "low_confidence": 0,
            "head_motion": 0,
            "mad_outlier": 0,
        }
        self.last_feedback: str = ""
        self.error_message: str = ""
        self.profile: CalibrationProfile | None = None
        self._retried_current: bool = False

    @property
    def current_target(self) -> tuple[float, float] | None:
        if 0 <= self.current_index < len(self.targets):
            return self.targets[self.current_index]
        return None

    @property
    def target_progress(self) -> float:
        if self.state != CalibrationState.COLLECTING:
            return 0.0
        need = max(1, int(self.settings.target_samples_per_target))
        return min(1.0, len(self._current_samples) / float(need))

    @property
    def settle_progress(self) -> float:
        return 0.0

    def settle_progress_at(self, now_ts: float) -> float:
        if self.state != CalibrationState.SETTLING:
            return 1.0
        dur = max(0.05, self.settings.settle_duration_ms / 1000.0)
        return min(1.0, max(0.0, (now_ts - self._phase_start_ts) / dur))

    def start(self, now_ts: float) -> None:
        self.current_index = 0
        self._completed.clear()
        self._current_samples.clear()
        self._retried_current = False
        self.profile = None
        self.error_message = ""
        self.last_feedback = "Look directly at the dot"
        for k in self.rejected:
            self.rejected[k] = 0
        self.state = CalibrationState.SETTLING
        self._phase_start_ts = float(now_ts)

    def cancel(self) -> None:
        self.state = CalibrationState.CANCELLED
        self.last_feedback = "Calibration cancelled"

    def process_sample(
        self,
        features: GazeFeatures | None,
        head_pose: HeadPose | None,
        now_ts: float,
    ) -> CalibrationState:
        if self.state not in (CalibrationState.SETTLING, CalibrationState.COLLECTING):
            return self.state

        now = float(now_ts)
        elapsed_ms = (now - self._phase_start_ts) * 1000.0

        if self.state == CalibrationState.SETTLING:
            if elapsed_ms >= self.settings.settle_duration_ms:
                self.state = CalibrationState.COLLECTING
                self._phase_start_ts = now
                self._current_samples.clear()
                self.last_feedback = "Hold gaze steady"
            return self.state

        # COLLECTING phase: validate sample quality strictly.
        if features is None or head_pose is None:
            self.rejected["invalid"] += 1
            self.last_feedback = "Face/eyes not clearly visible"
        elif features.is_blinking:
            self.rejected["blink"] += 1
            self.last_feedback = "Blink detected — waiting..."
        elif features.is_occluded:
            self.rejected["invalid"] += 1
            self.last_feedback = "Eye occluded — keep both eyes visible"
        elif features.confidence < self.min_confidence:
            self.rejected["low_confidence"] += 1
            self.last_feedback = "Low eye confidence — adjust lighting/posture"
        elif not features.is_valid:
            self.rejected["invalid"] += 1
            self.last_feedback = "Face/eyes not clearly visible"
        elif (
            head_pose.angular_speed_deg_s > self.settings.max_head_speed_deg_per_s
            or head_pose.shift_speed_per_s > self.settings.max_head_shift_per_s
        ):
            self.rejected["head_motion"] += 1
            self.last_feedback = "Hold head steady"
        else:
            self._current_samples.append(np.asarray(features.feature_vector, dtype=np.float64).copy())
            self.last_feedback = f"Capturing {len(self._current_samples)}/{self.settings.target_samples_per_target}"

        enough_count = len(self._current_samples) >= self.settings.target_samples_per_target
        time_up = elapsed_ms >= max(self.settings.sample_duration_ms, 250.0)
        # Allow a brief grace window if still below minimum samples.
        hard_timeout = elapsed_ms >= max(self.settings.sample_duration_ms * 2.2, 2200.0)

        if enough_count or (time_up and len(self._current_samples) >= self.settings.min_samples_per_target) or hard_timeout:
            self._finalize_current_target(now)
        return self.state

    def _finalize_current_target(self, now: float) -> None:
        kept, dropped = mad_filter_samples(
            self._current_samples, sigma_threshold=self.settings.mad_outlier_sigma
        )
        self.rejected["mad_outlier"] += dropped

        if len(kept) < max(4, self.settings.min_samples_per_target // 2) and not self._retried_current:
            # Retry the target once automatically if blinking/motion spoiled it.
            self._retried_current = True
            self._current_samples.clear()
            self.state = CalibrationState.SETTLING
            self._phase_start_ts = now
            self.last_feedback = "Retrying target — look steadily at the dot"
            return

        if kept:
            self._completed.append(
                _TargetBuffer(
                    target_id=self.current_index,
                    norm_xy=self.targets[self.current_index],
                    samples=kept,
                )
            )

        self._retried_current = False
        self._current_samples.clear()
        self.current_index += 1

        if self.current_index >= len(self.targets):
            self._train_profile()
        else:
            self.state = CalibrationState.SETTLING
            self._phase_start_ts = now
            self.last_feedback = "Follow the next dot"

    def _train_profile(self) -> None:
        rows: list[np.ndarray] = []
        ys: list[tuple[float, float]] = []
        t_ids: list[int] = []
        for buf in self._completed:
            for vec in buf.samples:
                rows.append(vec)
                ys.append(buf.norm_xy)
                t_ids.append(buf.target_id)

        if len(self._completed) < max(4, len(self.targets) // 2) or len(rows) < 12:
            self.state = CalibrationState.FAILED
            self.error_message = (
                f"Too few valid samples ({len(rows)} across {len(self._completed)}/{len(self.targets)} targets). "
                "Improve lighting and keep your face centered."
            )
            return

        try:
            X = np.vstack(rows)
            y_norm = np.asarray(ys, dtype=np.float64)
            target_ids = np.asarray(t_ids, dtype=np.int64)
            comp = compare_and_train_models(
                X=X,
                y_norm=y_norm,
                target_ids=target_ids,
                feature_names=self.feature_names,
                screen=self.screen,
                validation_fraction=self.settings.validation_fraction,
            )
        except Exception as exc:
            self.state = CalibrationState.FAILED
            self.error_message = f"Model fitting failed: {exc}"
            return

        self.profile = CalibrationProfile(
            name=_sanitize_name(self.profile_name),
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            backend_name=self.backend_name,
            grid_points=len(self.targets),
            total_samples=int(X.shape[0]),
            rejected_samples=dict(self.rejected),
            screen=self.screen,
            model=comp.winner_model,
            model_comparison=comp.metrics,
        )
        self.state = CalibrationState.COMPLETE
        wm = comp.winner_metrics
        self.last_feedback = (
            f"Done! {wm.display_name} — CV error {wm.cv_mean_px:.0f} px "
            f"(held-out {wm.val_mean_px:.0f} px)"
        )


class CalibrationWindow(QWidget):
    """Fullscreen DPI-aware animated calibration target interface."""

    calibration_completed = Signal(object)  # CalibrationProfile
    calibration_failed = Signal(str)
    calibration_cancelled = Signal()

    def __init__(
        self,
        session: CalibrationSession,
        target_screen: QScreen | None = None,
        accent_hex: str = "#D4FF00",
    ) -> None:
        super().__init__(None)
        self.session = session
        self.accent = QColor(accent_hex)
        self._last_ts = 0.0
        self._anim_phase = 0.0
        self._display_pos: QPointF | None = None

        self.setWindowTitle("EYE68 Calibration")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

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
        self._timer.setInterval(16)  # ~60 Hz smooth target animation
        self._timer.timeout.connect(self._on_tick)

    def start_calibration(self, now_ts: float) -> None:
        self._last_ts = now_ts
        self.session.start(now_ts)
        self._display_pos = self._target_local_point()
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self._timer.start()

    def feed_sample(
        self,
        features: GazeFeatures | None,
        head_pose: HeadPose | None,
        now_ts: float,
    ) -> None:
        if self.session.state not in (CalibrationState.SETTLING, CalibrationState.COLLECTING):
            return
        self._last_ts = now_ts
        new_state = self.session.process_sample(features, head_pose, now_ts)
        if new_state == CalibrationState.COMPLETE and self.session.profile is not None:
            self._finish(self.calibration_completed.emit, self.session.profile)
        elif new_state == CalibrationState.FAILED:
            self._finish(self.calibration_failed.emit, self.session.error_message)

    def _finish(self, emitter: Any, payload: Any) -> None:
        self._timer.stop()
        self.hide()
        emitter(payload)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.session.cancel()
            self._timer.stop()
            self.hide()
            self.calibration_cancelled.emit()
            return
        if event.key() == Qt.Key.Key_R:
            import time

            self.session.start(time.perf_counter())
            self._display_pos = self._target_local_point()
            self.update()
            return
        super().keyPressEvent(event)

    def _target_local_point(self) -> QPointF:
        t = self.session.current_target
        if t is None:
            return QPointF(self.width() * 0.5, self.height() * 0.5)
        return QPointF(t[0] * self.width(), t[1] * self.height())

    def _on_tick(self) -> None:
        self._anim_phase += 0.09
        goal = self._target_local_point()
        if self._display_pos is None:
            self._display_pos = goal
        else:
            # Fast exponential glide between calibration targets.
            alpha = 0.24
            self._display_pos = QPointF(
                self._display_pos.x() + (goal.x() - self._display_pos.x()) * alpha,
                self._display_pos.y() + (goal.y() - self._display_pos.y()) * alpha,
            )
        self.update()

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Calm low-glare dark charcoal background so pupil dilation stays comfortable.
        painter.fillRect(self.rect(), QColor(14, 16, 20))

        # Subtle header status bar.
        painter.setPen(QColor(180, 188, 198))
        font_title = QFont("Segoe UI", 13, QFont.Weight.DemiBold)
        painter.setFont(font_title)
        idx_disp = min(self.session.current_index + 1, len(self.session.targets))
        header = (
            f"EYE68 Calibration  •  Point {idx_disp}/{len(self.session.targets)}  •  "
            f"{self.session.last_feedback}"
        )
        painter.drawText(QRectF(0, 26, self.width(), 34), Qt.AlignmentFlag.AlignCenter, header)

        painter.setPen(QColor(110, 118, 128))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(
            QRectF(0, self.height() - 46, self.width(), 28),
            Qt.AlignmentFlag.AlignCenter,
            "Keep your head naturally still and follow the glowing dot  •  ESC to cancel  •  R to restart",
        )

        # Draw faint markers for upcoming/completed targets.
        for i, (u, v) in enumerate(self.session.targets):
            if i == self.session.current_index:
                continue
            pt = QPointF(u * self.width(), v * self.height())
            if i < self.session.current_index:
                painter.setBrush(QColor(212, 255, 0, 48))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(pt, 4.0, 4.0)
            else:
                painter.setBrush(QColor(255, 255, 255, 24))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(pt, 3.0, 3.0)

        # Active animated target.
        pos = self._display_pos or self._target_local_point()
        pulse = 0.5 + 0.5 * math.sin(self._anim_phase * 1.4)

        glow = QRadialGradient(pos, 52.0)
        glow_c = QColor(self.accent)
        glow_c.setAlpha(60 + int(30 * pulse))
        glow.setColorAt(0.0, glow_c)
        glow_c2 = QColor(self.accent)
        glow_c2.setAlpha(0)
        glow.setColorAt(1.0, glow_c2)
        painter.setBrush(glow)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(pos, 52.0, 52.0)

        if self.session.state == CalibrationState.SETTLING:
            sp = self.session.settle_progress_at(self._last_ts)
            outer_r = 40.0 - 18.0 * sp
            pen = QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 190), 2.5)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(pos, outer_r, outer_r)
        elif self.session.state == CalibrationState.COLLECTING:
            ring_r = 22.0 + 3.0 * pulse
            painter.setPen(QPen(QColor(255, 255, 255, 55), 3.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(pos, ring_r, ring_r)

            progress = self.session.target_progress
            span = int(-progress * 360.0 * 16.0)
            arc_rect = QRectF(pos.x() - ring_r, pos.y() - ring_r, ring_r * 2.0, ring_r * 2.0)
            painter.setPen(QPen(self.accent, 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(arc_rect, 90 * 16, span)

        # Solid high-contrast center fixation dot.
        dot_r = 6.5 if self.session.state == CalibrationState.COLLECTING else 8.0
        painter.setBrush(self.accent)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(pos, dot_r, dot_r)
        painter.setBrush(QColor(14, 16, 20))
        painter.drawEllipse(pos, 2.2, 2.2)
