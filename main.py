"""EYE68 — Phase 1: Eye-Controlled Virtual Cursor application entry point.

Sets Per-Monitor V2 DPI awareness before initializing Qt, decouples capture,
inference, calibration, overlay, and dashboard rendering, and never interferes
with the real Windows mouse cursor.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QScreen
from PySide6.QtWidgets import QApplication, QMessageBox

from calibration.accuracy_test import (
    AccuracyReport,
    AccuracyTestSession,
    AccuracyTestWindow,
    save_accuracy_report,
)
from calibration.calibrator import (
    CalibrationProfile,
    CalibrationSession,
    CalibrationWindow,
    delete_profile,
    load_profile,
    save_profile,
)
from camera.capture import CameraState
from config.settings import AppSettings, ScreenInfo
from overlay.virtual_cursor import VirtualCursorOverlay
from tracking.pipeline import TrackingPipeline
from ui.dashboard import DashboardWindow

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("eye68")


def _enable_dpi_awareness() -> None:
    """Enable Windows Per-Monitor V2 DPI awareness prior to Qt initialization."""
    if sys.platform != "win32":
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


class Eye68Controller(QObject):
    """Coordinates pipeline, virtual cursor overlay, calibration, accuracy test, and UI."""

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.settings = AppSettings.load()
        self.settings.ensure_dirs()

        self.qscreen: QScreen = app.primaryScreen()
        self.screen_info = ScreenInfo.from_qscreen(self.qscreen)
        self.qscreen.geometryChanged.connect(self._on_screen_changed)

        self.pipeline = TrackingPipeline(
            settings=self.settings,
            screen=self.screen_info,
            on_camera_state=self._on_camera_state,
        )
        self.overlay = VirtualCursorOverlay(self.settings.overlay, self.screen_info)
        self.dashboard = DashboardWindow(self.settings, self.screen_info)

        self._cal_window: CalibrationWindow | None = None
        self._acc_window: AccuracyTestWindow | None = None
        self._last_frame_id = -1
        self._last_camera_state = CameraState.STOPPED

        self._load_active_profile()
        self._wire_signals()

        # 60 Hz UI poll reads only the latest TrackingSnapshot (zero queue accumulation).
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(16)
        self._poll_timer.timeout.connect(self._on_tick)

    def _wire_signals(self) -> None:
        self.dashboard.start_requested.connect(self.start_tracking)
        self.dashboard.stop_requested.connect(self.stop_tracking)
        self.dashboard.calibrate_requested.connect(self.start_calibration)
        self.dashboard.accuracy_test_requested.connect(self.start_accuracy_test)
        self.dashboard.overlay_toggled.connect(self._on_overlay_toggled)
        self.dashboard.camera_changed.connect(self._on_camera_changed)
        self.dashboard.profile_selected.connect(self._on_profile_selected)
        self.dashboard.profile_deleted.connect(self._on_profile_deleted)
        self.dashboard.settings_changed.connect(self._on_settings_changed)
        self.app.aboutToQuit.connect(self.shutdown)

    def _on_screen_changed(self, *_: object) -> None:
        self.screen_info = ScreenInfo.from_qscreen(self.qscreen)
        self.pipeline.set_screen(self.screen_info)
        self.overlay.update_settings(self.settings.overlay, self.screen_info)
        self.dashboard.screen = self.screen_info

    def _on_camera_state(self, state: CameraState, _message: str) -> None:
        self._last_camera_state = state

    def _load_active_profile(self) -> None:
        name = self.settings.calibration.active_profile_name
        if not name:
            return
        try:
            prof = load_profile(name, self.settings.profiles_dir)
            self.pipeline.set_profile(prof)
            self.dashboard.show_profile(prof)
            logger.info("Loaded calibration profile '%s'", name)
        except FileNotFoundError:
            self.dashboard.show_profile(None)
        except Exception as exc:
            logger.warning("Failed loading profile '%s': %s", name, exc)
            self.dashboard.show_profile(None)

    def show(self) -> None:
        self.dashboard.show()

    def start_tracking(self) -> None:
        model_path = Path(self.settings.tracking.model_path)
        if not model_path.is_file():
            self.dashboard.show_error(
                "Missing Face Landmarker Model",
                f"Model file not found:\n{model_path}\n\n"
                "Run setup_windows.ps1 to download face_landmarker.task for offline use.",
            )
            return
        self._last_frame_id = -1
        self.pipeline.start()
        self._poll_timer.start()
        self.dashboard.set_running_state(True, "TRACKING")

    def stop_tracking(self) -> None:
        self._poll_timer.stop()
        self.pipeline.stop()
        self.overlay.hide()
        self.dashboard.set_running_state(False, "STOPPED")

    def start_calibration(self, grid_points: int, profile_name: str) -> None:
        if not self.pipeline.is_running:
            self.start_tracking()
            if not self.pipeline.is_running:
                return
        self.settings.calibration.grid_points = grid_points
        self.overlay.hide()

        session = CalibrationSession(
            settings=self.settings.calibration,
            screen=self.screen_info,
            backend_name=self.pipeline.backend.name,
            feature_names=self.pipeline.backend.feature_names,
            min_confidence=max(0.24, self.settings.tracking.min_gaze_confidence),
            profile_name=profile_name,
        )
        win = CalibrationWindow(session, target_screen=self.qscreen, accent_hex=self.settings.overlay.color_hex)
        win.calibration_completed.connect(self._on_calibration_completed)
        win.calibration_failed.connect(self._on_calibration_failed)
        win.calibration_cancelled.connect(self._on_calibration_cancelled)
        self._cal_window = win
        win.start_calibration(time.perf_counter())

    def _on_calibration_completed(self, profile: CalibrationProfile) -> None:
        self._cal_window = None
        save_profile(profile, self.settings.profiles_dir)
        self.settings.calibration.active_profile_name = profile.name
        self.settings.save()
        self.pipeline.set_profile(profile)
        self.dashboard.refresh_profiles(select_name=profile.name)
        self.dashboard.show_profile(profile)
        wm = profile.winner_metrics
        QMessageBox.information(
            self.dashboard,
            "Calibration Complete",
            f"Saved profile '{profile.name}' ({profile.grid_points}-point, {profile.total_samples} samples).\n\n"
            f"Selected model: {wm.display_name}\n"
            f"Held-out validation error: {wm.val_mean_px:.1f} px (p95: {wm.val_p95_px:.1f} px)\n"
            f"Leave-target-out CV error: {wm.cv_mean_px:.1f} px (p95: {wm.cv_p95_px:.1f} px)",
        )

    def _on_calibration_failed(self, message: str) -> None:
        self._cal_window = None
        self.dashboard.show_error("Calibration Failed", message)

    def _on_calibration_cancelled(self) -> None:
        self._cal_window = None

    def start_accuracy_test(self, condition_label: str, num_targets: int) -> None:
        if not self.pipeline.is_running:
            self.start_tracking()
            if not self.pipeline.is_running:
                return
        prof = self.pipeline.profile
        if prof is None:
            self.dashboard.show_error(
                "Not Calibrated",
                "Run calibration first so the accuracy test measures your calibrated model.",
            )
            return
        self.overlay.hide()
        session = AccuracyTestSession(
            screen=self.screen_info,
            model_name=prof.model.model_name,
            num_targets=num_targets,
            condition_label=condition_label,
        )
        win = AccuracyTestWindow(session, target_screen=self.qscreen, accent_hex=self.settings.overlay.color_hex)
        win.test_completed.connect(self._on_accuracy_completed)
        win.test_cancelled.connect(self._on_accuracy_cancelled)
        self._acc_window = win
        win.start_test(time.perf_counter())

    def _on_accuracy_completed(self, report: AccuracyReport) -> None:
        self._acc_window = None
        path = save_accuracy_report(report, self.settings.reports_dir)
        self.dashboard.show_accuracy_report(report, str(path))
        QMessageBox.information(
            self.dashboard,
            "Accuracy Test Complete",
            f"Condition: {report.condition_label}\n"
            f"Targets: {report.num_targets} ({report.total_samples} samples)\n\n"
            f"Mean error: {report.mean_error_px:.1f} px\n"
            f"Median error: {report.median_error_px:.1f} px\n"
            f"95th-percentile error: {report.p95_error_px:.1f} px\n"
            f"Stationary jitter (filtered): {report.filtered_jitter_rms_px:.1f} px RMS "
            f"(raw: {report.raw_jitter_rms_px:.1f} px)\n"
            f"Mean latency: {report.mean_latency_ms:.1f} ms (p95: {report.p95_latency_ms:.1f} ms)\n\n"
            f"Saved report:\n{path}",
        )

    def _on_accuracy_cancelled(self) -> None:
        self._acc_window = None

    def _on_overlay_toggled(self, enabled: bool) -> None:
        self.settings.overlay.enabled = enabled
        self.overlay.update_settings(self.settings.overlay, self.screen_info)

    def _on_camera_changed(self, device_index: int) -> None:
        self.settings.camera.device_index = device_index
        self.settings.save()
        if self.pipeline.is_running:
            self.pipeline.switch_camera(device_index)

    def _on_profile_selected(self, name: str) -> None:
        if not name:
            self.pipeline.set_profile(None)
            self.dashboard.show_profile(None)
            return
        try:
            prof = load_profile(name, self.settings.profiles_dir)
            self.pipeline.set_profile(prof)
            self.dashboard.show_profile(prof)
            self.settings.calibration.active_profile_name = prof.name
            self.settings.save()
        except Exception as exc:
            self.dashboard.show_error("Profile Load Error", str(exc))

    def _on_profile_deleted(self, name: str) -> None:
        delete_profile(name, self.settings.profiles_dir)
        if self.settings.calibration.active_profile_name == name:
            self.settings.calibration.active_profile_name = ""
            self.pipeline.set_profile(None)
            self.dashboard.show_profile(None)
            self.settings.save()
        self.dashboard.refresh_profiles(select_name="")

    def _on_settings_changed(self) -> None:
        self.pipeline.apply_filter_settings()
        self.overlay.update_settings(self.settings.overlay, self.screen_info)
        self.settings.save()

    def _on_tick(self) -> None:
        err = self.pipeline.last_error
        if err:
            self.stop_tracking()
            self.dashboard.show_error("Tracking Error", err)
            return

        if self._last_camera_state in (CameraState.RECONNECTING, CameraState.ERROR):
            self.dashboard.set_running_state(True, self._last_camera_state.value.upper())
        elif self.pipeline.is_running:
            self.dashboard.set_running_state(True, "TRACKING")

        snap = self.pipeline.get_latest_snapshot()
        if snap is None:
            return

        is_new_frame = snap.frame_id != self._last_frame_id
        if is_new_frame:
            self._last_frame_id = snap.frame_id
            self.dashboard.update_telemetry(snap)
            if self._cal_window is not None:
                self._cal_window.feed_sample(snap.features, snap.head_pose, snap.timestamp_sec)
            if self._acc_window is not None:
                filt_xy = (snap.stabilized.x, snap.stabilized.y) if snap.stabilized.valid else None
                valid = bool(snap.features is not None and snap.features.is_valid and filt_xy is not None)
                self._acc_window.feed_sample(snap.raw_px, filt_xy, snap.latency_ms, valid, snap.timestamp_sec)

        # Suppress floating cursor overlay while fullscreen calibration or accuracy test is open.
        if self._cal_window is not None or self._acc_window is not None:
            self.overlay.hide()
            return

        if is_new_frame:
            stab = snap.stabilized
        else:
            stab = self.pipeline.tick_fade(time.perf_counter())

        self.overlay.update_cursor_physical(
            phys_x=stab.x,
            phys_y=stab.y,
            fade_opacity=stab.opacity,
            is_frozen=stab.is_frozen,
        )

    def shutdown(self) -> None:
        self._poll_timer.stop()
        if self._cal_window is not None:
            self._cal_window.close()
        if self._acc_window is not None:
            self._acc_window.close()
        self.overlay.hide()
        self.pipeline.stop()
        self.settings.save()


def main() -> int:
    _enable_dpi_awareness()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("EYE68")
    controller = Eye68Controller(app)
    controller.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
