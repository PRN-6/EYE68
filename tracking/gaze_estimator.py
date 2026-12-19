"""Modular gaze estimation interface and MediaPipe iris landmark backend.

Defines the ``GazeBackend`` abstract base class so dedicated neural gaze models
such as L2CS-Net (ONNX/PyTorch) can be integrated later without modifying the
calibration, stabilization, overlay, or dashboard modules.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from config.settings import TrackingSettings
from tracking.eye_tracker import BinocularEyeResult
from tracking.face_tracker import FaceDetection
from tracking.head_pose import HeadPose

IRIS_FEATURE_NAMES: tuple[str, ...] = (
    "u_iris",
    "v_corner",
    "v_lid",
    "u_head3d",
    "v_head3d",
    "yaw_rad",
    "pitch_rad",
    "roll_rad",
    "head_cx",
    "head_cy",
    "head_scale",
)


@dataclass(frozen=True)
class GazeFeatures:
    """Output of any GazeBackend for downstream regression or direct mapping."""

    feature_vector: np.ndarray  # 1D float64 array aligned with backend.feature_names
    raw_gaze_x: float  # Screen-facing uncalibrated gaze in approx [-1, 1] (+ right)
    raw_gaze_y: float  # Screen-facing uncalibrated gaze in approx [-1, 1] (+ down)
    confidence: float
    is_valid: bool
    is_blinking: bool
    is_occluded: bool
    backend_name: str
    left_eye_weight: float = 0.5
    right_eye_weight: float = 0.5
    details: dict[str, float] = field(default_factory=dict)


class GazeBackend(ABC):
    """Abstract interface for gaze estimation backends (e.g., Iris Landmarks, L2CS-Net)."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier for this backend (stored in calibration profiles)."""

    @property
    @abstractmethod
    def feature_names(self) -> tuple[str, ...]:
        """Ordered names of elements in ``GazeFeatures.feature_vector``."""

    @abstractmethod
    def estimate(
        self,
        face: FaceDetection,
        head_pose: HeadPose,
        eye_result: BinocularEyeResult,
    ) -> GazeFeatures:
        """Produce normalized gaze features and confidence for one frame."""

    def reset(self) -> None:
        """Optional hook to clear temporal state."""


class IrisLandmarkGazeBackend(GazeBackend):
    """Phase 1 gaze backend using confidence-weighted MediaPipe iris & head pose features."""

    def __init__(self, settings: TrackingSettings) -> None:
        self.settings = settings

    @property
    def name(self) -> str:
        return "iris_landmark_v1"

    @property
    def feature_names(self) -> tuple[str, ...]:
        return IRIS_FEATURE_NAMES

    def estimate(
        self,
        face: FaceDetection,
        head_pose: HeadPose,
        eye_result: BinocularEyeResult,
    ) -> GazeFeatures:
        u = float(eye_result.fused_u)
        v_corner = float(eye_result.fused_v_corner)
        v_lid = float(eye_result.fused_v_lid)
        u_h3 = float(eye_result.fused_u_head3d)
        v_h3 = float(eye_result.fused_v_head3d)

        yaw_r = float(head_pose.yaw_rad)
        pitch_r = float(head_pose.pitch_rad)
        roll_r = float(head_pose.roll_rad)
        head_cx = float(head_pose.center_x - 0.5)
        head_cy = float(head_pose.center_y - 0.5)
        head_scale = float(head_pose.scale - 0.12)

        vec = np.array(
            [
                u,
                v_corner,
                v_lid,
                u_h3,
                v_h3,
                yaw_r,
                pitch_r,
                roll_r,
                head_cx,
                head_cy,
                head_scale,
            ],
            dtype=np.float64,
        )

        # Blend eye-corner and eyelid-referenced vertical estimates for uncalibrated preview.
        v_blend = 0.65 * v_corner + 0.35 * v_lid

        # First-order analytical head-pose compensation for pre-calibration preview.
        if self.settings.use_pose_compensation:
            raw_x = u * 3.8 + yaw_r * 1.15
            raw_y = (v_blend + 0.08) * 5.2 - pitch_r * 1.25
        else:
            raw_x = u * 3.8
            raw_y = (v_blend + 0.08) * 5.2

        # Keep pre-calibration estimate bounded cleanly around [-1.2, 1.2].
        raw_x = float(np.clip(raw_x, -1.2, 1.2))
        raw_y = float(np.clip(raw_y, -1.2, 1.2))

        finite = bool(np.all(np.isfinite(vec)))
        is_valid = bool(
            finite
            and not eye_result.is_blinking
            and not eye_result.is_occluded
            and eye_result.confidence >= self.settings.min_gaze_confidence
        )

        return GazeFeatures(
            feature_vector=vec,
            raw_gaze_x=raw_x,
            raw_gaze_y=raw_y,
            confidence=eye_result.confidence,
            is_valid=is_valid,
            is_blinking=eye_result.is_blinking,
            is_occluded=eye_result.is_occluded,
            backend_name=self.name,
            left_eye_weight=eye_result.left_weight,
            right_eye_weight=eye_result.right_weight,
            details={
                "u_iris": u,
                "v_corner": v_corner,
                "v_lid": v_lid,
                "u_head3d": u_h3,
                "v_head3d": v_h3,
                "mean_ear": eye_result.mean_ear,
            },
        )


BackendFactory = Callable[[TrackingSettings], GazeBackend]

_BACKEND_REGISTRY: dict[str, BackendFactory] = {
    "iris_landmark_v1": IrisLandmarkGazeBackend,
}


def register_gaze_backend(name: str, factory: BackendFactory) -> None:
    """Register a custom gaze backend (for example, an L2CS-Net plugin)."""
    _BACKEND_REGISTRY[name] = factory


def available_gaze_backends() -> list[str]:
    return sorted(_BACKEND_REGISTRY.keys())


def create_gaze_backend(name: str, settings: TrackingSettings) -> GazeBackend:
    if name not in _BACKEND_REGISTRY:
        raise ValueError(
            f"Unknown gaze backend '{name}'. Available: {available_gaze_backends()}"
        )
    return _BACKEND_REGISTRY[name](settings)
