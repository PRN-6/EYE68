"""Unit tests for head pose signs, eye/iris extraction, blink hysteresis, and backend interface."""

from __future__ import annotations

import math

import numpy as np

from config.settings import TrackingSettings
from tracking.eye_tracker import LEFT_EYE_SPEC, RIGHT_EYE_SPEC, EyeTracker, _refine_iris_center_subpixel
from tracking.face_tracker import FaceDetection
from tracking.gaze_estimator import (
    HYBRID_NN_FEATURE_NAMES,
    GazeBackend,
    GazeFeatures,
    IrisLandmarkGazeBackend,
    MobileOneGazeHybridBackend,
    _decode_gaze360_bins,
    create_gaze_backend,
    register_gaze_backend,
)
from tracking.head_pose import HeadPoseEstimator, _rotation_to_euler_screen


def _rot_y(deg: float) -> np.ndarray:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)


def _rot_x(deg: float) -> np.ndarray:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)


def _rot_z(deg: float) -> np.ndarray:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float64)


def test_head_pose_euler_sign_conventions_mediapipe() -> None:
    # Turning head to subject's right rotates +Z forward axis toward -X (image-left): _rot_y(-20).
    yaw, pitch, roll = _rotation_to_euler_screen(_rot_y(-20.0), is_mediapipe_frame=True)
    assert yaw > 18.0 and abs(pitch) < 1.0 and abs(roll) < 1.0

    # Tilting head up rotates +Z forward axis toward +Y (up): _rot_x(-15).
    yaw, pitch, roll = _rotation_to_euler_screen(_rot_x(-15.0), is_mediapipe_frame=True)
    assert pitch > 13.0 and abs(yaw) < 1.0 and abs(roll) < 1.0

    # Clockwise tilt (right ear down) rotates +Y up axis toward -X (image-left): _rot_z(12).
    yaw, pitch, roll = _rotation_to_euler_screen(_rot_z(12.0), is_mediapipe_frame=True)
    assert roll > 10.0 and abs(yaw) < 1.0 and abs(pitch) < 1.0


def _make_synthetic_face(
    iris_shift_x_px: float = 0.0,
    iris_shift_y_px: float = 0.0,
    right_ear_scale: float = 1.0,
    left_ear_scale: float = 1.0,
    right_width_px: float = 50.0,
    left_width_px: float = 50.0,
    blink_bs_left: float = 0.0,
    blink_bs_right: float = 0.0,
    ts: float = 1.0,
) -> FaceDetection:
    w, h = 1280, 720
    lms = np.zeros((478, 3), dtype=np.float32)

    def place_eye(spec: dict, cx: float, cy: float, ew: float, ear_s: float) -> None:
        eh = ew * 0.28 * ear_s
        if spec["side"] == "right":
            lms[spec["outer"], :2] = (cx - ew * 0.5, cy)
            lms[spec["inner"], :2] = (cx + ew * 0.5, cy)
        else:
            lms[spec["inner"], :2] = (cx - ew * 0.5, cy)
            lms[spec["outer"], :2] = (cx + ew * 0.5, cy)
        for u, l in spec["vert_pairs"]:
            lms[u, :2] = (cx, cy - eh * 0.5)
            lms[l, :2] = (cx, cy + eh * 0.5)
        icx = cx + iris_shift_x_px
        icy = cy + iris_shift_y_px
        rad = ew * 0.17
        lms[spec["iris_center"], :2] = (icx, icy)
        rim = spec["iris_rim"]
        lms[rim[0], :2] = (icx + rad, icy)
        lms[rim[1], :2] = (icx, icy - rad)
        lms[rim[2], :2] = (icx - rad, icy)
        lms[rim[3], :2] = (icx, icy + rad)

    place_eye(RIGHT_EYE_SPEC, 580.0, 340.0, right_width_px, right_ear_scale)
    place_eye(LEFT_EYE_SPEC, 700.0, 340.0, left_width_px, left_ear_scale)
    lms[1, :2] = (640.0, 390.0)
    lms_norm = lms.copy()
    lms_norm[:, 0] /= w
    lms_norm[:, 1] /= h
    mat = np.eye(4, dtype=np.float64)
    mat[2, 3] = -55.0
    return FaceDetection(
        landmarks_norm=lms_norm,
        landmarks_px=lms,
        blendshapes={"eyeBlinkLeft": blink_bs_left, "eyeBlinkRight": blink_bs_right},
        transformation_matrix=mat,
        frame_width=w,
        frame_height=h,
        timestamp_sec=ts,
        inference_ms=8.0,
    )


def test_eye_tracker_screen_direction_and_blink_and_fusion() -> None:
    cfg = TrackingSettings(blink_recovery_ms=80.0)
    hp_est = HeadPoseEstimator()
    eye_tr = EyeTracker(cfg)

    # Looking toward screen-right moves iris to image-left (negative x in unflipped camera frame).
    f_right = _make_synthetic_face(iris_shift_x_px=-6.0, iris_shift_y_px=2.0, ts=1.0)
    hp = hp_est.estimate(f_right)
    res = eye_tr.update(f_right, hp)
    assert res is not None
    assert res.fused_u > 0.08
    assert res.fused_v_corner > 0.02
    assert res.confidence > 0.5
    assert not res.is_blinking

    # Blink triggers freeze and brief recovery window.
    f_blink = _make_synthetic_face(right_ear_scale=0.35, left_ear_scale=0.35, blink_bs_left=0.85, blink_bs_right=0.85, ts=1.05)
    rb = eye_tr.update(f_blink, hp_est.estimate(f_blink))
    assert rb is not None and rb.is_blinking and rb.confidence == 0.0

    # 30 ms later: still within 80 ms recovery cooldown.
    f_open_soon = _make_synthetic_face(ts=1.08)
    ro = eye_tr.update(f_open_soon, hp_est.estimate(f_open_soon))
    assert ro is not None and ro.is_blinking

    # 150 ms later: recovered cleanly.
    f_open_later = _make_synthetic_face(ts=1.25)
    rr = eye_tr.update(f_open_later, hp_est.estimate(f_open_later))
    assert rr is not None and not rr.is_blinking

    # Foreshortened right eye gets lower fusion weight than front-facing left eye.
    f_asym = _make_synthetic_face(right_width_px=26.0, left_width_px=54.0, ts=1.30)
    ra = eye_tr.update(f_asym, hp_est.estimate(f_asym))
    assert ra is not None and ra.left_weight > ra.right_weight * 2.5


def test_gaze_backend_pluggable_interface() -> None:
    cfg = TrackingSettings()
    default_backend = create_gaze_backend("iris_landmark_v1", cfg)
    assert isinstance(default_backend, IrisLandmarkGazeBackend)

    class DummyL2CSBackend(GazeBackend):
        @property
        def name(self) -> str:
            return "dummy_l2cs_test"

        @property
        def feature_names(self) -> tuple[str, ...]:
            return ("yaw", "pitch")

        def estimate(self, face, head_pose, eye_result) -> GazeFeatures:
            return GazeFeatures(
                feature_vector=np.array([0.1, -0.2]),
                raw_gaze_x=0.1,
                raw_gaze_y=-0.2,
                confidence=0.95,
                is_valid=True,
                is_blinking=False,
                is_occluded=False,
                backend_name=self.name,
            )

    register_gaze_backend("dummy_l2cs_test", lambda _s: DummyL2CSBackend())
    b = create_gaze_backend("dummy_l2cs_test", cfg)
    assert b.name == "dummy_l2cs_test"
    assert b.feature_names == ("yaw", "pitch")


def test_rejects_malformed_geometry_and_ignores_an_occluded_iris() -> None:
    tracker = EyeTracker(TrackingSettings())
    face = _make_synthetic_face(iris_shift_x_px=-3.0)
    pose = HeadPoseEstimator().estimate(face)
    face.landmarks_px[468, 0] += 32
    result = tracker.update(face, pose)
    assert result.right.is_occluded
    assert result.right_weight == 0 and result.left_weight == 1
    assert result.fused_u == result.left.u_iris
    assert result.confidence > 0.22
    face.landmarks_px[473, 0] = np.nan
    assert tracker.update(face, pose) is None


def test_refinement_rejects_lone_edge_and_flat_image() -> None:
    image = np.full((80, 80, 3), 210, dtype=np.uint8)
    origin = np.array([40.0, 40.0])
    for level in (210, 20):
        image[:36] = level
        np.testing.assert_equal(_refine_iris_center_subpixel(image, origin, 18, 45), origin)


def test_inconsistent_binocular_signals_are_low_confidence() -> None:
    face = _make_synthetic_face(iris_shift_x_px=11)
    face.landmarks_px[468:473, 0] -= 22
    tracker = EyeTracker(TrackingSettings())
    result = tracker.update(face, HeadPoseEstimator().estimate(face))
    assert result.confidence == 0


def test_eyelook_blendshapes_and_subpixel_pupil_refinement() -> None:
    import cv2

    cfg = TrackingSettings(use_subpixel_pupil_refinement=True)
    hp_est = HeadPoseEstimator()
    eye_tr = EyeTracker(cfg)

    face = _make_synthetic_face(iris_shift_x_px=-5.0, iris_shift_y_px=2.0, ts=1.0)
    # Looking screen-right & down: subject's RIGHT eye looks out, LEFT eye looks in.
    bs = dict(face.blendshapes)
    bs.update(
        {
            "eyeLookOutRight": 0.65,
            "eyeLookInRight": 0.05,
            "eyeLookInLeft": 0.60,
            "eyeLookOutLeft": 0.05,
            "eyeLookDownRight": 0.45,
            "eyeLookUpRight": 0.05,
            "eyeLookDownLeft": 0.45,
            "eyeLookUpLeft": 0.05,
        }
    )
    face_bs = FaceDetection(
        landmarks_norm=face.landmarks_norm,
        landmarks_px=face.landmarks_px,
        blendshapes=bs,
        transformation_matrix=face.transformation_matrix,
        frame_width=face.frame_width,
        frame_height=face.frame_height,
        timestamp_sec=face.timestamp_sec,
        inference_ms=face.inference_ms,
    )
    res = eye_tr.update(face_bs, hp_est.estimate(face_bs))
    assert res is not None
    assert res.fused_bs_look_x > 0.5
    assert res.fused_bs_look_y > 0.35

    # Sub-pixel dark-pupil refinement nudges slightly toward the true dark circle center (bounded <= 1.8 px).
    canvas = np.full((120, 120, 3), 220, dtype=np.uint8)
    cv2.circle(canvas, (62, 60), 10, (25, 25, 25), -1)
    init = np.array([60.0, 60.0], dtype=np.float64)
    refined = _refine_iris_center_subpixel(canvas, init, iris_diam=20.0, eye_width=52.0)
    assert refined[0] > init[0]
    assert np.linalg.norm(refined - init) <= 1.81


def test_mobileone_hybrid_backend_and_bin_decoding() -> None:
    idx_t = np.arange(90, dtype=np.float32)
    y_logits = np.full((1, 90), -20.0, dtype=np.float32)
    p_logits = np.full((1, 90), -20.0, dtype=np.float32)
    # bin 45 => 45*4 - 180 = 0 deg; bin 50 => +20 deg.
    y_logits[0, 50] = 20.0
    p_logits[0, 45] = 20.0
    yaw_r, pitch_r = _decode_gaze360_bins(y_logits, p_logits, idx_t)
    assert math.isclose(math.degrees(yaw_r), 20.0, abs_tol=0.1)
    assert math.isclose(math.degrees(pitch_r), 0.0, abs_tol=0.1)

    cfg = TrackingSettings(gaze_backend="auto")
    if cfg.resolved_gaze_onnx_path().is_file():
        backend = create_gaze_backend("auto", cfg)
        assert isinstance(backend, MobileOneGazeHybridBackend)
        assert backend.feature_names == HYBRID_NN_FEATURE_NAMES
        face = _make_synthetic_face(ts=2.0)
        canvas = np.full((720, 1280, 3), 128, dtype=np.uint8)
        face_img = FaceDetection(
            landmarks_norm=face.landmarks_norm,
            landmarks_px=face.landmarks_px,
            blendshapes=face.blendshapes,
            transformation_matrix=face.transformation_matrix,
            frame_width=1280,
            frame_height=720,
            timestamp_sec=2.0,
            inference_ms=8.0,
            frame_bgr=canvas,
        )
        hp = HeadPoseEstimator().estimate(face_img)
        er = EyeTracker(cfg).update(face_img, hp)
        assert er is not None
        gf = backend.estimate(face_img, hp, er)
        assert gf.feature_vector.shape == (len(HYBRID_NN_FEATURE_NAMES),)
        assert np.all(np.isfinite(gf.feature_vector))
        assert gf.details["nn_ms"] > 0.0
        no_crop = backend.estimate(face, hp, er)
        assert not no_crop.is_valid
        assert no_crop.details["nn_ms"] == 0.0
        backend.close()
