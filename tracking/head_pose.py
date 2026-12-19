"""Head pose estimation (yaw, pitch, roll, 3D position, and velocity).

Uses MediaPipe's canonical 4x4 facial transformation matrix when available, with
a geometric OpenCV solvePnP fallback using 6 anthropometric facial landmarks.

Coordinate convention (screen-facing user frame):
- yaw_deg > 0   : user turns head toward their right (screen right edge)
- pitch_deg > 0 : user tilts head up (top of screen)
- roll_deg > 0  : user tilts head clockwise from their view (right ear down)
- center_x      : normalized horizontal face position in [0, 1], increasing toward screen right
- center_y      : normalized vertical face position in [0, 1], increasing downward
- scale         : inter-ocular distance normalized by frame width (proxy for proximity)
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from tracking.face_tracker import FaceDetection

# Anthropometric canonical 3D face reference points (mm-ish right-handed coordinates:
# +X toward image-right / subject left, +Y down, +Z into scene away from camera — matching OpenCV).
_PNP_LANDMARK_INDICES = (1, 152, 33, 263, 61, 291)
_PNP_MODEL_POINTS = np.array(
    [
        [0.0, 0.0, 0.0],  # Nose tip (1)
        [0.0, 96.0, 14.0],  # Chin (152)
        [-45.0, -34.0, 32.0],  # Subject right eye outer corner (33, image-left)
        [45.0, -34.0, 32.0],  # Subject left eye outer corner (263, image-right)
        [-30.0, 40.0, 24.0],  # Subject right mouth corner (61, image-left)
        [30.0, 40.0, 24.0],  # Subject left mouth corner (291, image-right)
    ],
    dtype=np.float64,
)

# MediaPipe canonical landmarks for inter-ocular distance and face anchor.
_RIGHT_EYE_OUTER = 33
_LEFT_EYE_OUTER = 263
_NOSE_TIP = 1


@dataclass(frozen=True)
class HeadPose:
    yaw_deg: float
    pitch_deg: float
    roll_deg: float
    tx: float
    ty: float
    tz: float
    center_x: float
    center_y: float
    scale: float
    angular_speed_deg_s: float
    shift_speed_per_s: float
    source: str
    rotation_matrix: np.ndarray  # (3, 3) float64

    @property
    def yaw_rad(self) -> float:
        return math.radians(self.yaw_deg)

    @property
    def pitch_rad(self) -> float:
        return math.radians(self.pitch_deg)

    @property
    def roll_rad(self) -> float:
        return math.radians(self.roll_deg)


def _rotation_to_euler_screen(rot: np.ndarray, is_mediapipe_frame: bool) -> tuple[float, float, float]:
    """Convert a 3x3 rotation matrix to (yaw_deg, pitch_deg, roll_deg) in screen-facing convention.

    In MediaPipe's canonical face frame: +X = subject left (image right), +Y = up, +Z = out of face.
    In OpenCV's solvePnP frame: +X = image right, +Y = down, +Z = into face (away from camera).
    """
    r = np.asarray(rot, dtype=np.float64)
    # Extract face forward vector in camera coordinates.
    if is_mediapipe_frame:
        # MediaPipe camera space: +X right, +Y up, +Z out toward viewer.
        # Face forward is +Z column; when neutral it points along (0, 0, +1).
        fx, fy, fz = float(r[0, 2]), float(r[1, 2]), float(r[2, 2])
        # Turning head toward screen-right moves nose toward image-left (fx < 0).
        yaw_deg = math.degrees(math.atan2(-fx, max(abs(fz), 1e-6)))
        # Tilting head up raises nose (fy > 0).
        pitch_deg = math.degrees(math.atan2(fy, math.hypot(fx, fz)))
        # Face up axis is +Y column; tilting right ear down rotates top of head toward image-left (ux < 0).
        ux, uy = float(r[0, 1]), float(r[1, 1])
        roll_deg = math.degrees(math.atan2(-ux, max(abs(uy), 1e-6)))
    else:
        # OpenCV camera space: +X right, +Y down, +Z into scene.
        # Model +Z points into face, so outward face normal is -Z column.
        fx, fy, fz = float(-r[0, 2]), float(-r[1, 2]), float(-r[2, 2])
        yaw_deg = math.degrees(math.atan2(-fx, max(abs(fz), 1e-6)))
        # In OpenCV +Y is down, so tilting head up makes fy < 0.
        pitch_deg = math.degrees(math.atan2(-fy, math.hypot(fx, fz)))
        # Model +Y is down; tilting right ear down moves forehead to image-left, chin to image-right.
        dx, dy = float(r[0, 1]), float(r[1, 1])
        roll_deg = math.degrees(math.atan2(dx, max(abs(dy), 1e-6)))
    return yaw_deg, pitch_deg, roll_deg


def estimate_head_pose_pnp(face: FaceDetection) -> tuple[float, float, float, float, float, float, np.ndarray]:
    """Fallback 6-point solvePnP pose estimator."""
    w, h = float(face.frame_width), float(face.frame_height)
    image_points = face.landmarks_px[list(_PNP_LANDMARK_INDICES), :2].astype(np.float64)
    focal = w
    camera_matrix = np.array(
        [[focal, 0.0, w * 0.5], [0.0, focal, h * 0.5], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )
    dist_coeffs = np.zeros((4, 1), dtype=np.float64)
    ok, rvec, tvec = cv2.solvePnP(
        _PNP_MODEL_POINTS,
        image_points,
        camera_matrix,
        dist_coeffs,
        flags=cv2.SOLVEPNP_ITERATIVE,
    )
    if not ok:
        return 0.0, 0.0, 0.0, 0.0, 0.0, 50.0, np.eye(3, dtype=np.float64)
    rmat, _ = cv2.Rodrigues(rvec)
    yaw, pitch, roll = _rotation_to_euler_screen(rmat, is_mediapipe_frame=False)
    # Convert arbitrary model mm to cm-ish units.
    return yaw, pitch, roll, float(tvec[0, 0]) * 0.1, float(tvec[1, 0]) * 0.1, float(tvec[2, 0]) * 0.1, rmat


class HeadPoseEstimator:
    """Estimates 3D head pose and frame-to-frame head movement speeds."""

    def __init__(self) -> None:
        self._prev_pose: tuple[float, float, float, float, float, float] | None = None
        self._prev_ts: float | None = None

    def reset(self) -> None:
        self._prev_pose = None
        self._prev_ts = None

    def estimate(self, face: FaceDetection) -> HeadPose:
        if face.transformation_matrix is not None:
            mat = face.transformation_matrix
            rmat = mat[:3, :3]
            yaw, pitch, roll = _rotation_to_euler_screen(rmat, is_mediapipe_frame=True)
            tx, ty, tz = float(mat[0, 3]), float(mat[1, 3]), float(mat[2, 3])
            source = "matrix"
        else:
            yaw, pitch, roll, tx, ty, tz, rmat = estimate_head_pose_pnp(face)
            source = "pnp"

        # Compute normalized screen-facing face anchor and scale (inter-ocular distance / width).
        p_r = face.landmarks_norm[_RIGHT_EYE_OUTER, :2]
        p_l = face.landmarks_norm[_LEFT_EYE_OUTER, :2]
        nose = face.landmarks_norm[_NOSE_TIP, :2]
        eye_mid_x = 0.5 * (float(p_r[0]) + float(p_l[0]))
        eye_mid_y = 0.5 * (float(p_r[1]) + float(p_l[1]))
        # Screen-facing center_x: moving right in front of the laptop webcam lowers unflipped x.
        center_x = 1.0 - (0.6 * eye_mid_x + 0.4 * float(nose[0]))
        center_y = 0.6 * eye_mid_y + 0.4 * float(nose[1])

        pr_px = face.landmarks_px[_RIGHT_EYE_OUTER, :2]
        pl_px = face.landmarks_px[_LEFT_EYE_OUTER, :2]
        iod_px = float(np.linalg.norm(pl_px - pr_px))
        scale = iod_px / max(1.0, float(face.frame_width))

        ang_speed = 0.0
        shift_speed = 0.0
        ts = float(face.timestamp_sec)
        if self._prev_pose is not None and self._prev_ts is not None:
            dt = ts - self._prev_ts
            if 1e-3 < dt < 0.75:
                pyaw, ppitch, proll, pcx, pcy, pscale = self._prev_pose
                d_ang = math.sqrt((yaw - pyaw) ** 2 + (pitch - ppitch) ** 2 + (roll - proll) ** 2)
                d_shift = math.sqrt((center_x - pcx) ** 2 + (center_y - pcy) ** 2 + (scale - pscale) ** 2)
                ang_speed = d_ang / dt
                shift_speed = d_shift / dt

        self._prev_pose = (yaw, pitch, roll, center_x, center_y, scale)
        self._prev_ts = ts

        return HeadPose(
            yaw_deg=yaw,
            pitch_deg=pitch,
            roll_deg=roll,
            tx=tx,
            ty=ty,
            tz=tz,
            center_x=center_x,
            center_y=center_y,
            scale=scale,
            angular_speed_deg_s=ang_speed,
            shift_speed_per_s=shift_speed,
            source=source,
            rotation_matrix=rmat.copy(),
        )
