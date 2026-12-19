"""Calibration session state machine, drift fix, heatmap dialog, and fullscreen Qt UI."""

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
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from calibration.regression import FittedGazeModel, ModelMetrics, compare_and_train_models
from config.settings import CalibrationSettings, ScreenInfo
from tracking.gaze_estimator import GazeFeatures
from tracking.head_pose import HeadPose

PROFILE_SCHEMA_VERSION = 2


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
    per_target_errors: list[dict[str, Any]] = field(default_factory=list)
    head_pose_spread: dict[str, Any] = field(default_factory=dict)
    calibration_anchors: list[dict[str, Any]] = field(default_factory=list)

    @property
    def winner_metrics(self) -> ModelMetrics:
        for m in self.model_comparison:
            if m.model_name == self.model.model_name:
                return m
        return self.model_comparison[0]

    def weak_target_ids(self, min_error_px: float = 140.0, max_count: int = 5) -> list[int]:
        """Return target indices with the highest CV error above threshold."""
        if not self.per_target_errors:
            return []
        ordered = sorted(
            self.per_target_errors,
            key=lambda d: float(d.get("cv_error_px", 0.0)),
            reverse=True,
        )
        weak = [int(d["target_id"]) for d in ordered if float(d.get("cv_error_px", 0.0)) >= min_error_px]
        if not weak and ordered and float(ordered[0].get("cv_error_px", 0.0)) > 90.0:
            weak = [int(d["target_id"]) for d in ordered[: min(3, len(ordered))]]
        return sorted(weak[:max_count])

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
            "per_target_errors": list(self.per_target_errors),
            "head_pose_spread": dict(self.head_pose_spread),
            "calibration_anchors": list(self.calibration_anchors),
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
            schema_version=int(data.get("schema_version", 1)),
            per_target_errors=list(data.get("per_target_errors", [])),
            head_pose_spread=dict(data.get("head_pose_spread", {})),
            calibration_anchors=list(data.get("calibration_anchors", [])),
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
    num_points: int = 16,
    margin_ratio: float = 0.06,
    randomize: bool = False,
    seed: int | None = None,
) -> list[tuple[float, float]]:
    """Generate normalized [0, 1]^2 target points for 4 (drift), 9, 16, or 25-point grids."""
    if num_points == 1:
        return [(0.5, 0.5)]
    grid_map = {4: 2, 9: 3, 16: 4, 25: 5}
    if num_points not in grid_map:
        raise ValueError(f"Unsupported calibration grid size {num_points}. Choose 1, 4, 9, 16, or 25.")
    n = grid_map[num_points]
    m = min(max(float(margin_ratio), 0.03), 0.25)
    coords = np.linspace(m, 1.0 - m, n)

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
    """Prune intra-target gaze outliers using Median Absolute Deviation on core gaze cols."""
    if len(samples) < 5:
        return samples, 0
    arr = np.vstack(samples)
    uv = arr[:, :2]
    med = np.median(uv, axis=0)
    abs_dev = np.abs(uv - med)
    mad = np.median(abs_dev, axis=0)
    scale = np.maximum(1.4826 * mad, 1e-4)
    z = np.max(abs_dev / scale, axis=1)
    mask = z <= float(sigma_threshold)
    if int(np.sum(mask)) < max(4, int(len(samples) * 0.55)):
        return samples, 0
    kept = [samples[i] for i in range(len(samples)) if mask[i]]
    dropped = len(samples) - len(kept)
    return kept, dropped


@dataclass
class TargetSampleBuffer:
    target_id: int
    norm_xy: tuple[float, float]
    samples: list[np.ndarray] = field(default_factory=list)


class CalibrationSession:
    """Headless, testable calibration state machine supporting full grids & weak-target retries."""

    def __init__(
        self,
        settings: CalibrationSettings,
        screen: ScreenInfo,
        backend_name: str,
        feature_names: tuple[str, ...],
        min_confidence: float = 0.28,
        profile_name: str | None = None,
        all_targets: list[tuple[float, float]] | None = None,
        initial_buffers: list[TargetSampleBuffer] | None = None,
        subset_target_ids: list[int] | None = None,
    ) -> None:
        self.settings = settings
        self.screen = screen
        self.backend_name = backend_name
        self.feature_names = feature_names
        self.min_confidence = float(min_confidence)
        self.profile_name = profile_name or settings.active_profile_name or "default"

        self.all_targets: list[tuple[float, float]] = (
            list(all_targets)
            if all_targets is not None
            else generate_calibration_grid(
                num_points=settings.grid_points,
                margin_ratio=settings.margin_ratio,
                randomize=settings.randomize_order,
            )
        )
        if subset_target_ids is not None:
            valid_ids = [tid for tid in subset_target_ids if 0 <= tid < len(self.all_targets)]
            self._schedule_ids: list[int] = valid_ids if valid_ids else list(range(len(self.all_targets)))
        else:
            self._schedule_ids = list(range(len(self.all_targets)))

        self.targets: list[tuple[float, float]] = [self.all_targets[i] for i in self._schedule_ids]
        self._existing_by_id: dict[int, TargetSampleBuffer] = {
            b.target_id: b for b in (initial_buffers or []) if b.target_id not in self._schedule_ids
        }
        self.completed_buffers: list[TargetSampleBuffer] = []

        self.state: CalibrationState = CalibrationState.IDLE
        self.current_index: int = 0
        self._phase_start_ts: float = 0.0
        self._current_samples: list[np.ndarray] = []
        self._current_poses: list[tuple[float, float, float]] = []
        self._all_poses: list[tuple[float, float, float]] = []
        self.anchor_pose: tuple[float, float, float] | None = None  # (yaw, pitch, roll)
        self.live_head_delta: tuple[float, float] = (0.0, 0.0)  # (dyaw_deg, dpitch_deg)
        self.head_warning: str = ""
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
        self.is_partial_retry: bool = subset_target_ids is not None and bool(self._existing_by_id)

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

    def settle_progress_at(self, now_ts: float) -> float:
        if self.state != CalibrationState.SETTLING:
            return 1.0
        dur = max(0.05, self.settings.settle_duration_ms / 1000.0)
        return min(1.0, max(0.0, (now_ts - self._phase_start_ts) / dur))

    def start(self, now_ts: float) -> None:
        self.current_index = 0
        self.completed_buffers = []
        self._current_samples.clear()
        self._current_poses.clear()
        self._all_poses.clear()
        self.anchor_pose = None
        self.live_head_delta = (0.0, 0.0)
        self.head_warning = ""
        self._retried_current = False
        self.profile = None
        self.error_message = ""
        self.last_feedback = "Keep head still — look directly at the dot"
        for k in self.rejected:
            self.rejected[k] = 0
        self.state = CalibrationState.SETTLING
        self._phase_start_ts = float(now_ts)

    def cancel(self) -> None:
        self.state = CalibrationState.CANCELLED
        self.last_feedback = "Calibration cancelled"

    def _update_head_guide(self, head_pose: HeadPose | None) -> None:
        if head_pose is None:
            return
        if self.anchor_pose is None:
            self.anchor_pose = (head_pose.yaw_deg, head_pose.pitch_deg, head_pose.roll_deg)
        dy = head_pose.yaw_deg - self.anchor_pose[0]
        dp = head_pose.pitch_deg - self.anchor_pose[1]
        self.live_head_delta = (dy, dp)
        warn_lim = float(self.settings.head_drift_warn_deg)
        if abs(dy) > warn_lim or abs(dp) > warn_lim:
            self.head_warning = (
                f"Head moved (Δyaw {dy:+.0f}°, Δpitch {dp:+.0f}°) — hold head still, move ONLY eyes!"
            )
        else:
            self.head_warning = ""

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
        if head_pose is not None and self.state == CalibrationState.COLLECTING:
            self._update_head_guide(head_pose)
        elif head_pose is not None and self.anchor_pose is not None:
            dy = head_pose.yaw_deg - self.anchor_pose[0]
            dp = head_pose.pitch_deg - self.anchor_pose[1]
            self.live_head_delta = (dy, dp)

        if self.state == CalibrationState.SETTLING:
            if elapsed_ms >= self.settings.settle_duration_ms:
                self.state = CalibrationState.COLLECTING
                self._phase_start_ts = now
                self._current_samples.clear()
                self._current_poses.clear()
                self.last_feedback = "Hold gaze steady"
            return self.state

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
            self._current_poses.append((head_pose.yaw_deg, head_pose.pitch_deg, head_pose.roll_deg))
            self.last_feedback = f"Capturing {len(self._current_samples)}/{self.settings.target_samples_per_target}"

        enough_count = len(self._current_samples) >= self.settings.target_samples_per_target
        time_up = elapsed_ms >= max(self.settings.sample_duration_ms, 250.0)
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
            self._retried_current = True
            self._current_samples.clear()
            self._current_poses.clear()
            self.state = CalibrationState.SETTLING
            self._phase_start_ts = now
            self.last_feedback = "Retrying target — keep head still"
            return

        if kept:
            tid = self._schedule_ids[self.current_index]
            self.completed_buffers.append(
                TargetSampleBuffer(
                    target_id=tid,
                    norm_xy=self.all_targets[tid],
                    samples=kept,
                )
            )
            self._all_poses.extend(self._current_poses)

        self._retried_current = False
        self._current_samples.clear()
        self._current_poses.clear()
        self.current_index += 1

        if self.current_index >= len(self.targets):
            self._train_profile()
        else:
            self.state = CalibrationState.SETTLING
            self._phase_start_ts = now
            self.last_feedback = "Follow the next dot with your eyes"

    def _train_profile(self) -> None:
        merged_by_id = dict(self._existing_by_id)
        for buf in self.completed_buffers:
            merged_by_id[buf.target_id] = buf
        merged = [merged_by_id[k] for k in sorted(merged_by_id.keys())]
        self.completed_buffers = merged

        rows: list[np.ndarray] = []
        ys: list[tuple[float, float]] = []
        t_ids: list[int] = []
        counts_by_id: dict[int, int] = {}
        for buf in merged:
            counts_by_id[buf.target_id] = len(buf.samples)
            for vec in buf.samples:
                rows.append(vec)
                ys.append(buf.norm_xy)
                t_ids.append(buf.target_id)

        if len(merged) < max(4, len(self.all_targets) // 2) or len(rows) < 12:
            self.state = CalibrationState.FAILED
            self.error_message = (
                f"Too few valid samples ({len(rows)} across {len(merged)}/{len(self.all_targets)} targets). "
                "Improve lighting and keep your head centered."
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

        per_target: list[dict[str, Any]] = []
        anchors: list[dict[str, Any]] = []
        for tid, (u, v) in enumerate(self.all_targets):
            if tid in counts_by_id:
                cv_err = round(float(comp.cv_per_target_px.get(tid, comp.winner_metrics.cv_mean_px)), 1)
                per_target.append(
                    {
                        "target_id": int(tid),
                        "u": round(float(u), 4),
                        "v": round(float(v), 4),
                        "cv_error_px": cv_err,
                        "samples": int(counts_by_id[tid]),
                    }
                )
                t_mask = target_ids == tid
                if np.any(t_mask):
                    X_t = X[t_mask]
                    D_t = comp.winner_model._build_design(X_t)
                    pred_t = comp.winner_model.predict_norm_batch(X_t)
                    anchors.append(
                        {
                            "target_id": int(tid),
                            "u": round(float(u), 4),
                            "v": round(float(v), 4),
                            "cv_error_px": cv_err,
                            "samples": int(counts_by_id[tid]),
                            "centroid_design": [round(float(val), 5) for val in D_t.mean(axis=0)],
                            "pred_u": round(float(pred_t[:, 0].mean()), 4),
                            "pred_v": round(float(pred_t[:, 1].mean()), 4),
                        }
                    )

        # Measure head-pose spread across accepted samples to detect head-driven calibration.
        pose_spread: dict[str, Any] = {}
        name_to_idx = {n: i for i, n in enumerate(self.feature_names)}
        if "yaw_rad" in name_to_idx and "pitch_rad" in name_to_idx:
            yaws_d = np.degrees(X[:, name_to_idx["yaw_rad"]])
            pitches_d = np.degrees(X[:, name_to_idx["pitch_rad"]])
            yaw_std = float(np.std(yaws_d))
            pitch_std = float(np.std(pitches_d))
            yaw_range = float(np.percentile(yaws_d, 95) - np.percentile(yaws_d, 5))
            pitch_range = float(np.percentile(pitches_d, 95) - np.percentile(pitches_d, 5))
            mean_pitch = float(np.mean(pitches_d))
            excessive = bool(
                yaw_range > 10.0
                or pitch_range > 8.0
                or self.rejected["head_motion"] > max(60, int(X.shape[0] * 0.45))
            )
            pose_spread = {
                "yaw_std_deg": round(yaw_std, 2),
                "pitch_std_deg": round(pitch_std, 2),
                "yaw_range_deg": round(yaw_range, 2),
                "pitch_range_deg": round(pitch_range, 2),
                "mean_pitch_deg": round(mean_pitch, 2),
                "excessive_head_motion": excessive,
                "tilted_camera_warning": bool(abs(mean_pitch) > 10.0),
            }

        self.profile = CalibrationProfile(
            name=_sanitize_name(self.profile_name),
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            backend_name=self.backend_name,
            grid_points=len(self.all_targets),
            total_samples=int(X.shape[0]),
            rejected_samples=dict(self.rejected),
            screen=self.screen,
            model=comp.winner_model,
            model_comparison=comp.metrics,
            per_target_errors=per_target,
            head_pose_spread=pose_spread,
            calibration_anchors=anchors,
        )
        self.state = CalibrationState.COMPLETE
        wm = comp.winner_metrics
        self.last_feedback = (
            f"Done! {wm.display_name} — CV error {wm.cv_mean_px:.0f} px "
            f"(held-out {wm.val_mean_px:.0f} px)"
        )


class DriftCalibrationSession:
    """Fast 4-point (or 1-point) residual bias/scale recalibration without full retraining."""

    def __init__(
        self,
        profile: CalibrationProfile,
        screen: ScreenInfo,
        num_points: int = 4,
        settle_duration_ms: float = 420.0,
        sample_duration_ms: float = 700.0,
        min_confidence: float = 0.25,
    ) -> None:
        self.profile = profile
        self.screen = screen
        self.settings = CalibrationSettings(
            grid_points=num_points,
            margin_ratio=0.14 if num_points == 4 else 0.06,
            settle_duration_ms=settle_duration_ms,
            sample_duration_ms=sample_duration_ms,
            min_samples_per_target=8,
            target_samples_per_target=16,
        )
        self.targets = generate_calibration_grid(num_points, margin_ratio=self.settings.margin_ratio)
        self.min_confidence = float(min_confidence)
        self.state = CalibrationState.IDLE
        self.current_index = 0
        self._phase_start_ts = 0.0
        self._current_samples: list[np.ndarray] = []
        self._preds: list[np.ndarray] = []
        self._trues: list[tuple[float, float]] = []
        self.anchor_pose: tuple[float, float, float] | None = None
        self.live_head_delta: tuple[float, float] = (0.0, 0.0)
        self.head_warning: str = ""
        self.last_feedback = ""
        self.error_message = ""
        self.before_error_px: float = 0.0
        self.after_error_px: float = 0.0

    @property
    def current_target(self) -> tuple[float, float] | None:
        if 0 <= self.current_index < len(self.targets):
            return self.targets[self.current_index]
        return None

    @property
    def target_progress(self) -> float:
        if self.state != CalibrationState.COLLECTING:
            return 0.0
        return min(1.0, len(self._current_samples) / float(self.settings.target_samples_per_target))

    def settle_progress_at(self, now_ts: float) -> float:
        if self.state != CalibrationState.SETTLING:
            return 1.0
        return min(1.0, max(0.0, (now_ts - self._phase_start_ts) / max(0.05, self.settings.settle_duration_ms / 1000.0)))

    def start(self, now_ts: float) -> None:
        self.current_index = 0
        self._current_samples.clear()
        self._preds.clear()
        self._trues.clear()
        self.anchor_pose = None
        self.state = CalibrationState.SETTLING
        self._phase_start_ts = float(now_ts)
        self.last_feedback = "Quick drift fix — follow the dot with your eyes"

    def cancel(self) -> None:
        self.state = CalibrationState.CANCELLED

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

        if features is not None and features.is_valid and not features.is_blinking and features.confidence >= self.min_confidence:
            self._current_samples.append(np.asarray(features.feature_vector, dtype=np.float64).copy())
            self.last_feedback = f"Quick fix {len(self._current_samples)}/{self.settings.target_samples_per_target}"

        enough = len(self._current_samples) >= self.settings.target_samples_per_target
        time_up = elapsed_ms >= self.settings.sample_duration_ms and len(self._current_samples) >= self.settings.min_samples_per_target
        hard_timeout = elapsed_ms >= 2000.0
        if enough or time_up or hard_timeout:
            kept, _ = mad_filter_samples(self._current_samples, sigma_threshold=2.2)
            if kept:
                mat = np.vstack(kept)
                # Use base (pre-drift) prediction at each target's median feature vector.
                base_pred = np.median(self.profile.model.predict_raw_norm_batch(mat), axis=0)
                self._preds.append(base_pred)
                self._trues.append(self.targets[self.current_index])
            self._current_samples.clear()
            self.current_index += 1
            if self.current_index >= len(self.targets):
                if not self._preds:
                    self.state = CalibrationState.FAILED
                    self.error_message = "Too few valid samples during quick drift fix."
                else:
                    pred_arr = np.vstack(self._preds)
                    true_arr = np.asarray(self._trues, dtype=np.float64)
                    b_norm, a_norm = self.profile.model.apply_drift_correction(pred_arr, true_arr)
                    diag = math.hypot(self.screen.physical_width, self.screen.physical_height) * 0.7071
                    self.before_error_px = b_norm * diag
                    self.after_error_px = a_norm * diag
                    self.state = CalibrationState.COMPLETE
                    self.last_feedback = f"Drift fixed ({self.before_error_px:.0f} → {self.after_error_px:.0f} px)"
            else:
                self.state = CalibrationState.SETTLING
                self._phase_start_ts = now
        return self.state


class CalibrationWindow(QWidget):
    """Fullscreen DPI-aware animated calibration UI with live head-stability guide."""

    calibration_completed = Signal(object)  # CalibrationProfile or DriftCalibrationSession
    calibration_failed = Signal(str)
    calibration_cancelled = Signal()

    def __init__(
        self,
        session: CalibrationSession | DriftCalibrationSession,
        target_screen: QScreen | None = None,
        accent_hex: str = "#D4FF00",
        title_label: str = "EYE68 Calibration",
    ) -> None:
        super().__init__(None)
        self.session = session
        self.title_label = title_label
        self.accent = QColor(accent_hex)
        self._last_ts = 0.0
        self._anim_phase = 0.0
        self._display_pos: QPointF | None = None

        self.setWindowTitle(title_label)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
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
        self._timer.setInterval(16)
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
        if new_state == CalibrationState.COMPLETE:
            payload = self.session.profile if isinstance(self.session, CalibrationSession) else self.session
            self._finish(self.calibration_completed.emit, payload)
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
            alpha = 0.24
            self._display_pos = QPointF(
                self._display_pos.x() + (goal.x() - self._display_pos.x()) * alpha,
                self._display_pos.y() + (goal.y() - self._display_pos.y()) * alpha,
            )
        self.update()

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(14, 16, 20))

        painter.setPen(QColor(180, 188, 198))
        painter.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))
        idx_disp = min(self.session.current_index + 1, len(self.session.targets))
        header = (
            f"{self.title_label}  •  Point {idx_disp}/{len(self.session.targets)}  •  "
            f"{self.session.last_feedback}"
        )
        painter.drawText(QRectF(0, 26, self.width(), 34), Qt.AlignmentFlag.AlignCenter, header)

        # Live head-stability warning banner so user never silently creates a head-driven model.
        if self.session.head_warning:
            warn_rect = QRectF(self.width() * 0.5 - 320, 68, 640, 34)
            painter.setBrush(QColor(120, 38, 28, 220))
            painter.setPen(QPen(QColor(255, 110, 80), 1.5))
            painter.drawRoundedRect(warn_rect, 8.0, 8.0)
            painter.setPen(QColor(255, 220, 210))
            painter.setFont(QFont("Segoe UI", 11, QFont.Weight.DemiBold))
            painter.drawText(warn_rect, Qt.AlignmentFlag.AlignCenter, self.session.head_warning)

        # Subtle top-right head-pose anchor bubble (tiny dot stays inside ring when head is still).
        bx, by = self.width() - 62.0, 58.0
        br = 26.0
        dy, dp = self.session.live_head_delta
        head_bad = bool(self.session.head_warning)
        painter.setBrush(QColor(22, 26, 33, 220))
        painter.setPen(QPen(QColor(255, 110, 80) if head_bad else QColor(110, 125, 140), 1.3))
        painter.drawEllipse(QPointF(bx, by), br, br)
        dx_dot = max(-br + 5, min(br - 5, dy * 1.8))
        dy_dot = max(-br + 5, min(br - 5, -dp * 1.8))
        painter.setBrush(QColor(255, 110, 80) if head_bad else self.accent)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(bx + dx_dot, by + dy_dot), 4.2, 4.2)
        painter.setPen(QColor(130, 140, 152))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(QRectF(bx - 38, by + br + 3, 76, 16), Qt.AlignmentFlag.AlignCenter, "HEAD")

        painter.setPen(QColor(110, 118, 128))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(
            QRectF(0, self.height() - 46, self.width(), 28),
            Qt.AlignmentFlag.AlignCenter,
            "Keep head still & move ONLY your eyes  •  ESC to cancel  •  R to restart",
        )

        # Faint markers for upcoming/completed targets.
        for i, (u, v) in enumerate(self.session.targets):
            if i == self.session.current_index:
                continue
            pt = QPointF(u * self.width(), v * self.height())
            painter.setBrush(QColor(212, 255, 0, 48) if i < self.session.current_index else QColor(255, 255, 255, 24))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(pt, 4.0 if i < self.session.current_index else 3.0, 4.0 if i < self.session.current_index else 3.0)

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
            painter.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 190), 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(pos, outer_r, outer_r)
        elif self.session.state == CalibrationState.COLLECTING:
            ring_r = 22.0 + 3.0 * pulse
            painter.setPen(QPen(QColor(255, 255, 255, 55), 3.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(pos, ring_r, ring_r)
            span = int(-self.session.target_progress * 360.0 * 16.0)
            arc_rect = QRectF(pos.x() - ring_r, pos.y() - ring_r, ring_r * 2.0, ring_r * 2.0)
            painter.setPen(QPen(self.accent, 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(arc_rect, 90 * 16, span)

        dot_r = 6.5 if self.session.state == CalibrationState.COLLECTING else 8.0
        painter.setBrush(self.accent)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(pos, dot_r, dot_r)
        painter.setBrush(QColor(14, 16, 20))
        painter.drawEllipse(pos, 2.2, 2.2)


class _ErrorHeatmapCanvas(QWidget):
    """Paints per-target CV pixel errors across a scaled screen representation."""

    def __init__(self, profile: CalibrationProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.profile = profile
        self.setMinimumSize(480, 270)

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        p.setBrush(QColor(12, 14, 18))
        p.setPen(QPen(QColor(50, 58, 72), 1.5))
        p.drawRoundedRect(rect, 8.0, 8.0)

        p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        for item in self.profile.per_target_errors:
            u = float(item["u"])
            v = float(item["v"])
            err = float(item["cv_error_px"])
            pt = QPointF(rect.left() + u * rect.width(), rect.top() + v * rect.height())
            if err < 85.0:
                col = QColor(110, 235, 110)
            elif err < 155.0:
                col = QColor(245, 210, 75)
            else:
                col = QColor(255, 95, 80)
            rad = max(11.0, min(28.0, 9.0 + err * 0.055))
            fill = QColor(col)
            fill.setAlpha(60)
            p.setBrush(fill)
            p.setPen(QPen(col, 2.0))
            p.drawEllipse(pt, rad, rad)
            p.setPen(col)
            p.drawText(QRectF(pt.x() - 28, pt.y() - 10, 56, 20), Qt.AlignmentFlag.AlignCenter, f"{err:.0f}px")


class CalibrationResultDialog(QDialog):
    """Post-calibration heatmap, model comparison, head-motion coaching, and weak-point retry."""

    ACTION_ACCEPT = 1
    ACTION_RETRY_WEAK = 2
    ACTION_RECALIBRATE_ALL = 3

    def __init__(self, profile: CalibrationProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.profile = profile
        self.chosen_action = self.ACTION_ACCEPT
        self.weak_ids = profile.weak_target_ids()

        self.setWindowTitle(f"EYE68 Calibration Quality — {profile.name}")
        self.resize(680, 540)
        self.setStyleSheet(
            "QDialog { background-color: #101216; color: #E6EBF2; }"
            "QLabel { color: #D8E0EA; }"
            "QPushButton { background-color: #20252F; border: 1px solid #323947; border-radius: 6px; padding: 7px 14px; color: #E6EBF2; font-weight: 600; }"
            "QPushButton#primaryBtn { background-color: #D4FF00; color: #0E1014; border: none; }"
            "QTableWidget { background-color: #14171D; border: 1px solid #262B35; gridline-color: #232832; }"
            "QHeaderView::section { background-color: #1C2029; color: #AEB8C7; border: none; padding: 4px; }"
        )

        layout = QVBoxLayout(self)
        wm = profile.winner_metrics
        title = QLabel(
            f"<b>Profile '{profile.name}'</b> ({profile.grid_points}-pt, {profile.total_samples} samples, backend: {profile.backend_name})<br>"
            f"Winner: <span style='color:#D4FF00'>{wm.display_name}</span> — "
            f"Held-out: <b>{wm.val_mean_px:.1f} px</b> | Leave-target-out CV: <b>{wm.cv_mean_px:.1f} px</b> (p95: {wm.cv_p95_px:.1f} px)"
        )
        title.setWordWrap(True)
        layout.addWidget(title)

        ps = profile.head_pose_spread
        if ps.get("excessive_head_motion") or ps.get("tilted_camera_warning"):
            msgs = []
            if ps.get("excessive_head_motion"):
                msgs.append(
                    f"Head moved significantly (yaw range {ps.get('yaw_range_deg', 0):.0f}°, "
                    f"pitch range {ps.get('pitch_range_deg', 0):.0f}°, "
                    f"rejected {profile.rejected_samples.get('head_motion', 0)} frames). "
                    "Rest your chin lightly and move ONLY your eyes for sharper accuracy!"
                )
            if ps.get("tilted_camera_warning"):
                msgs.append(
                    f"Camera pitch was tilted ({ps.get('mean_pitch_deg', 0):+.0f}°). "
                    "Angle your laptop screen closer to eye level (near 0°)."
                )
            warn = QLabel("⚠ " + " ".join(msgs))
            warn.setWordWrap(True)
            warn.setStyleSheet(
                "background-color: #3A1D18; border: 1px solid #C85C46; border-radius: 6px; padding: 8px; color: #FFD9D0;"
            )
            layout.addWidget(warn)

        layout.addWidget(_ErrorHeatmapCanvas(profile, self), stretch=1)

        legend = QLabel("Heatmap:  <span style='color:#6EEB6E'>● &lt;85 px (great)</span>   <span style='color:#F5D24B'>● 85–155 px (ok)</span>   <span style='color:#FF5F50'>● &gt;155 px (retry recommended)</span>")
        legend.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(legend)

        tbl = QTableWidget(len(profile.model_comparison), 4)
        tbl.setHorizontalHeaderLabels(["Model", "Held-out px", "CV mean px", "CV p95 px"])
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3):
            tbl.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        tbl.verticalHeader().setVisible(False)
        tbl.setMaximumHeight(145)
        for r, m in enumerate(profile.model_comparison):
            prefix = "★ " if m.model_name == profile.model.model_name else "  "
            vals = [f"{prefix}{m.display_name}", f"{m.val_mean_px:.1f}", f"{m.cv_mean_px:.1f}", f"{m.cv_p95_px:.1f}"]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if m.model_name == profile.model.model_name:
                    it.setForeground(QColor("#D4FF00"))
                if c > 0:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                tbl.setItem(r, c, it)
        layout.addWidget(tbl)

        btns = QHBoxLayout()
        btn_recal = QPushButton("Recalibrate All")
        btn_recal.clicked.connect(lambda: self._pick(self.ACTION_RECALIBRATE_ALL))
        btns.addWidget(btn_recal)

        btn_weak = QPushButton(f"Retry {len(self.weak_ids)} Weak Point(s)")
        btn_weak.setEnabled(bool(self.weak_ids))
        btn_weak.clicked.connect(lambda: self._pick(self.ACTION_RETRY_WEAK))
        btns.addWidget(btn_weak)
        btns.addStretch(1)

        btn_ok = QPushButton("Use This Profile")
        btn_ok.setObjectName("primaryBtn")
        btn_ok.clicked.connect(lambda: self._pick(self.ACTION_ACCEPT))
        btns.addWidget(btn_ok)
        layout.addLayout(btns)

    def _pick(self, action: int) -> None:
        self.chosen_action = action
        self.accept()
