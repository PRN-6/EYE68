"""End-to-end checks with synthetic eye measurements and no camera or OS input."""

import threading
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from benchmark import _bench_free_gaze
from calibration.accuracy_test import AccuracyTestSession, AccuracyTestWindow
from calibration.calibrator import (
    CalibrationSession, CalibrationState, CalibrationWindow, generate_calibration_grid,
    mad_filter_samples,
)
from calibration.regression import FittedGazeModel, compare_and_train_models
from config.settings import AppSettings, CalibrationSettings, FilterSettings, OverlaySettings, ScreenInfo
from filters.one_euro import GazeStabilizer
from interaction.click_executor import ClickExecutor
from interaction.element_detector import DetectedElement
from main import Eye68Controller
from overlay.virtual_cursor import VirtualCursorOverlay
from tracking.gaze_estimator import HYBRID_NN_FEATURE_NAMES, GazeFeatures
from tracking.head_pose import HeadPose
from tracking.pipeline import TrackingPipeline
from ui.dashboard import DashboardWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_hybrid_calibration_finds_nonlinear_iris_signal():
    rng = np.random.default_rng(23)
    points = np.asarray(generate_calibration_grid(16))
    ids = np.repeat(np.arange(len(points)), 10)
    x = rng.normal(0, 0.01, (len(ids), len(HYBRID_NN_FEATURE_NAMES)))
    u, v = (points[ids] - 0.5).T
    x[:, 4] = u * 0.2
    x[:, 5] = v * 0.2
    y = np.column_stack([0.5 + u + 0.23 * u * v, 0.5 + v - 0.15 * u**2])
    comp = compare_and_train_models(x, y, ids, HYBRID_NN_FEATURE_NAMES, ScreenInfo())
    assert comp.winner_name == "iris_hybrid_ridge"
    assert comp.winner_metrics.cv_mean_px < 2
    restored = FittedGazeModel.from_dict(comp.winner_model.to_dict())
    np.testing.assert_allclose(restored.predict_norm_batch(x), y, atol=0.001)
    # A slipped iris with a steady neural gaze is still an outlier.
    samples = [x[0].copy() for _ in range(10)]
    samples[2][4] += 0.3
    assert mad_filter_samples(samples, feature_names=HYBRID_NN_FEATURE_NAMES)[1] == 1
    before, after = restored.apply_drift_correction(
        np.array([[0.3, 0.5]]), np.array([[0.4, 0.5]]), ScreenInfo.from_physical(2000, 800)
    )
    assert before == pytest.approx(200)
    assert after == pytest.approx(0)
    before, after = restored.apply_drift_correction(
        np.array([[0.3, 0.5]]), np.array([[0.4, 0.5]]), ScreenInfo.from_physical(2000, 800)
    )
    assert before == pytest.approx(0)
    assert after <= before


def test_calibration_window_background_fit(app):
    settings = CalibrationSettings(grid_points=9, settle_duration_ms=20, target_samples_per_target=6)
    session = CalibrationSession(settings, ScreenInfo(), "test", ("x", "y"))
    window = CalibrationWindow(session)
    results = []
    window.calibration_completed.connect(results.append)
    session.start(0)
    pose = HeadPose(0, 0, 0, 0, 0, 50, 0.5, 0.5, 0.12, 0, 0, "matrix", np.eye(3))
    for i in range(1, 101):
        x, y = session.current_target
        feat = GazeFeatures(np.array([x, y]), x, y, 0.9, True, False, False, "test")
        window.feed_sample(feat, pose, i / 30)
        if session.state == CalibrationState.FITTING:
            break
    assert session.state == CalibrationState.FITTING
    window._fit.result(timeout=15)
    window._on_tick()
    assert results[0].total_samples == 54
    assert session.state == CalibrationState.COMPLETE
    assert len(session.completed_buffers) == 9


def test_accuracy_bypasses_hand_lock_and_fails_without_data(app):
    session = AccuracyTestSession(ScreenInfo(), "test", num_targets=3, seed=15)
    win = AccuracyTestWindow(session, filter_settings=FilterSettings(open_hand_move_enabled=True))
    session.start(0)
    for i in range(1, 201):
        target = session.screen.norm_to_physical(*session.current_target)
        win.feed_sample(target, 1.0, 5, True, i / 30)
        if session.phase == "complete":
            break
    assert session.report.num_targets == 3
    assert session.report.mean_error_px < 2
    session.start(0)
    session.record(None, None, 0, False, 1)
    assert session.record(None, None, 0, False, 5) == "failed"
    assert session.report is None


def test_free_gaze_stability_and_step_response():
    stats = _bench_free_gaze()
    assert stats["filtered_stationary_rms_px"] < 0.4 * stats["raw_stationary_rms_px"]
    assert stats["mean_error_100ms_after_jump_px"] < 70
    stabilizer = GazeStabilizer(FilterSettings(open_hand_move_enabled=False, fixation_lock_enabled=False),
                                ScreenInfo())
    stabilizer.update(0, 50, 1, 0)
    assert stabilizer.update(1550, 50, 1, 0.033).is_outlier
    for t in (0.066, 0.099, 0.132):
        assert not stabilizer.update(1550, 50, 1, t).is_outlier


def test_rapid_retarget_and_blink_freeze(app):
    overlay = VirtualCursorOverlay(OverlaySettings(), ScreenInfo.from_physical(1920, 1080))
    try:
        overlay.update_cursor_physical(10, 100, 1, now_ts=0)
        for i in range(1, 20):
            before = overlay._logical_pos[0]
            x = 10 + i * 12
            overlay.update_cursor_physical(x, 100, 1, smooth_glide=True, glide_ms=78, now_ts=i / 60)
            if i > 1:
                assert before < overlay._logical_pos[0] <= x
        held = overlay._logical_pos
        overlay.update_cursor_physical(0, 0, 1, is_frozen=True, smooth_glide=True, now_ts=0.4)
        overlay.tick_animation(0.6)
        assert overlay._logical_pos == held
        overlay.update_cursor_physical(held[0] - 2, 100, 1, smooth_glide=True, now_ts=0.7)
        overlay.tick_animation(1)
        assert overlay._logical_pos == pytest.approx((held[0] - 2, 100))
        overlay.hide()
        overlay.update_settings(OverlaySettings(radius_px=12))
        assert not overlay.isVisible()
    finally:
        overlay.hide()


def test_motion_switches_clear_gates_and_preserve_settings(app, tmp_path, monkeypatch):
    monkeypatch.setenv("EYE68_DATA_DIR", str(tmp_path))
    settings = AppSettings()
    ui = DashboardWindow(settings, ScreenInfo())
    assert not settings.interaction.enable_click_actions
    ui.motion_buttons["free"].click()
    assert not settings.grid.enabled
    assert not settings.filter.open_hand_move_enabled
    assert not settings.filter.fixation_lock_enabled
    ui.motion_buttons["blink"].click()
    assert settings.filter.blink_to_move_enabled and settings.filter.freeze_on_blink
    ui.motion_buttons["hand"].click()
    ui.chk_hand_gestures.setChecked(False)
    assert not settings.filter.open_hand_move_enabled
    assert not settings.filter.blink_to_move_enabled
    assert ui.motion_buttons["free"].isChecked()
    ui.set_running_state(True, "TRACKING")
    ui.set_running_state(False, "STOPPED")
    assert ui.lbl_cam_fps.text() == "—"
    ui.allow_close()
    ui.close()


def test_failed_backend_selection_keeps_existing_worker(monkeypatch):
    pipeline = TrackingPipeline(AppSettings(), ScreenInfo(), "iris_landmark_v1")
    monkeypatch.setattr(TrackingPipeline, "is_running", property(lambda self: True))
    pipeline.stop = Mock()
    with pytest.raises(ValueError):
        pipeline.set_backend("unavailable")
    pipeline.stop.assert_not_called()
    assert pipeline.backend.name == "iris_landmark_v1"


def test_secondary_monitor_scan_and_click_are_inverse_transforms():
    screen = ScreenInfo.from_physical(1920, 1080, 1.5, logical_x=-1920, logical_y=200)
    ctrl = SimpleNamespace(
        settings=AppSettings(), screen_info=screen, _scan_seq=0, _scan_lock=threading.Lock(),
        discovery_overlay=Mock(), element_detector=Mock(), click_executor=ClickExecutor(True, dry_run=True),
    )
    Eye68Controller._trigger_discovery_scan(ctrl, 150, 120, hold_anchor=False, clip_rect=(0, 0, 300, 240))
    scan = ctrl.element_detector.request_scan.call_args.kwargs
    assert scan["clip_rect"] == (-1920, 200, -1620, 440)
    assert (scan["center_x"], scan["center_y"]) == (-1770, 320)
    scan["callback"](1, [DetectedElement(1, "OK", "button", -1780, 310, -1760, 330, 0)])
    _, ctrl._detected_elements = ctrl._pending_scan
    ctrl._selected_element_idx = 0
    assert ctrl._detected_elements[0].center_phys == (150, 120)
    Eye68Controller._handle_finger_click(ctrl, False)
    assert ctrl.click_executor.history == [("click", -1770.0, 320.0)]
