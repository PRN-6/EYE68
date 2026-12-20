"""Eye landmark geometry, iris extraction, blink/occlusion detection, and binocular fusion.

All landmark indices are verified against MediaPipe FaceLandmarksConnections:
- Subject's anatomical RIGHT eye (image-left on unflipped camera frame):
    corners 33 (outer), 133 (inner); iris center 468, rim [469, 470, 471, 472]
- Subject's anatomical LEFT eye (image-right on unflipped camera frame):
    corners 362 (inner), 263 (outer); iris center 473, rim [474, 475, 476, 477]

Output gaze coordinates use the screen-facing convention:
- u > 0 : looking toward screen right
- v > 0 : looking downward
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from config.settings import TrackingSettings
from tracking.face_tracker import FaceDetection
from tracking.head_pose import HeadPose

# Verified contour order (closed loop) for clean drawing & geometry.
RIGHT_EYE_CONTOUR = (33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246)
LEFT_EYE_CONTOUR = (362, 382, 381, 380, 374, 373, 390, 249, 263, 466, 388, 387, 386, 385, 384, 398)

RIGHT_EYE_SPEC = {
    "side": "right",
    "outer": 33,
    "inner": 133,
    "contour": RIGHT_EYE_CONTOUR,
    "vert_pairs": ((159, 145), (158, 153), (160, 144)),
    "upper": (158, 159, 160),
    "lower": (153, 145, 144),
    "iris_center": 468,
    "iris_rim": (469, 470, 471, 472),
    "blink_blendshape": "eyeBlinkRight",
    "look_in": "eyeLookInRight",
    "look_out": "eyeLookOutRight",
    "look_up": "eyeLookUpRight",
    "look_down": "eyeLookDownRight",
    "look_out_is_screen_right": True,
}

LEFT_EYE_SPEC = {
    "side": "left",
    "outer": 263,
    "inner": 362,
    "contour": LEFT_EYE_CONTOUR,
    "vert_pairs": ((386, 374), (385, 380), (387, 373)),
    "upper": (385, 386, 387),
    "lower": (380, 374, 373),
    "iris_center": 473,
    "iris_rim": (474, 475, 476, 477),
    "blink_blendshape": "eyeBlinkLeft",
    "look_in": "eyeLookInLeft",
    "look_out": "eyeLookOutLeft",
    "look_up": "eyeLookUpLeft",
    "look_down": "eyeLookDownLeft",
    "look_out_is_screen_right": False,
}


@dataclass(frozen=True)
class EyeMetrics:
    side: str
    iris_center_px: tuple[float, float]
    iris_rim_px: np.ndarray  # (4, 2) float32
    contour_px: np.ndarray  # (16, 2) float32
    outer_corner_px: tuple[float, float]
    inner_corner_px: tuple[float, float]
    eye_width_px: float
    eye_height_px: float
    ear: float
    blink_blendshape: float
    iris_diameter_px: float
    iris_width_ratio: float
    iris_circularity: float
    u_iris: float  # screen-facing normalized horizontal iris offset (+ right)
    v_corner: float  # vertical offset relative to eye-corner midline (+ down)
    v_lid: float  # vertical offset relative to eyelid midpoint (+ down)
    u_head3d: float  # head-canonical horizontal iris offset (+ right)
    v_head3d: float  # head-canonical vertical iris offset (+ down)
    is_blinking: bool
    is_occluded: bool
    confidence: float
    bs_look_x: float = 0.0  # MediaPipe blendshape horizontal gaze (+ screen right)
    bs_look_y: float = 0.0  # MediaPipe blendshape vertical gaze (+ down)
    bs_look_up: float = 0.0
    bs_look_down: float = 0.0


@dataclass(frozen=True)
class BinocularEyeResult:
    left: EyeMetrics
    right: EyeMetrics
    fused_u: float
    fused_v_corner: float
    fused_v_lid: float
    fused_u_head3d: float
    fused_v_head3d: float
    left_weight: float
    right_weight: float
    mean_ear: float
    is_blinking: bool
    is_occluded: bool
    confidence: float
    fused_bs_look_x: float = 0.0
    fused_bs_look_y: float = 0.0
    fused_bs_look_up: float = 0.0
    fused_bs_look_down: float = 0.0


def _clamp01(v: float) -> float:
    return min(max(v, 0.0), 1.0)


def _refine_iris_center_subpixel(
    frame_bgr: np.ndarray | None,
    iris_center: np.ndarray,
    iris_diam: float,
    eye_width: float,
) -> np.ndarray:
    """Bounded Timm & Barth gradient-dot-product sub-pixel pupil center refinement.

    Only applies a small conservative nudge (<= 1.8 px) blended with MediaPipe's iris
    center so specular glare on eyeglasses cannot pull tracking off the iris.
    """
    if frame_bgr is None or eye_width < 28.0 or iris_diam < 6.0:
        return iris_center

    h, w = frame_bgr.shape[:2]
    half = int(max(8, min(22, round(iris_diam * 0.90))))
    cx_i, cy_i = int(round(iris_center[0])), int(round(iris_center[1]))
    x1, y1 = max(0, cx_i - half), max(0, cy_i - half)
    x2, y2 = min(w, cx_i + half + 1), min(h, cy_i + half + 1)
    if (x2 - x1) < 11 or (y2 - y1) < 11:
        return iris_center

    roi_gray = cv2.cvtColor(frame_bgr[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    roi_gray = cv2.GaussianBlur(roi_gray, (3, 3), 0.7).astype(np.float32)

    gx = cv2.Sobel(roi_gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(roi_gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.hypot(gx, gy)
    mag_max = float(mag.max())
    if mag_max < 15.0:
        return iris_center
    # Threshold relative to peak edge gradient so clean sclera-iris rings always select properly
    # even when the dark iris edge occupies < 20% of the ROI area.
    mag_thresh = max(10.0, mag_max * 0.28)
    mask = mag >= mag_thresh
    if int(np.sum(mask)) < 8:
        return iris_center

    gxn = (gx[mask] / (mag[mask] + 1e-5))
    gyn = (gy[mask] / (mag[mask] + 1e-5))
    py_idx, px_idx = np.where(mask)
    px_f = px_idx.astype(np.float32)
    py_f = py_idx.astype(np.float32)

    # Search integer offsets in [-3, 3] around MediaPipe's landmark center.
    local_cx = float(iris_center[0] - x1)
    local_cy = float(iris_center[1] - y1)
    # Score the complete search grid in one batch. Only vote for edges near
    # the expected iris/pupil, not remote lashes, eyeglass frames or eyebrows.
    cand_offsets = np.arange(-3, 4, dtype=np.float32)
    rx = px_f[None, None, :] - (local_cx + cand_offsets[None, :, None])
    ry = py_f[None, None, :] - (local_cy + cand_offsets[:, None, None])
    r2 = rx * rx + ry * ry
    radial = (r2 >= (0.13 * iris_diam) ** 2) & (r2 <= (0.68 * iris_diam) ** 2)
    dots = np.maximum(rx * gxn + ry * gyn, 0.0)
    votes = radial * dots ** 2 / np.maximum(r2, 1e-4)
    scores = votes.mean(axis=2)
    bi, bj = np.unravel_index(int(np.argmax(scores)), scores.shape)
    peak = float(scores[bi, bj])
    if peak < 0.12 or bi in (0, 6) or bj in (0, 6):
        return iris_center

    # Require support on opposite sides. A single eyelid edge can otherwise
    # give a strong peak even when the image contains no usable pupil.
    supported = votes[bi, bj] > 0.60
    dx, dy = rx[0, bj, supported], ry[bi, 0, supported]
    radius = iris_diam * 0.12
    if min(np.count_nonzero(side) for side in
           (dx < -radius, dx > radius, dy < -radius, dy > radius)) < 2:
        return iris_center

    # Parabolic sub-pixel interpolation around the best integer offset.
    sub_x = float(cand_offsets[bj])
    sub_y = float(cand_offsets[bi])
    if 0 < bj < 6:
        denom = scores[bi, bj - 1] - 2.0 * peak + scores[bi, bj + 1]
        if abs(denom) > 1e-5:
            sub_x += float(np.clip(0.5 * (scores[bi, bj - 1] - scores[bi, bj + 1]) / denom, -0.5, 0.5))
    if 0 < bi < 6:
        denom = scores[bi - 1, bj] - 2.0 * peak + scores[bi + 1, bj]
        if abs(denom) > 1e-5:
            sub_y += float(np.clip(0.5 * (scores[bi - 1, bj] - scores[bi + 1, bj]) / denom, -0.5, 0.5))

    # Clamp maximum shift to 1.8 px and gently blend with MediaPipe's landmark center.
    shift_norm = math.hypot(sub_x, sub_y)
    if shift_norm > 1.8:
        sub_x *= 1.8 / shift_norm
        sub_y *= 1.8 / shift_norm

    return iris_center + 0.35 * np.array([sub_x, sub_y], dtype=np.float64)


def _compute_eye_metrics(
    face: FaceDetection,
    spec: dict,
    settings: TrackingSettings,
    prev_blinking: bool,
    inv_rot_mp: np.ndarray | None,
) -> EyeMetrics:
    lms_px = face.landmarks_px
    p_outer = lms_px[spec["outer"], :2].astype(np.float64)
    p_inner = lms_px[spec["inner"], :2].astype(np.float64)

    # Orient local horizontal basis from image-left corner to image-right corner consistently.
    if p_outer[0] <= p_inner[0]:
        p_left, p_right = p_outer, p_inner
    else:
        p_left, p_right = p_inner, p_outer

    eye_vec = p_right - p_left
    eye_width = float(np.linalg.norm(eye_vec))
    safe_width = max(eye_width, 1e-4)
    e_x = eye_vec / safe_width
    # Perpendicular pointing downward in image coordinates (y increases downward).
    e_y = np.array([-e_x[1], e_x[0]], dtype=np.float64)
    if e_y[1] < 0.0:
        e_y = -e_y
    eye_origin = 0.5 * (p_left + p_right)

    # Vertical aperture / EAR across 3 vertical eyelid pairs.
    vert_dists = [
        abs(float(np.dot(lms_px[l, :2] - lms_px[u, :2], e_y)))
        for u, l in spec["vert_pairs"]
    ]
    eye_height = float(np.mean(vert_dists))
    ear = eye_height / safe_width

    upper_mid = np.mean(lms_px[list(spec["upper"]), :2], axis=0).astype(np.float64)
    lower_mid = np.mean(lms_px[list(spec["lower"]), :2], axis=0).astype(np.float64)
    lid_center = 0.5 * (upper_mid + lower_mid)
    lid_height = max(float(np.dot(lower_mid - upper_mid, e_y)), 1e-4)

    # Robust iris center combining dedicated center landmark with mean of 4 rim landmarks.
    iris_c_raw = lms_px[spec["iris_center"], :2].astype(np.float64)
    iris_rim = lms_px[list(spec["iris_rim"]), :2].astype(np.float64)
    rim_centroid = np.mean(iris_rim, axis=0)
    iris_center = 0.58 * iris_c_raw + 0.42 * rim_centroid

    # Opposite rim diameters detect perspective squash, blink occlusion, or bad tracking.
    d1 = float(np.linalg.norm(iris_rim[0] - iris_rim[2]))
    d2 = float(np.linalg.norm(iris_rim[1] - iris_rim[3]))
    iris_diam = 0.5 * (d1 + d2)

    # Blink hysteresis using both geometric EAR and MediaPipe blendshape probability.
    blink_bs = float(face.blendshapes.get(spec["blink_blendshape"], 0.0))
    if prev_blinking:
        is_blinking = (ear < settings.blink_open_ear) or (blink_bs > settings.blink_blendshape_open)
    else:
        is_blinking = (ear < settings.blink_close_ear) or (blink_bs > settings.blink_blendshape_close)

    # Optional bounded sub-pixel pupil center refinement on full-res eye ROI when eye is open.
    if settings.use_subpixel_pupil_refinement and not is_blinking and face.frame_bgr is not None:
        iris_center = _refine_iris_center_subpixel(face.frame_bgr, iris_center, iris_diam, eye_width)

    iris_width_ratio = iris_diam / safe_width
    iris_circularity = min(d1, d2) / max(d1, d2, 1e-4)
    center_disagreement = float(np.linalg.norm(iris_c_raw - rim_centroid)) / max(iris_diam, 1e-4)

    # Image-space normalized iris offsets; negate horizontal axis so +u points screen-right.
    rel_corner = iris_center - eye_origin
    u_image = float(np.dot(rel_corner, e_x)) / safe_width
    u_iris = -u_image
    v_corner = float(np.dot(rel_corner, e_y)) / safe_width

    rel_lid = iris_center - lid_center
    v_lid = float(np.dot(rel_lid, e_y)) / max(lid_height, safe_width * 0.14)

    # MediaPipe CNN eyeLook* blendshapes (0 ms extra inference cost!).
    bs_in = float(face.blendshapes.get(spec["look_in"], 0.0))
    bs_out = float(face.blendshapes.get(spec["look_out"], 0.0))
    bs_up = float(face.blendshapes.get(spec["look_up"], 0.0))
    bs_down = float(face.blendshapes.get(spec["look_down"], 0.0))
    bs_look_x = (bs_out - bs_in) if spec["look_out_is_screen_right"] else (bs_in - bs_out)
    bs_look_y = bs_down - bs_up

    # Head-canonical 3D offset: de-rotate eye corners & iris using inverse face rotation.
    if inv_rot_mp is not None:
        # Convert image pixel offsets into MediaPipe-like right-handed axes (+X right, +Y up, +Z out).
        def to_mp(idx: int) -> np.ndarray:
            p = lms_px[idx]
            return np.array([float(p[0]), float(-p[1]), float(-p[2])], dtype=np.float64)

        c_left_3d = inv_rot_mp @ to_mp(spec["outer"] if p_outer[0] <= p_inner[0] else spec["inner"])
        c_right_3d = inv_rot_mp @ to_mp(spec["inner"] if p_outer[0] <= p_inner[0] else spec["outer"])
        iris_3d = inv_rot_mp @ (
            0.58 * to_mp(spec["iris_center"])
            + 0.42 * np.mean([to_mp(i) for i in spec["iris_rim"]], axis=0)
        )
        mid_3d = 0.5 * (c_left_3d + c_right_3d)
        span_3d = max(float(np.linalg.norm(c_right_3d[:2] - c_left_3d[:2])), 1e-4)
        rel_3d = iris_3d - mid_3d
        # In MP canonical frame: +X is subject-left (screen-left), +Y is up -> negate both for (+right, +down).
        u_head3d = -float(rel_3d[0]) / span_3d
        v_head3d = -float(rel_3d[1]) / span_3d
    else:
        u_head3d = u_iris
        v_head3d = v_corner

    # Occlusion / sanity checks.
    bad_size = eye_width < 12.0 or eye_width > face.frame_width * 0.35
    bad_iris_ratio = iris_width_ratio < 0.16 or iris_width_ratio > 0.62
    bad_iris_range = abs(u_iris) > 0.58 or abs(v_corner) > 0.48
    bad_circularity = iris_circularity < 0.42
    bad_center = center_disagreement > 0.35
    outside = not (0 <= iris_center[0] < face.frame_width and 0 <= iris_center[1] < face.frame_height)
    is_occluded = bool(outside or bad_size or bad_iris_ratio or bad_iris_range or bad_circularity or bad_center)

    # Smooth confidence score in [0, 1].
    open_ear = _clamp01((ear - settings.blink_close_ear) / max(0.08, 0.30 - settings.blink_close_ear))
    open_bs = _clamp01(1.0 - max(0.0, blink_bs - 0.12) / 0.55)
    open_factor = min(open_ear, open_bs) if face.blendshapes else open_ear

    # Physiological iris/eye-width ratio peaks around ~0.34.
    ratio_factor = math.exp(-((iris_width_ratio - 0.34) / 0.16) ** 2)
    circ_factor = _clamp01((iris_circularity - 0.35) / 0.50)
    center_factor = _clamp01(1.0 - center_disagreement / 0.45)
    size_factor = _clamp01((eye_width - 10.0) / 28.0)

    confidence = open_factor * (0.45 + 0.55 * (ratio_factor * 0.40 + circ_factor * 0.35 + center_factor * 0.25)) * size_factor
    if is_blinking or is_occluded:
        confidence = min(confidence, 0.05 if is_blinking else 0.15)
    confidence = _clamp01(confidence)

    contour_px = lms_px[list(spec["contour"]), :2].astype(np.float32)

    return EyeMetrics(
        side=spec["side"],
        iris_center_px=(float(iris_center[0]), float(iris_center[1])),
        iris_rim_px=iris_rim.astype(np.float32),
        contour_px=contour_px,
        outer_corner_px=(float(p_outer[0]), float(p_outer[1])),
        inner_corner_px=(float(p_inner[0]), float(p_inner[1])),
        eye_width_px=eye_width,
        eye_height_px=eye_height,
        ear=ear,
        blink_blendshape=blink_bs,
        iris_diameter_px=iris_diam,
        iris_width_ratio=iris_width_ratio,
        iris_circularity=iris_circularity,
        u_iris=u_iris,
        v_corner=v_corner,
        v_lid=v_lid,
        u_head3d=u_head3d,
        v_head3d=v_head3d,
        is_blinking=is_blinking,
        is_occluded=is_occluded,
        confidence=confidence,
        bs_look_x=bs_look_x,
        bs_look_y=bs_look_y,
        bs_look_up=bs_up,
        bs_look_down=bs_down,
    )


class EyeTracker:
    """Stateful binocular eye tracker with blink recovery gating and confidence-weighted fusion."""

    def __init__(self, settings: TrackingSettings) -> None:
        self.settings = settings
        self._left_blinking = False
        self._right_blinking = False
        self._recovery_until_ts = 0.0

    def reset(self) -> None:
        self._left_blinking = False
        self._right_blinking = False
        self._recovery_until_ts = 0.0

    def update(self, face: FaceDetection, head_pose: HeadPose) -> BinocularEyeResult | None:
        if (not face.has_iris_landmarks or not np.isfinite(face.landmarks_px).all()
                or not all(math.isfinite(v) for v in face.blendshapes.values())):
            return None

        inv_rot_mp: np.ndarray | None = None
        if face.transformation_matrix is not None:
            inv_rot_mp = head_pose.rotation_matrix.T

        left = _compute_eye_metrics(face, LEFT_EYE_SPEC, self.settings, self._left_blinking, inv_rot_mp)
        right = _compute_eye_metrics(face, RIGHT_EYE_SPEC, self.settings, self._right_blinking, inv_rot_mp)

        self._left_blinking = left.is_blinking
        self._right_blinking = right.is_blinking

        # Trigger recovery cooldown when either eye blinks to reject eyelid-lift iris snap.
        one_blinking = left.is_blinking or right.is_blinking
        ts = float(face.timestamp_sec)
        if one_blinking:
            self._recovery_until_ts = ts + (max(0.0, float(self.settings.blink_recovery_ms)) / 1000.0)
        in_recovery = ts < self._recovery_until_ts
        is_blinking = one_blinking or in_recovery

        # Foreshortening weight: when head turns toward one side, the wider/front-facing eye is cleaner.
        max_w = max(left.eye_width_px, right.eye_width_px, 1e-4)
        left_geo_w = (left.eye_width_px / max_w) ** 2
        right_geo_w = (right.eye_width_px / max_w) ** 2

        wl = 0.0 if left.is_occluded or left.is_blinking else left.confidence * left_geo_w
        wr = 0.0 if right.is_occluded or right.is_blinking else right.confidence * right_geo_w
        w_sum = wl + wr

        if w_sum > 1e-6:
            nw_l = wl / w_sum
            nw_r = wr / w_sum
            fused_u = nw_l * left.u_iris + nw_r * right.u_iris
            fused_v_corner = nw_l * left.v_corner + nw_r * right.v_corner
            fused_v_lid = nw_l * left.v_lid + nw_r * right.v_lid
            fused_u_h3 = nw_l * left.u_head3d + nw_r * right.u_head3d
            fused_v_h3 = nw_l * left.v_head3d + nw_r * right.v_head3d
            fused_bs_x = nw_l * left.bs_look_x + nw_r * right.bs_look_x
            fused_bs_y = nw_l * left.bs_look_y + nw_r * right.bs_look_y
            fused_bs_up = nw_l * left.bs_look_up + nw_r * right.bs_look_up
            fused_bs_down = nw_l * left.bs_look_down + nw_r * right.bs_look_down
        else:
            nw_l = 0.5
            nw_r = 0.5
            fused_u = 0.5 * (left.u_iris + right.u_iris)
            fused_v_corner = 0.5 * (left.v_corner + right.v_corner)
            fused_v_lid = 0.5 * (left.v_lid + right.v_lid)
            fused_u_h3 = 0.5 * (left.u_head3d + right.u_head3d)
            fused_v_h3 = 0.5 * (left.v_head3d + right.v_head3d)
            fused_bs_x = 0.5 * (left.bs_look_x + right.bs_look_x)
            fused_bs_y = 0.5 * (left.bs_look_y + right.bs_look_y)
            fused_bs_up = 0.5 * (left.bs_look_up + right.bs_look_up)
            fused_bs_down = 0.5 * (left.bs_look_down + right.bs_look_down)

        # Extreme head pose degrades webcam gaze accuracy smoothly toward 0 confidence.
        yaw_factor = _clamp01(1.0 - max(0.0, abs(head_pose.yaw_deg) - 22.0) / max(8.0, self.settings.max_head_yaw_deg - 15.0))
        pitch_factor = _clamp01(1.0 - max(0.0, abs(head_pose.pitch_deg) - 18.0) / max(8.0, self.settings.max_head_pitch_deg - 10.0))
        pose_factor = min(yaw_factor, pitch_factor)

        is_occluded = left.is_occluded and right.is_occluded
        if w_sum > 1e-6:
            base_conf = max(left.confidence, right.confidence) * 0.35 + (
                nw_l * left.confidence + nw_r * right.confidence
            ) * 0.65
        else:
            base_conf = 0.0
        # Slight penalty when one eye is unusable so downstream stabilizer increases smoothing.
        if (left.is_occluded != right.is_occluded) and not is_blinking:
            base_conf *= 0.78

        elif wl > 0 and wr > 0:
            # Allow normal convergence and eye asymmetry. Gross disagreement
            # indicates a slipped landmark even if both iris shapes look round.
            disagreement = max(abs(left.u_iris - right.u_iris) / 0.20,
                               abs(left.v_corner - right.v_corner) / 0.12)
            base_conf *= _clamp01(2.0 - disagreement)

        confidence = 0.0 if (is_blinking or is_occluded) else _clamp01(base_conf * pose_factor)

        return BinocularEyeResult(
            left=left,
            right=right,
            fused_u=fused_u,
            fused_v_corner=fused_v_corner,
            fused_v_lid=fused_v_lid,
            fused_u_head3d=fused_u_h3,
            fused_v_head3d=fused_v_h3,
            left_weight=nw_l,
            right_weight=nw_r,
            mean_ear=0.5 * (left.ear + right.ear),
            is_blinking=is_blinking,
            is_occluded=is_occluded,
            confidence=confidence,
            fused_bs_look_x=fused_bs_x,
            fused_bs_look_y=fused_bs_y,
            fused_bs_look_up=fused_bs_up,
            fused_bs_look_down=fused_bs_down,
        )
