"""Unit tests for calibration grid, outlier pruning, regression comparison, and accuracy test."""

from __future__ import annotations

import numpy as np
import pytest

from calibration.accuracy_test import AccuracyTestSession
from calibration.calibrator import (
    CalibrationSession,
    CalibrationState,
    DriftCalibrationSession,
    generate_calibration_grid,
    load_profile,
    mad_filter_samples,
    save_profile,
)
from calibration.regression import FittedGazeModel, compare_and_train_models
from config.settings import CalibrationSettings, ScreenInfo
from tracking.gaze_estimator import IRIS_FEATURE_NAMES, GazeFeatures
from tracking.head_pose import HeadPose


def _synth_dataset(grid_points: int, seed: int = 42, head_motion: bool = True):
    rng = np.random.default_rng(seed)
    targets = generate_calibration_grid(grid_points, margin_ratio=0.06)
    rows, ys, tids = [], [], []
    for tid, (tx, ty) in enumerate(targets):
        for _ in range(20):
            yaw = rng.normal(0.0, 0.14 if head_motion else 0.0)
            pitch = rng.normal(0.0, 0.10 if head_motion else 0.0)
            roll = rng.normal(0.0, 0.04 if head_motion else 0.0)
            cx = rng.normal(0.0, 0.03 if head_motion else 0.0)
            cy = rng.normal(0.0, 0.02 if head_motion else 0.0)
            scale = rng.normal(0.0, 0.01 if head_motion else 0.0)
            u = (tx - 0.5) * 0.24 - 0.22 * yaw + 0.15 * cx + 0.03 * ((tx - 0.5) ** 2) + rng.normal(0.0, 0.0025)
            v = (ty - 0.5) * 0.18 + 0.20 * pitch + 0.12 * cy + 0.025 * ((ty - 0.5) ** 2) + rng.normal(0.0, 0.0025)
            bs_x = (tx - 0.5) * 0.8 + rng.normal(0.0, 0.02)
            bs_y = (ty - 0.5) * 0.8 + rng.normal(0.0, 0.02)
            bs_up = max(0.0, -bs_y)
            bs_dn = max(0.0, bs_y)
            rows.append([u, v, v, u, v, bs_x, bs_y, bs_up, bs_dn, yaw, pitch, roll, cx, cy, scale])
            ys.append([tx, ty])
            tids.append(tid)
    return np.asarray(rows), np.asarray(ys), np.asarray(tids)


@pytest.mark.parametrize("grid_points", [9, 16, 25])
def test_generate_grid_sizes_and_bounds(grid_points: int) -> None:
    pts = generate_calibration_grid(grid_points, margin_ratio=0.06)
    assert len(pts) == grid_points
    assert len(set(pts)) == grid_points
    for u, v in pts:
        assert 0.059 <= u <= 0.941
        assert 0.059 <= v <= 0.941


def test_mad_filter_removes_glanced_away_outliers() -> None:
    rng = np.random.default_rng(7)
    samples = [np.array([rng.normal(0.0, 0.004), rng.normal(0.0, 0.004), 0.0]) for _ in range(20)]
    bad_a = np.array([0.25, -0.18, 0.0])
    bad_b = np.array([-0.30, 0.22, 0.0])
    samples.extend([bad_a, bad_b])
    kept, dropped = mad_filter_samples(samples, sigma_threshold=3.0)
    assert dropped >= 2
    assert all(not np.allclose(s, bad_a) and not np.allclose(s, bad_b) for s in kept)


def test_regression_comparison_handles_head_motion_and_serializes_json() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    X, y, tids = _synth_dataset(16, head_motion=True)
    comp = compare_and_train_models(X, y, tids, IRIS_FEATURE_NAMES, screen, validation_fraction=0.25)
    names = {m.model_name for m in comp.metrics}
    assert {
        "polynomial_deg2",
        "ridge_gaze_only",
        "ridge_linear",
        "poly_ridge_pose",
        "rbf_kernel_ridge",
    } == names
    poly_m = next(m for m in comp.metrics if m.model_name == "polynomial_deg2")
    assert comp.winner_metrics.cv_mean_px < poly_m.cv_mean_px
    assert comp.winner_metrics.val_mean_px < 45.0
    assert len(comp.cv_per_target_px) == 16

    # Pure JSON roundtrip produces identical predictions (including RBF x_fit/gamma if chosen).
    d = comp.winner_model.to_dict()
    restored = FittedGazeModel.from_dict(d)
    p1 = comp.winner_model.predict_norm_batch(X[:10])
    p2 = restored.predict_norm_batch(X[:10])
    np.testing.assert_allclose(p1, p2, atol=1e-10)


def test_rbf_kernel_ridge_roundtrip_and_drift_correction() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    X, y, tids = _synth_dataset(16, head_motion=False)
    comp = compare_and_train_models(X, y, tids, IRIS_FEATURE_NAMES, screen, validation_fraction=0.25)
    model = comp.winner_model
    # Inject artificial constant drift into targets and verify fast drift correction recovers accuracy.
    base_pred = model.predict_raw_norm_batch(X[:40])
    shifted_true = np.clip(base_pred + np.array([[0.09, -0.06]]), 0.0, 1.0)
    before_e, after_e = model.apply_drift_correction(base_pred, shifted_true)
    assert after_e < before_e * 0.25
    restored = FittedGazeModel.from_dict(model.to_dict())
    assert restored.drift_offset_x == pytest.approx(model.drift_offset_x)
    assert restored.drift_offset_y == pytest.approx(model.drift_offset_y)


def test_calibration_session_rejects_bad_samples_and_saves_profile(tmp_path) -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    cfg = CalibrationSettings(
        grid_points=9,
        settle_duration_ms=100.0,
        sample_duration_ms=300.0,
        min_samples_per_target=6,
        target_samples_per_target=8,
        max_head_speed_deg_per_s=15.0,
        head_drift_warn_deg=6.0,
    )
    sess = CalibrationSession(cfg, screen, "iris_landmark_v1", IRIS_FEATURE_NAMES, profile_name="tester")
    ts = 0.0
    sess.start(ts)

    def make_pose(ang_speed: float = 0.0, yaw: float = 0.0) -> HeadPose:
        return HeadPose(yaw, 0, 0, 0, 0, 50, 0.5, 0.5, 0.12, ang_speed, 0.0, "matrix", np.eye(3))

    def make_feat(u: float, v: float, blinking: bool = False, conf: float = 0.9) -> GazeFeatures:
        vec = np.array([u, v, v, u, v, u * 3.0, v * 3.0, max(0.0, -v), max(0.0, v), 0, 0, 0, 0, 0, 0], dtype=np.float64)
        return GazeFeatures(vec, u, v, conf, not blinking and conf >= 0.25, blinking, False, "iris_landmark_v1")

    rng = np.random.default_rng(11)
    while sess.state in (CalibrationState.SETTLING, CalibrationState.COLLECTING):
        t = sess.current_target
        assert t is not None
        ts += 0.033
        if sess.state == CalibrationState.COLLECTING and sess.current_index == 0 and sess.rejected["blink"] == 0:
            sess.process_sample(make_feat(0.0, 0.0, blinking=True), make_pose(), ts)
            ts += 0.033
            sess.process_sample(make_feat(0.0, 0.0), make_pose(ang_speed=40.0), ts)
            ts += 0.033
            sess.process_sample(make_feat(0.0, 0.0, conf=0.1), make_pose(), ts)
            ts += 0.033
            sess.process_sample(make_feat(0.0, 0.0), make_pose(yaw=12.0), ts)
            assert sess.head_warning != ""
            continue
        u = (t[0] - 0.5) * 0.22 + rng.normal(0, 0.002)
        v = (t[1] - 0.5) * 0.16 + rng.normal(0, 0.002)
        sess.process_sample(make_feat(u, v), make_pose(), ts)

    assert sess.state == CalibrationState.COMPLETE
    assert sess.rejected["blink"] >= 1
    assert sess.rejected["head_motion"] >= 1
    assert sess.rejected["low_confidence"] >= 1
    assert sess.profile is not None
    assert len(sess.profile.per_target_errors) == 9

    # Test weak-target subset retry preserves all 9 targets cleanly.
    retry = CalibrationSession(
        cfg,
        screen,
        "iris_landmark_v1",
        IRIS_FEATURE_NAMES,
        profile_name="tester",
        all_targets=sess.all_targets,
        initial_buffers=sess.completed_buffers,
        subset_target_ids=[0, 4],
    )
    assert len(retry.targets) == 2
    retry.start(ts)
    while retry.state in (CalibrationState.SETTLING, CalibrationState.COLLECTING):
        t = retry.current_target
        assert t is not None
        ts += 0.033
        u = (t[0] - 0.5) * 0.22 + rng.normal(0, 0.002)
        v = (t[1] - 0.5) * 0.16 + rng.normal(0, 0.002)
        retry.process_sample(make_feat(u, v), make_pose(), ts)
    assert retry.state == CalibrationState.COMPLETE
    assert retry.profile is not None and len(retry.profile.per_target_errors) == 9

    # Test quick 4-point drift fix runs end-to-end.
    drift = DriftCalibrationSession(retry.profile, screen, num_points=4, settle_duration_ms=60.0, sample_duration_ms=160.0)
    drift.start(ts)
    while drift.state in (CalibrationState.SETTLING, CalibrationState.COLLECTING):
        t = drift.current_target
        assert t is not None
        ts += 0.033
        u = (t[0] - 0.5) * 0.22 + 0.012
        v = (t[1] - 0.5) * 0.16 - 0.008
        drift.process_sample(make_feat(u, v), make_pose(), ts)
    assert drift.state == CalibrationState.COMPLETE
    assert drift.after_error_px <= drift.before_error_px

    saved = save_profile(retry.profile, tmp_path)
    loaded = load_profile(saved)
    assert loaded.name == "tester"
    assert loaded.winner_metrics.cv_mean_px < 40.0


def test_accuracy_test_session_metrics() -> None:
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    acc = AccuracyTestSession(
        screen,
        model_name="ridge_linear",
        num_targets=4,
        condition_label="normal",
        settle_ms=60.0,
        collect_ms=150.0,
        seed=5,
    )
    ts = 0.0
    acc.start(ts)
    while acc.phase in ("settling", "collecting"):
        t = acc.current_target
        assert t is not None
        tx, ty = screen.norm_to_physical(t[0], t[1])
        ts += 0.03
        acc.record(
            raw_px=(tx + 30.0, ty + 40.0),
            filtered_px=(tx + 30.0, ty + 40.0),
            latency_ms=22.5,
            is_valid=True,
            now_ts=ts,
        )
    assert acc.phase == "complete"
    assert acc.report is not None
    assert acc.report.mean_error_px == pytest.approx(50.0, abs=0.5)
    assert acc.report.median_error_px == pytest.approx(50.0, abs=0.5)
    assert acc.report.filtered_jitter_rms_px == pytest.approx(0.0, abs=1e-6)
    assert acc.report.mean_latency_ms == pytest.approx(22.5)
