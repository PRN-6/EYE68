"""Modular gaze estimation interface, Iris+Blendshape backend, and MobileOne-S0 ONNX backend.

Both backends emit ``GazeFeatures`` aligned with ``feature_names`` so calibration,
regression, stabilization, overlay, and dashboard modules stay backend-agnostic.
"""

from __future__ import annotations

import logging
import math
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable

import cv2
import numpy as np

from config.settings import TrackingSettings
from tracking.eye_tracker import BinocularEyeResult
from tracking.face_tracker import FaceDetection
from tracking.head_pose import HeadPose

logger = logging.getLogger(__name__)

# Upgraded landmark feature vector: adds MediaPipe CNN eyeLook* blendshapes at zero extra cost.
IRIS_FEATURE_NAMES: tuple[str, ...] = (
    "u_iris",
    "v_corner",
    "v_lid",
    "u_head3d",
    "v_head3d",
    "bs_look_x",
    "bs_look_y",
    "bs_look_up",
    "bs_look_down",
    "yaw_rad",
    "pitch_rad",
    "roll_rad",
    "head_cx",
    "head_cy",
    "head_scale",
)

# Hybrid neural + landmark + blendshape feature vector (MobileOne-S0 Gaze360 ONNX + MediaPipe).
HYBRID_NN_FEATURE_NAMES: tuple[str, ...] = (
    "nn_gx",
    "nn_gy",
    "nn_yaw",
    "nn_pitch",
    "u_iris",
    "v_corner",
    "v_lid",
    "u_head3d",
    "v_head3d",
    "bs_look_x",
    "bs_look_y",
    "bs_look_up",
    "bs_look_down",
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
    """Abstract interface for gaze estimation backends (e.g., Iris Landmarks, MobileOne ONNX)."""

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

    def close(self) -> None:
        """Optional hook to release native inference sessions."""


def _iris_and_pose_values(
    head_pose: HeadPose,
    eye_result: BinocularEyeResult,
) -> tuple[list[float], float, float]:
    u = float(eye_result.fused_u)
    v_corner = float(eye_result.fused_v_corner)
    v_lid = float(eye_result.fused_v_lid)
    u_h3 = float(eye_result.fused_u_head3d)
    v_h3 = float(eye_result.fused_v_head3d)
    bs_x = float(eye_result.fused_bs_look_x)
    bs_y = float(eye_result.fused_bs_look_y)
    bs_up = float(eye_result.fused_bs_look_up)
    bs_down = float(eye_result.fused_bs_look_down)

    yaw_r = float(head_pose.yaw_rad)
    pitch_r = float(head_pose.pitch_rad)
    roll_r = float(head_pose.roll_rad)
    head_cx = float(head_pose.center_x - 0.5)
    head_cy = float(head_pose.center_y - 0.5)
    head_scale = float(head_pose.scale - 0.12)

    vals = [
        u,
        v_corner,
        v_lid,
        u_h3,
        v_h3,
        bs_x,
        bs_y,
        bs_up,
        bs_down,
        yaw_r,
        pitch_r,
        roll_r,
        head_cx,
        head_cy,
        head_scale,
    ]
    return vals, bs_x, bs_y


class IrisLandmarkGazeBackend(GazeBackend):
    """Landmark + MediaPipe eyeLook* blendshape gaze backend (zero extra CNN cost)."""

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
        vals, bs_x, bs_y = _iris_and_pose_values(head_pose, eye_result)
        vec = np.asarray(vals, dtype=np.float64)

        u = float(eye_result.fused_u)
        v_corner = float(eye_result.fused_v_corner)
        v_lid = float(eye_result.fused_v_lid)
        yaw_r = float(head_pose.yaw_rad)
        pitch_r = float(head_pose.pitch_rad)

        v_blend = 0.55 * v_corner + 0.25 * v_lid + 0.20 * bs_y * 0.22
        u_blend = 0.78 * u + 0.22 * bs_x * 0.25
        if self.settings.use_pose_compensation:
            raw_x = u_blend * 3.8 + yaw_r * 1.15
            raw_y = (v_blend + 0.08) * 5.2 - pitch_r * 1.25
        else:
            raw_x = u_blend * 3.8
            raw_y = (v_blend + 0.08) * 5.2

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
                "bs_look_x": bs_x,
                "bs_look_y": bs_y,
                "mean_ear": eye_result.mean_ear,
            },
        )


def _softmax_rows(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits, axis=1, keepdims=True)
    e = np.exp(shifted)
    return e / np.sum(e, axis=1, keepdims=True)


def _decode_gaze360_bins(
    yaw_logits: np.ndarray,
    pitch_logits: np.ndarray,
    idx_tensor: np.ndarray,
    binwidth: float = 4.0,
    angle_offset: float = 180.0,
) -> tuple[float, float]:
    """Decode L2CS/MobileGaze 90-bin classification logits into (yaw_rad, pitch_rad)."""
    yp = _softmax_rows(yaw_logits)
    pp = _softmax_rows(pitch_logits)
    yaw_deg = float(np.sum(yp * idx_tensor, axis=1)[0]) * binwidth - angle_offset
    pitch_deg = float(np.sum(pp * idx_tensor, axis=1)[0]) * binwidth - angle_offset
    return math.radians(yaw_deg), math.radians(pitch_deg)


def _crop_face_for_nn(face: FaceDetection) -> np.ndarray | None:
    """Crop padded, mirrored face bounding box matching Gaze360 ONNX expectations."""
    frame = face.frame_bgr
    if frame is None or frame.size == 0:
        return None
    h, w = frame.shape[:2]
    xs = face.landmarks_px[:468, 0]
    ys = face.landmarks_px[:468, 1]
    x_min, x_max = float(np.min(xs)), float(np.max(xs))
    y_min, y_max = float(np.min(ys)), float(np.max(ys))
    bw = max(16.0, x_max - x_min)
    bh = max(16.0, y_max - y_min)
    pad_x = bw * 0.22
    pad_y_top = bh * 0.28
    pad_y_bot = bh * 0.18
    cx1 = max(0, int(round(x_min - pad_x)))
    cy1 = max(0, int(round(y_min - pad_y_top)))
    cx2 = min(w, int(round(x_max + pad_x)))
    cy2 = min(h, int(round(y_max + pad_y_bot)))
    if (cx2 - cx1) < 24 or (cy2 - cy1) < 24:
        return None
    # Flip horizontally to match mirrored webcam orientation expected by yakhyo/gaze-estimation.
    return cv2.flip(frame[cy1:cy2, cx1:cx2], 1)


class MobileOneGazeHybridBackend(GazeBackend):
    """Offline MobileOne-S0 Gaze360 ONNX + MediaPipe iris + eyeLook* hybrid gaze backend.

    Fuses global 3D neural gaze angles (strong vertical, corner, head-motion, and glasses
    robustness) with fine iris landmarks and CNN blendshapes so regression learns the
    optimal personalized mix per user.
    """

    _MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    _STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

    def __init__(self, settings: TrackingSettings) -> None:
        import onnxruntime as ort

        self.settings = settings
        model_path = settings.resolved_gaze_onnx_path()
        if not model_path.is_file():
            raise FileNotFoundError(
                f"MobileOne gaze ONNX model not found at '{model_path}'. "
                "Re-run setup.bat to download mobileone_s0_gaze.onnx."
            )

        so = ort.SessionOptions()
        so.intra_op_num_threads = 4
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._session = ort.InferenceSession(
            str(model_path),
            sess_options=so,
            providers=["CPUExecutionProvider"],
        )
        inp = self._session.get_inputs()[0]
        self._input_name = inp.name
        shape = inp.shape
        h_in = int(shape[2]) if len(shape) >= 4 and isinstance(shape[2], int) else 448
        w_in = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) else 448
        self._input_size = (w_in, h_in)
        self._output_names = [o.name for o in self._session.get_outputs()]
        self._idx_tensor = np.arange(90, dtype=np.float32)
        self._last_nn_ms: float = 0.0
        self._last_nn_pred: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        logger.info("Initialized MobileOneGazeHybridBackend from %s (input=%s)", model_path, self._input_size)

    @property
    def name(self) -> str:
        return "mobileone_hybrid_v1"

    @property
    def feature_names(self) -> tuple[str, ...]:
        return HYBRID_NN_FEATURE_NAMES

    @property
    def last_nn_inference_ms(self) -> float:
        return self._last_nn_ms

    def reset(self) -> None:
        self._last_nn_pred = (0.0, 0.0, 0.0, 0.0)

    def _run_nn(self, face: FaceDetection) -> tuple[float, float, float, float] | None:
        crop = _crop_face_for_nn(face)
        if crop is None:
            return None

        t0 = time.perf_counter()
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, self._input_size, interpolation=cv2.INTER_LINEAR)
        img = resized.astype(np.float32) * (1.0 / 255.0)
        img = (img - self._MEAN) / self._STD
        inp = np.expand_dims(np.transpose(img, (2, 0, 1)), axis=0).astype(np.float32)

        outs = self._session.run(self._output_names, {self._input_name: inp})
        nn_yaw, nn_pitch = _decode_gaze360_bins(outs[0], outs[1], self._idx_tensor)
        # Matching yakhyo/gaze-estimation draw_gaze() screen-facing convention (+x right, +y down).
        nn_gx = float(-math.sin(nn_yaw) * math.cos(nn_pitch))
        nn_gy = float(-math.sin(nn_pitch))
        self._last_nn_ms = (time.perf_counter() - t0) * 1000.0
        self._last_nn_pred = (nn_gx, nn_gy, nn_yaw, nn_pitch)
        return self._last_nn_pred

    def estimate(
        self,
        face: FaceDetection,
        head_pose: HeadPose,
        eye_result: BinocularEyeResult,
    ) -> GazeFeatures:
        # Skip heavy CNN inference during blinks (output cursor is frozen anyway).
        self._last_nn_ms = 0.0
        prediction = None
        if not eye_result.is_blinking and not eye_result.is_occluded:
            prediction = self._run_nn(face)
        nn_gx, nn_gy, nn_yaw, nn_pitch = prediction or self._last_nn_pred

        tail_vals, bs_x, bs_y = _iris_and_pose_values(head_pose, eye_result)
        vec = np.asarray([nn_gx, nn_gy, nn_yaw, nn_pitch, *tail_vals], dtype=np.float64)

        raw_x = float(np.clip(nn_gx * 1.9, -1.2, 1.2))
        raw_y = float(np.clip(nn_gy * 2.1, -1.2, 1.2))

        finite = bool(np.all(np.isfinite(vec)))
        is_valid = bool(
            finite and prediction is not None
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
                "nn_gx": nn_gx,
                "nn_gy": nn_gy,
                "nn_yaw_deg": math.degrees(nn_yaw),
                "nn_pitch_deg": math.degrees(nn_pitch),
                "nn_ms": self._last_nn_ms,
                "u_iris": eye_result.fused_u,
                "v_corner": eye_result.fused_v_corner,
                "bs_look_x": bs_x,
                "bs_look_y": bs_y,
                "mean_ear": eye_result.mean_ear,
            },
        )

    def close(self) -> None:
        self._session = None


BackendFactory = Callable[[TrackingSettings], GazeBackend]

_BACKEND_REGISTRY: dict[str, BackendFactory] = {
    "iris_landmark_v1": IrisLandmarkGazeBackend,
    "mobileone_hybrid_v1": MobileOneGazeHybridBackend,
}


def register_gaze_backend(name: str, factory: BackendFactory) -> None:
    """Register a custom gaze backend plugin."""
    _BACKEND_REGISTRY[name] = factory


def available_gaze_backends() -> list[str]:
    return sorted(_BACKEND_REGISTRY.keys())


def resolve_backend_name(requested: str, settings: TrackingSettings) -> str:
    """Resolve ``'auto'`` to MobileOne hybrid ONNX when model asset exists, else iris+blendshapes."""
    req = (requested or "auto").strip()
    if req == "auto":
        if settings.resolved_gaze_onnx_path().is_file():
            try:
                import onnxruntime  # noqa: F401

                return "mobileone_hybrid_v1"
            except ImportError:
                pass
        return "iris_landmark_v1"
    return req


def create_gaze_backend(name: str, settings: TrackingSettings) -> GazeBackend:
    resolved = resolve_backend_name(name, settings)
    if resolved not in _BACKEND_REGISTRY:
        raise ValueError(
            f"Unknown gaze backend '{resolved}'. Available: {available_gaze_backends()}"
        )
    if resolved == "mobileone_hybrid_v1" and name == "auto":
        try:
            return _BACKEND_REGISTRY[resolved](settings)
        except Exception as exc:
            logger.warning("MobileOne hybrid backend failed to load (%s); falling back to iris_landmark_v1", exc)
            return IrisLandmarkGazeBackend(settings)
    return _BACKEND_REGISTRY[resolved](settings)
