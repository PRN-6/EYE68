"""EYE68 — Phase 1: Standalone Windows eye-controlled virtual cursor desktop app.

Sets Per-Monitor V2 DPI awareness before initializing Qt, enforces single-instance
execution, stores settings/profiles/logs in %LOCALAPPDATA%\\EYE68, integrates with
the Windows system tray, global emergency stop hotkey, optional per-user startup,
and multi-monitor DPI scaling. Never interferes with the real Windows mouse cursor.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import sys
import threading
import time
from dataclasses import replace
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QScreen
from PySide6.QtWidgets import QApplication, QMessageBox

from calibration.accuracy_test import (
    AccuracyReport,
    AccuracyTestSession,
    AccuracyTestWindow,
    save_accuracy_report,
)
from calibration.calibrator import (
    CalibrationProfile,
    CalibrationResultDialog,
    CalibrationSession,
    CalibrationWindow,
    DriftCalibrationSession,
    TargetSampleBuffer,
    delete_profile,
    load_profile,
    save_profile,
)
from camera.capture import CameraCapture, CameraState
from config.paths import app_icon_path, is_compiled, notices_path, user_data_dir
from config.settings import APP_VERSION, AppSettings, ScreenInfo
from desktop.hotkey import GlobalHotkeyManager
from desktop.single_instance import SingleInstanceGuard
from desktop.startup import get_startup_enabled, set_startup_enabled
from desktop.tray import Eye68TrayIcon
from interaction.click_executor import ClickExecutor
from interaction.element_detector import DetectedElement, ElementDetector
from interaction.gesture_controller import GestureEventType, TwoHandStartDetector
from overlay.discovery_overlay import DiscoveryRingOverlay
from overlay.grid_overlay import (
    CalibrationAnchor,
    GridCell,
    GridOverlay,
    build_calibration_anchors,
    select_grid_cell_calibrated,
)
from overlay.virtual_cursor import VirtualCursorOverlay, get_win32_ex_style
from tracking.face_tracker import FaceTracker
from tracking.hand_tracker import HandTrackerWorker
from tracking.pipeline import TrackingPipeline
from ui.dashboard import DashboardWindow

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


def _configure_logging() -> Path:
    data_dir = user_data_dir()
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "eye68.log"

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    # Avoid duplicate handlers when re-invoked in tests.
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        fh = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)

    if sys.stderr is not None and not any(
        type(h) is logging.StreamHandler for h in root.handlers
    ):
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
    return log_path


def _run_self_test(app: QApplication, output_path: str = "", *, no_camera: bool = False) -> int:
    """Verify bundled runtime libraries, model loading, camera, tray, overlay, and data dir."""
    import numpy as np
    import onnxruntime as ort

    settings = AppSettings.load()
    settings.ensure_dirs()
    results: dict[str, Any] = {
        "version": APP_VERSION,
        "compiled": is_compiled(),
        "executable": sys.executable,
        "data_dir": str(settings.data_dir),
        "model_path": str(settings.tracking.resolved_model_path()),
        "icon_path": str(app_icon_path()),
        "notices_path": str(notices_path()),
        "checks": {},
    }

    ok_all = True

    def record(name: str, ok: bool, detail: Any) -> None:
        nonlocal ok_all
        results["checks"][name] = {"ok": bool(ok), "detail": detail}
        if not ok:
            ok_all = False

    # 1. Data directory write check (%LOCALAPPDATA%\EYE68).
    try:
        probe = settings.data_dir / ".selftest_write"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        record("data_dir_writable", True, str(settings.data_dir))
    except Exception as exc:
        record("data_dir_writable", False, str(exc))

    # 2. Assets & notices check.
    record("icon_present", app_icon_path().is_file(), str(app_icon_path()))
    record("notices_present", notices_path().is_file(), str(notices_path()))

    # 3. ONNX Runtime compatibility check.
    try:
        providers = ort.get_available_providers()
        record("onnxruntime", True, {"version": ort.__version__, "providers": providers})
    except Exception as exc:
        record("onnxruntime", False, str(exc))

    # Verify actual bundled models on synthetic input without enabling capture.
    try:
        path = settings.tracking.resolved_gaze_onnx_path()
        if path.is_file():
            engine = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
            tensor = engine.get_inputs()[0]
            output = engine.run(None, {tensor.name: np.zeros(tensor.shape, dtype=np.float32)})
            valid = len(output) == 2 and all(a.shape == (1, 90) and np.isfinite(a).all() for a in output)
            record("neural_gaze", valid, str(path))
        else:
            results["checks"]["neural_gaze"] = {"skipped": True, "detail": "Using iris fallback"}
    except Exception as exc:
        record("neural_gaze", False, str(exc))

    # 4. MediaPipe Face Landmarker model loading & inference check.
    try:
        model_p = settings.tracking.resolved_model_path()
        tracker = FaceTracker(settings.tracking)
        blank = np.full((480, 640, 3), 120, dtype=np.uint8)
        tracker.detect(blank, 1.0)
        tracker.close()
        record("mediapipe_model", True, {"path": str(model_p), "size_bytes": model_p.stat().st_size})
    except Exception as exc:
        record("mediapipe_model", False, str(exc))

    # 5. Transparent click-through virtual cursor overlay + Win32 style check.
    try:
        screen = ScreenInfo.from_qscreen(app.primaryScreen())
        overlay = VirtualCursorOverlay(replace(settings.overlay, enabled=True), screen)
        overlay.update_cursor_physical(
            screen.physical_width * 0.5,
            screen.physical_height * 0.5,
            fade_opacity=1.0,
            is_frozen=False,
        )
        app.processEvents()
        styles_ok = True
        ex_style = 0
        if sys.platform == "win32":
            import win32con

            ex_style = get_win32_ex_style(int(overlay.winId()))
            required = (
                win32con.WS_EX_LAYERED
                | win32con.WS_EX_TRANSPARENT
                | win32con.WS_EX_TOPMOST
                | win32con.WS_EX_TOOLWINDOW
                | win32con.WS_EX_NOACTIVATE
            )
            styles_ok = (ex_style & required) == required and not (ex_style & win32con.WS_EX_APPWINDOW)
        overlay.hide()
        overlay.deleteLater()
        record("virtual_cursor_overlay", styles_ok, {"ex_style": hex(ex_style), "screen": screen.to_dict()})
    except Exception as exc:
        record("virtual_cursor_overlay", False, str(exc))

    # 6. System tray creation check.
    try:
        tray = Eye68TrayIcon()
        avail = tray.is_available
        tray.show()
        app.processEvents()
        tray.hide()
        record("system_tray", True, {"available": avail})
    except Exception as exc:
        record("system_tray", False, str(exc))

    if no_camera:
        results["checks"]["webcam"] = {"skipped": True}
    else:
        # 7. Webcam capture check (non-fatal if VM has no physical webcam).
        try:
            cap = CameraCapture(settings.camera)
            cap.start()
            deadline = time.perf_counter() + 3.5
            got = None
            while time.perf_counter() < deadline:
                got = cap.get_latest_frame()
                if got is not None:
                    break
                time.sleep(0.05)
            info = cap.active_device_info
            cap.stop()
            results["checks"]["webcam"] = {
                "ok": got is not None,
                "detail": info if got is not None else "No webcam frame received (may be absent in headless VM)",
            }
        except Exception as exc:
            results["checks"]["webcam"] = {"ok": False, "detail": str(exc)}

    results["all_required_passed"] = ok_all
    target = Path(output_path) if output_path else (settings.reports_dir / "selftest.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(results, indent=2), encoding="utf-8")
    if sys.stdout is not None:
        print(json.dumps(results, indent=2))
    return 0 if ok_all else 2


class Eye68Controller(QObject):
    """Coordinates pipeline, overlay, tray, global hotkey, multi-monitor, and dashboard."""

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.settings = AppSettings.load()
        self.settings.ensure_dirs()

        # Sync startup checkbox with actual HKCU Run registry state (disabled by default).
        self.settings.desktop.launch_at_startup = get_startup_enabled()

        self.qscreen: QScreen = self._select_qscreen(self.settings.desktop.target_monitor_name)
        self.screen_info = ScreenInfo.from_qscreen(self.qscreen)
        self._connect_screen_signals(self.qscreen)
        self.app.screenAdded.connect(self._on_screens_changed)
        self.app.screenRemoved.connect(self._on_screens_changed)

        self.pipeline = TrackingPipeline(
            settings=self.settings,
            screen=self.screen_info,
            on_camera_state=self._on_camera_state,
        )
        self.hand_tracker = HandTrackerWorker(self.pipeline.camera, self.settings.interaction)
        self.element_detector = ElementDetector()
        self.click_executor = ClickExecutor(enabled=self.settings.interaction.enable_click_actions)
        self.overlay = VirtualCursorOverlay(self.settings.overlay, self.screen_info)
        self.discovery_overlay = DiscoveryRingOverlay(self.screen_info, self.settings.overlay.color_hex)
        self.discovery_overlay.set_show_circle(self.settings.interaction.show_circle)
        self.grid_overlay = GridOverlay(self.settings.grid, self.screen_info, self.settings.overlay.color_hex)
        self.grid_overlay.set_show_circle(self.settings.interaction.show_circle)
        self.dashboard = DashboardWindow(self.settings, self.screen_info)
        self.tray = Eye68TrayIcon(self)
        self.tray.set_click_actions_checked(self.settings.interaction.enable_click_actions)
        self.tray.set_grid_mode_checked(self.settings.grid.enabled)
        self.tray.set_grid_visibility_checked(self.settings.grid.show_grid_overlay)
        self.tray.set_circle_checked(self.settings.interaction.show_circle)
        self.hotkey = GlobalHotkeyManager(self._on_emergency_hotkey)

        # Discovery ring & element selection state (updated strictly on UI thread).
        self._scan_lock = threading.Lock()
        self._scan_seq: int = 0
        self._active_scan_id: int = 0
        self._pending_scan: tuple[int, list[DetectedElement]] | None = None
        self._ring_active: bool = False
        self._ring_center_phys: tuple[float, float] = (0.0, 0.0)
        self._ring_radius_phys: float = float(self.settings.interaction.ring_radius_px)
        self._ring_clip_rect_phys: tuple[int, int, int, int] | None = None
        self._ring_hold_anchor: bool = True
        self._ring_scanning: bool = False
        self._ring_pinned_until_ts: float = 0.0
        self._detected_elements: list[DetectedElement] = []
        self._selected_element_idx: int = -1
        self._active_grid_cell: GridCell | None = None
        self._active_grid_frac: float = 0.0
        self._pending_grid_cell: GridCell | None = None
        self._pending_grid_since_ts: float = 0.0
        self._last_scanned_grid_cell_idx: int | None = None
        self._last_scan_fg_hwnd: int = 0
        self._empty_rescan_after_ts: float = 0.0
        self._empty_rescan_count: int = 0
        self._grid_anchors: list[CalibrationAnchor] = []
        self._grid_anchor_sigma: float = 1.3
        self._grid_cv_mean_px: float = 0.0
        self._last_grid_sig: tuple[bool, int, int, bool] = (
            bool(self.settings.grid.enabled),
            int(self.settings.grid.rows),
            int(self.settings.grid.cols),
            bool(self.settings.grid.scan_full_cell),
        )
        self._last_grid_render_key: tuple[Any, ...] | None = None
        self._last_motion = self._motion_signature()
        self._cursor_phys: tuple[float, float] = (
            self.screen_info.physical_width * 0.5,
            self.screen_info.physical_height * 0.5,
        )

        self._cal_window: CalibrationWindow | None = None
        self._acc_window: AccuracyTestWindow | None = None
        self._last_sample_time = None
        self._last_camera_state = CameraState.STOPPED
        self._is_shutting_down = False
        self._two_hand_starter = TwoHandStartDetector(
            hold_frames=int(self.settings.interaction.two_hand_start_hold_frames)
        )
        self._two_hand_stopper = TwoHandStartDetector(hold_frames=5, min_hold_sec=0.55)
        self._stop_last_hand_ts = -1.0
        self._standby_active = False
        self._emergency_stopped = False
        self._standby_last_hand_ts = -1.0
        self._standby_timer = QTimer(self)
        self._standby_timer.setInterval(80)
        self._standby_timer.timeout.connect(self._on_standby_tick)

        self._refresh_monitors_ui()
        self._load_active_profile()
        self._wire_signals()
        self._register_emergency_hotkey(self.settings.desktop.emergency_hotkey)

        self.tray.show()

        # 60 Hz UI poll reads only the latest TrackingSnapshot (zero queue accumulation).
        self._poll_timer = QTimer(self)
        self._poll_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._poll_timer.setInterval(16)
        self._poll_timer.timeout.connect(self._on_tick)

    def _select_qscreen(self, monitor_name: str) -> QScreen:
        screens = self.app.screens()
        if monitor_name:
            for sc in screens:
                if sc.name() == monitor_name:
                    return sc
        primary = self.app.primaryScreen()
        return primary if primary is not None else screens[0]

    def _connect_screen_signals(self, screen: QScreen) -> None:
        try:
            screen.geometryChanged.connect(self._on_active_screen_geometry_changed)
            screen.logicalDotsPerInchChanged.connect(self._on_active_screen_geometry_changed)
        except Exception:
            pass

    def _disconnect_screen_signals(self, screen: QScreen) -> None:
        try:
            screen.geometryChanged.disconnect(self._on_active_screen_geometry_changed)
            screen.logicalDotsPerInchChanged.disconnect(self._on_active_screen_geometry_changed)
        except Exception:
            pass

    def _refresh_monitors_ui(self) -> None:
        infos = [ScreenInfo.from_qscreen(sc) for sc in self.app.screens()]
        self.dashboard.refresh_monitors(infos, self.settings.desktop.target_monitor_name)

    def _on_screens_changed(self, *_: object) -> None:
        self._switch_active_screen(self.settings.desktop.target_monitor_name)
        self._refresh_monitors_ui()

    def _switch_active_screen(self, monitor_name: str) -> None:
        new_sc = self._select_qscreen(monitor_name)
        if new_sc is not self.qscreen:
            self._disconnect_screen_signals(self.qscreen)
            self.qscreen = new_sc
            self._connect_screen_signals(self.qscreen)
        self._on_active_screen_geometry_changed()

    def _on_active_screen_geometry_changed(self, *_: object) -> None:
        self._cancel_sessions()
        self._clear_discovery_ring()
        self.screen_info = ScreenInfo.from_qscreen(self.qscreen)
        self.pipeline.set_screen(self.screen_info)
        self.overlay.update_settings(self.settings.overlay, self.screen_info)
        self.discovery_overlay.set_screen(self.screen_info)
        self.grid_overlay.update_config(self.settings.grid, self.screen_info)
        self._active_grid_cell = None
        self._active_grid_frac = 0.0
        self._pending_grid_cell = None
        self._pending_grid_since_ts = 0.0
        self._last_grid_render_key = None
        self.dashboard.set_screen_info(self.screen_info)

    def _on_monitor_changed(self, monitor_name: str) -> None:
        self.settings.desktop.target_monitor_name = monitor_name
        self.settings.save()
        self._switch_active_screen(monitor_name)
        prof = self.pipeline.profile
        if prof is not None:
            self.dashboard.show_profile(prof)

    def _wire_signals(self) -> None:
        # Dashboard actions.
        self.dashboard.start_requested.connect(self.start_tracking)
        self.dashboard.stop_requested.connect(self.stop_tracking)
        self.dashboard.calibrate_requested.connect(self.start_calibration)
        self.dashboard.drift_fix_requested.connect(self.start_drift_fix)
        self.dashboard.accuracy_test_requested.connect(self.start_accuracy_test)
        self.dashboard.overlay_toggled.connect(self._on_overlay_toggled)
        self.dashboard.grid_mode_toggled.connect(self._on_grid_mode_toggled)
        self.dashboard.grid_visibility_toggled.connect(self._on_grid_visibility_toggled)
        self.dashboard.circle_visibility_toggled.connect(self._on_circle_visibility_toggled)
        self.dashboard.camera_changed.connect(self._on_camera_changed)
        self.dashboard.gaze_backend_changed.connect(self._on_gaze_backend_changed)
        self.dashboard.profile_selected.connect(self._on_profile_selected)
        self.dashboard.profile_deleted.connect(self._on_profile_deleted)
        self.dashboard.monitor_changed.connect(self._on_monitor_changed)
        self.dashboard.startup_toggled.connect(self._on_startup_toggled)
        self.dashboard.hotkey_apply_requested.connect(self._on_hotkey_apply)
        self.dashboard.open_data_dir_requested.connect(self._open_data_dir)
        self.dashboard.minimize_to_tray_notified.connect(
            lambda: self.tray.notify("EYE68 is still running", "Minimized to the system tray. Right-click the icon to exit.")
        )
        self.dashboard.settings_changed.connect(self._on_settings_changed)

        # System tray actions.
        self.tray.show_dashboard_requested.connect(self.dashboard.restore_and_focus)
        self.tray.start_tracking_requested.connect(self.start_tracking)
        self.tray.stop_tracking_requested.connect(self.stop_tracking)
        self.tray.calibrate_requested.connect(self._tray_calibrate)
        self.tray.settings_requested.connect(self.dashboard.show_settings_tab)
        self.tray.toggle_overlay_requested.connect(self._tray_toggle_overlay)
        self.tray.toggle_grid_mode_requested.connect(self._on_grid_mode_toggled)
        self.tray.toggle_grid_visibility_requested.connect(self._on_grid_visibility_toggled)
        self.tray.toggle_circle_requested.connect(self._on_circle_visibility_toggled)
        self.tray.toggle_click_actions_requested.connect(self._tray_toggle_clicks)
        self.tray.exit_requested.connect(self.exit_app)

        self.app.aboutToQuit.connect(self.shutdown)

    def _register_emergency_hotkey(self, combo: str) -> None:
        ok, msg = self.hotkey.register(combo)
        self.dashboard.set_hotkey_status(msg, ok=ok)
        if not ok:
            logger.warning("Emergency hotkey registration failed: %s", msg)

    def _on_hotkey_apply(self, combo: str) -> None:
        ok, msg = self.hotkey.register(combo)
        self.dashboard.set_hotkey_status(msg, ok=ok)
        if ok:
            self.settings.desktop.emergency_hotkey = combo
            self.settings.save()

    def _on_emergency_hotkey(self) -> None:
        logger.info("Emergency stop hotkey triggered: disabling tracking immediately")
        self._emergency_stopped = True
        self.stop_tracking(status_label="EMERGENCY STOP", rearm_standby=False)
        self.tray.notify("EYE68 Tracking Disabled", "Stopped via emergency keyboard shortcut.")

    def _on_startup_toggled(self, enabled: bool) -> None:
        ok, msg = set_startup_enabled(enabled)
        if ok:
            self.settings.desktop.launch_at_startup = enabled
            self.settings.save()
        else:
            self.dashboard.set_startup_checkbox(get_startup_enabled())
            self.dashboard.show_error("Startup Setting Failed", msg)

    def _open_data_dir(self) -> None:
        self.settings.ensure_dirs()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.settings.data_dir)))

    def _tray_calibrate(self) -> None:
        self.dashboard.restore_and_focus()
        pts = int(self.settings.calibration.grid_points)
        name = self.settings.calibration.active_profile_name or "default"
        self.start_calibration(pts, name)

    def _tray_toggle_overlay(self) -> None:
        new_state = not self.settings.overlay.enabled
        self.dashboard.btn_overlay.setChecked(new_state)
        self._on_overlay_toggled(new_state)
        self.settings.save()

    def _tray_toggle_clicks(self, enabled: bool) -> None:
        self.settings.interaction.enable_click_actions = bool(enabled)
        self.click_executor.enabled = bool(enabled)
        self.dashboard.set_click_actions_checkbox(bool(enabled))
        self.settings.save()

    def _on_grid_mode_toggled(self, enabled: bool) -> None:
        flag = bool(enabled)
        self.settings.grid.enabled = flag
        self.dashboard.set_grid_mode_ui(flag)
        self.tray.set_grid_mode_checked(flag)
        self.grid_overlay.update_config(self.settings.grid, self.screen_info)
        self._active_grid_cell = None
        self._active_grid_frac = 0.0
        self._pending_grid_cell = None
        self._pending_grid_since_ts = 0.0
        self._last_grid_render_key = None
        self._last_grid_sig = (
            flag,
            int(self.settings.grid.rows),
            int(self.settings.grid.cols),
            bool(self.settings.grid.scan_full_cell),
        )
        self._clear_discovery_ring()
        if flag and self.pipeline.is_running and self._cal_window is None and self._acc_window is None:
            self.grid_overlay.update_state(-1, 0.0, circle_phys=None, is_steering=False)
        else:
            self.grid_overlay.hide_overlay()
        self.settings.save()

    def _on_grid_visibility_toggled(self, visible: bool) -> None:
        flag = bool(visible)
        self.settings.grid.show_grid_overlay = flag
        self.grid_overlay.update_config(self.settings.grid, self.screen_info)
        if not flag:
            self.grid_overlay.hide_overlay()
        elif self.settings.grid.enabled and self.pipeline.is_running and self._cal_window is None and self._acc_window is None:
            idx = self._active_grid_cell.index if self._active_grid_cell is not None else -1
            self.grid_overlay.update_state(idx, self._active_grid_frac, circle_phys=None, is_steering=False)
        self.dashboard.set_grid_visibility_ui(flag)
        self.tray.set_grid_visibility_checked(flag)
        self.settings.save()

    def _on_circle_visibility_toggled(self, visible: bool) -> None:
        flag = bool(visible)
        self.settings.interaction.show_circle = flag
        self.discovery_overlay.set_show_circle(flag)
        self.grid_overlay.set_show_circle(flag)
        self.dashboard.set_show_circle_ui(flag)
        self.tray.set_circle_checked(flag)
        self.settings.save()

    def _clear_discovery_ring(self) -> None:
        self._ring_active = False
        self._ring_scanning = False
        self._ring_clip_rect_phys = None
        self._ring_hold_anchor = True
        self._detected_elements = []
        self._selected_element_idx = -1
        self._active_scan_id = 0
        self._last_scanned_grid_cell_idx = None
        self._last_scan_fg_hwnd = 0
        self._empty_rescan_after_ts = 0.0
        self._empty_rescan_count = 0
        self._ring_radius_phys = float(self.settings.interaction.ring_radius_px)
        self.pipeline.release_ring_hold()
        self.pipeline.release_element_lock()
        self.discovery_overlay.clear()

    def _trigger_discovery_scan(
        self,
        center_x: float,
        center_y: float,
        *,
        radius_override: float | None = None,
        clip_rect: tuple[int, int, int, int] | None = None,
        hold_anchor: bool = True,
        max_elements_override: int | None = None,
    ) -> None:
        if not self.settings.interaction.enable_discovery_ring:
            return
        self._scan_seq += 1
        scan_id = self._scan_seq
        self._active_scan_id = scan_id
        self._ring_active = True
        self._ring_scanning = True
        self._ring_center_phys = (float(center_x), float(center_y))
        self._ring_radius_phys = (
            float(radius_override)
            if radius_override is not None
            else float(self.settings.interaction.ring_radius_px)
        )
        self._ring_clip_rect_phys = clip_rect
        self._ring_hold_anchor = bool(hold_anchor)
        self._ring_pinned_until_ts = time.perf_counter() + 0.55
        self._detected_elements = []
        self._selected_element_idx = -1
        if self._ring_hold_anchor:
            # Pin cursor firmly at the ring center while scanning so it cannot jump away mid-scan.
            self.pipeline.hold_ring_anchor(
                center_x,
                center_y,
                self._ring_radius_phys,
                time.perf_counter(),
            )

        # UI Automation uses global desktop pixels. Qt on Windows keeps
        # screen origins in native desktop coordinates, even at mixed DPI.
        ox, oy = self.screen_info.logical_x, self.screen_info.logical_y
        desktop_clip = None
        if clip_rect is not None:
            l, t, r, b = clip_rect
            desktop_clip = (l + ox, t + oy, r + ox, b + oy)

        def _on_done(rid: int, elems: list[DetectedElement]) -> None:
            local = [replace(el, left=el.left - ox, top=el.top - oy,
                             right=el.right - ox, bottom=el.bottom - oy) for el in elems]
            with self._scan_lock:
                if rid == self._active_scan_id:
                    self._pending_scan = (rid, local)

        self.discovery_overlay.update_state(
            center_phys=self._ring_center_phys,
            radius_phys=self._ring_radius_phys,
            elements=[],
            selected_index=-1,
            scanning=True,
            clip_rect_phys=self._ring_clip_rect_phys,
        )
        max_el = (
            int(max_elements_override)
            if max_elements_override is not None
            else int(self.settings.interaction.max_detected_elements)
        )
        self.element_detector.request_scan(
            request_id=scan_id,
            center_x=center_x + ox,
            center_y=center_y + oy,
            radius_px=self._ring_radius_phys,
            max_elements=max_el,
            callback=_on_done,
            clip_rect=desktop_clip,
        )

    @staticmethod
    def _current_external_fg_hwnd() -> int | None:
        """Return foreground HWND when it belongs to another process (None for EYE68/non-Win32)."""
        if sys.platform != "win32":
            return None
        try:
            import win32gui
            import win32process

            hwnd = int(win32gui.GetForegroundWindow() or 0)
            if hwnd:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if int(pid) == os.getpid():
                    return None
            return hwnd
        except Exception:
            return None

    def _trigger_scan_for_current_mode(
        self,
        fallback_x: float,
        fallback_y: float,
        *,
        hold_anchor: bool = True,
    ) -> None:
        ext_fg = self._current_external_fg_hwnd()
        if ext_fg is not None:
            self._last_scan_fg_hwnd = ext_fg
        if self.settings.grid.enabled and self._active_grid_cell is not None:
            cell = self._active_grid_cell
            cx, cy = cell.center_phys
            full_cell = self.settings.grid.scan_full_cell
            self._last_scanned_grid_cell_idx = cell.index
            self._trigger_discovery_scan(
                cx,
                cy,
                radius_override=cell.enclosing_radius_phys if full_cell else None,
                clip_rect=cell.rect_tuple if full_cell else None,
                hold_anchor=hold_anchor,
                max_elements_override=max(
                    int(self.settings.interaction.max_detected_elements),
                    int(self.settings.grid.max_elements_per_cell),
                ),
            )
            return
        self._trigger_discovery_scan(fallback_x, fallback_y, hold_anchor=hold_anchor)

    def _handle_pinch_cycle(self, now_ts: float) -> None:
        if not self._ring_active:
            self._trigger_scan_for_current_mode(self._cursor_phys[0], self._cursor_phys[1], hold_anchor=True)
            return
        if not self._detected_elements:
            if not self._ring_scanning:
                self._trigger_scan_for_current_mode(self._ring_center_phys[0], self._ring_center_phys[1], hold_anchor=True)
            return
        self._selected_element_idx = (self._selected_element_idx + 1) % len(self._detected_elements)
        elem = self._detected_elements[self._selected_element_idx]
        ex, ey = elem.center_phys
        self.pipeline.snap_to_element(ex, ey, now_ts)
        self._cursor_phys = (ex, ey)
        self.overlay.update_cursor_physical(
            ex,
            ey,
            fade_opacity=1.0,
            is_frozen=False,
            smooth_glide=True,
            glide_ms=180.0,
            now_ts=now_ts,
        )
        self.discovery_overlay.update_state(
            center_phys=self._ring_center_phys,
            radius_phys=self._ring_radius_phys,
            elements=self._detected_elements,
            selected_index=self._selected_element_idx,
            scanning=False,
            clip_rect_phys=self._ring_clip_rect_phys,
        )
        logger.info("Snapped virtual cursor to element %d/%d: %s", self._selected_element_idx + 1, len(self._detected_elements), elem.label)

    def _handle_finger_click(self, double: bool) -> None:
        if 0 <= self._selected_element_idx < len(self._detected_elements):
            tx, ty = self._detected_elements[self._selected_element_idx].center_phys
        else:
            tx, ty = self.overlay.displayed_position if self.overlay.isVisible() else self._cursor_phys
            tx, ty = self.screen_info.clamp_physical(tx, ty)
        if self.screen_info.clamp_physical(tx, ty) != (tx, ty):
            return
        fired = self.click_executor.click(tx + self.screen_info.logical_x, ty + self.screen_info.logical_y,
                                          double=double)
        if fired:
            self.discovery_overlay.trigger_ripple(tx, ty, double=double)

    def _on_camera_state(self, state: CameraState, _message: str) -> None:
        self._last_camera_state = state

    def _refresh_grid_anchors(self) -> None:
        self._clear_discovery_ring()
        self._active_grid_cell = self._pending_grid_cell = None
        self._last_grid_render_key = None
        self._grid_anchors, self._grid_anchor_sigma, self._grid_cv_mean_px = build_calibration_anchors(
            self.pipeline.profile
        )
        if self._grid_anchors:
            logger.info(
                "Loaded %d calibration grid anchors (sigma=%.2f, cv_mean=%.1f px)",
                len(self._grid_anchors),
                self._grid_anchor_sigma,
                self._grid_cv_mean_px,
            )

    def _load_active_profile(self) -> None:
        name = self.settings.calibration.active_profile_name
        if not name:
            self.pipeline.set_profile(None)
            self.dashboard.show_profile(None)
            self._refresh_grid_anchors()
            return
        try:
            prof = load_profile(name, self.settings.profiles_dir)
            self.pipeline.set_profile(prof)
            self._refresh_grid_anchors()
            self.dashboard.show_profile(prof)
            logger.info("Loaded calibration profile '%s'", name)
        except FileNotFoundError:
            self.pipeline.set_profile(None)
            self._refresh_grid_anchors()
            self.dashboard.show_profile(None)
        except Exception as exc:
            self.pipeline.set_profile(None)
            self.dashboard.refresh_profiles(select_name="")
            logger.warning("Failed loading profile '%s': %s", name, exc)
            self._refresh_grid_anchors()
            self.dashboard.show_profile(None)

    def show(self, start_minimized: bool = False) -> None:
        if start_minimized and self.tray.is_available:
            self.dashboard.hide()
            self.tray.notify("EYE68 started", "Running in the system tray.")
        else:
            self.dashboard.show()
        if self._standby_enabled():
            self._start_two_hand_standby()

    def _standby_enabled(self) -> bool:
        return (not self._emergency_stopped and self.settings.interaction.enable_hand_gestures
                and self.settings.interaction.two_hand_start_enabled)

    def _start_two_hand_standby(self, cooldown_sec: float = 0.0, *, require_release: bool = False) -> None:
        if self.pipeline.is_running or self._is_shutting_down:
            return
        if not self._standby_enabled():
            return
        if not self.settings.tracking.resolved_model_path().is_file():
            return
        if not self.settings.interaction.resolved_hand_model_path().is_file():
            logger.warning("2-hand auto-start skipped: hand_landmarker.task not found")
            return
        self._two_hand_starter.hold_frames = max(1, int(self.settings.interaction.two_hand_start_hold_frames))
        self._two_hand_starter.reset()
        if cooldown_sec > 0.0 or require_release:
            self._two_hand_starter.disarm_until(
                time.perf_counter() + float(cooldown_sec),
                require_release=require_release,
            )
        self._standby_last_hand_ts = -1.0
        self._standby_active = True
        self.hand_tracker.set_standby_only(True)
        self.pipeline.camera.start()
        self.hand_tracker.start()
        self._standby_timer.start()
        self.dashboard.set_running_state(False, "STANDBY (2 HANDS)")
        self.tray.set_running(False, "Standby — 2 hands to start")

    def _stop_two_hand_standby(self, *, stop_camera: bool) -> None:
        self._standby_timer.stop()
        self._standby_active = False
        self.hand_tracker.set_standby_only(False)
        if stop_camera:
            self.hand_tracker.stop()
            self.pipeline.camera.stop()

    def _on_standby_tick(self) -> None:
        if not self._standby_active or self.pipeline.is_running or self._is_shutting_down:
            self._standby_timer.stop()
            return
        if not self._standby_enabled():
            self._stop_two_hand_standby(stop_camera=True)
            self.dashboard.set_running_state(False, "STOPPED")
            self.tray.set_running(False, "Stopped")
            return
        err = self.hand_tracker.last_error
        if err:
            logger.warning("2-hand standby stopped: %s", err)
            self._stop_two_hand_standby(stop_camera=True)
            self.dashboard.set_running_state(False, "STOPPED")
            self.tray.set_running(False, "Stopped")
            return
        snap = self.hand_tracker.get_latest_snapshot()
        if snap is None or snap.timestamp_sec == self._standby_last_hand_ts:
            return
        self._standby_last_hand_ts = snap.timestamp_sec
        if self._two_hand_starter.update(snap.hand_count, snap.timestamp_sec):
            logger.info("Two hands detected — starting EYE68 tracking")
            self.tray.notify("EYE68 Tracking Started", "Detected 2 hands — eye tracking is now active.")
            self.start_tracking(from_two_hands=True)
            return
        label = "STANDBY (1/2 HANDS)" if snap.hand_count == 1 else "STANDBY (2 HANDS)"
        self.dashboard.set_running_state(False, label)

    def start_tracking(self, *, from_two_hands: bool = False) -> None:
        model_path = self.settings.tracking.resolved_model_path()
        if not model_path.is_file():
            self.dashboard.show_error(
                "Missing Face Landmarker Model",
                f"Model file not found:\n{model_path}\n\n"
                "Re-run setup.bat (or setup_windows.ps1) to install face_landmarker.task for offline use.",
            )
            return
        self._emergency_stopped = False
        # Transition smoothly from 2-hand standby without closing/reopening the webcam.
        self._stop_two_hand_standby(stop_camera=False)
        self._two_hand_stopper.reset()
        self._two_hand_stopper.disarm_until(
            time.perf_counter() + (2.0 if from_two_hands else 1.0),
            require_release=from_two_hands,
        )
        self._stop_last_hand_ts = -1.0
        self._last_sample_time = None
        self._active_grid_cell = None
        self._active_grid_frac = 0.0
        self._pending_grid_cell = None
        self._pending_grid_since_ts = 0.0
        self._last_grid_render_key = None
        self._clear_discovery_ring()
        self.pipeline.start()
        if self.settings.grid.enabled:
            self.grid_overlay.update_config(self.settings.grid, self.screen_info)
            self.grid_overlay.update_state(-1, 0.0, circle_phys=None, is_steering=False)
        if self.settings.interaction.enable_hand_gestures:
            self.hand_tracker.start()
        else:
            self.hand_tracker.stop()
        self.element_detector.start()
        self._poll_timer.start()
        self.dashboard.set_running_state(True, "TRACKING")
        self.tray.set_running(True, "Tracking")

    def _cancel_sessions(self) -> None:
        if self._cal_window is not None:
            self._cal_window.close()
        if self._acc_window is not None:
            self._acc_window.close()

    def stop_tracking(
        self,
        status_label: str = "STOPPED",
        *,
        rearm_standby: bool | None = None,
        require_standby_release: bool = False,
    ) -> None:
        self._poll_timer.stop()
        self._cancel_sessions()
        self._stop_two_hand_standby(stop_camera=False)
        self.hand_tracker.stop()
        self.pipeline.set_move_gesture_active(False, time.perf_counter())
        self._clear_discovery_ring()
        self._active_grid_cell = None
        self._active_grid_frac = 0.0
        self._pending_grid_cell = None
        self._pending_grid_since_ts = 0.0
        self._last_grid_render_key = None
        self.grid_overlay.hide_overlay()
        self.pipeline.stop()
        self.overlay.hide()
        should_rearm = (
            (self._standby_enabled() and status_label not in ("EMERGENCY STOP", "ERROR"))
            if rearm_standby is None
            else bool(rearm_standby)
        )
        self.dashboard.set_running_state(False, status_label)
        self.tray.set_running(False, status_label.title())
        if should_rearm and not self._is_shutting_down:
            self._start_two_hand_standby(cooldown_sec=2.0, require_release=require_standby_release)

    def start_calibration(
        self,
        grid_points: int,
        profile_name: str,
        *,
        all_targets: list[tuple[float, float]] | None = None,
        initial_buffers: list[TargetSampleBuffer] | None = None,
        subset_target_ids: list[int] | None = None,
    ) -> None:
        if self._cal_window is not None or self._acc_window is not None:
            return
        if not self.pipeline.is_running:
            self.start_tracking()
            if not self.pipeline.is_running:
                return
        self.settings.calibration.grid_points = grid_points
        self.overlay.hide()
        self.grid_overlay.hide_overlay()
        self._clear_discovery_ring()

        session = CalibrationSession(
            settings=self.settings.calibration,
            screen=self.screen_info,
            backend_name=self.pipeline.backend.name,
            feature_names=self.pipeline.backend.feature_names,
            min_confidence=max(0.24, self.settings.tracking.min_gaze_confidence),
            profile_name=profile_name,
            all_targets=all_targets,
            initial_buffers=initial_buffers,
            subset_target_ids=subset_target_ids,
        )
        title = "EYE68 Weak-Point Retry" if subset_target_ids else "EYE68 Calibration"
        win = CalibrationWindow(
            session,
            target_screen=self.qscreen,
            accent_hex=self.settings.overlay.color_hex,
            title_label=title,
        )
        win.calibration_completed.connect(lambda payload, sess=session: self._on_calibration_completed(payload, sess))
        win.calibration_failed.connect(self._on_calibration_failed)
        win.calibration_cancelled.connect(self._on_calibration_cancelled)
        self._cal_window = win
        win.start_calibration(time.perf_counter())

    def start_drift_fix(self, num_points: int = 4) -> None:
        prof = self.pipeline.profile
        if prof is None:
            self.dashboard.show_error(
                "Not Calibrated",
                "Run full calibration first before running Quick Drift Fix.",
            )
            return
        if prof.backend_name != self.pipeline.backend.name:
            self.dashboard.show_error(
                "Backend Mismatch",
                f"Active profile '{prof.name}' was calibrated with '{prof.backend_name}', "
                f"but the current engine is '{self.pipeline.backend.name}'. Please recalibrate first.",
            )
            return
        if self._cal_window is not None or self._acc_window is not None:
            return
        if not self.pipeline.is_running:
            self.start_tracking()
            if not self.pipeline.is_running:
                return
        self.overlay.hide()
        self.grid_overlay.hide_overlay()
        self._clear_discovery_ring()
        session = DriftCalibrationSession(
            profile=prof,
            screen=self.screen_info,
            num_points=num_points,
            min_confidence=max(0.22, self.settings.tracking.min_gaze_confidence),
        )
        win = CalibrationWindow(
            session,
            target_screen=self.qscreen,
            accent_hex=self.settings.overlay.color_hex,
            title_label=f"EYE68 Quick Drift Fix ({num_points}-pt)",
        )
        win.calibration_completed.connect(self._on_drift_completed)
        win.calibration_failed.connect(self._on_calibration_failed)
        win.calibration_cancelled.connect(self._on_calibration_cancelled)
        self._cal_window = win
        win.start_calibration(time.perf_counter())

    def _on_drift_completed(self, session: DriftCalibrationSession) -> None:
        self._cal_window = None
        prof = session.profile
        save_profile(prof, self.settings.profiles_dir)
        self.pipeline.set_profile(prof)
        self._refresh_grid_anchors()
        self.dashboard.show_profile(prof)
        QMessageBox.information(
            self.dashboard,
            "Quick Drift Fix Applied",
            f"Updated drift offset for profile '{prof.name}'.\n\n"
            f"Estimated corner error: {session.before_error_px:.1f} px → {session.after_error_px:.1f} px",
        )

    def _on_calibration_completed(
        self,
        profile: CalibrationProfile,
        session: CalibrationSession,
    ) -> None:
        self._cal_window = None
        save_profile(profile, self.settings.profiles_dir)
        self.settings.calibration.active_profile_name = profile.name
        self.settings.save()
        self.pipeline.set_profile(profile)
        self._refresh_grid_anchors()
        self.dashboard.refresh_profiles(select_name=profile.name)
        self.dashboard.show_profile(profile)

        dlg = CalibrationResultDialog(profile, parent=self.dashboard)
        dlg.exec()
        if dlg.chosen_action == CalibrationResultDialog.ACTION_RETRY_WEAK and dlg.weak_ids:
            self.start_calibration(
                grid_points=profile.grid_points,
                profile_name=profile.name,
                all_targets=session.all_targets,
                initial_buffers=session.completed_buffers,
                subset_target_ids=dlg.weak_ids,
            )
        elif dlg.chosen_action == CalibrationResultDialog.ACTION_RECALIBRATE_ALL:
            self.start_calibration(grid_points=profile.grid_points, profile_name=profile.name)

    def _on_gaze_backend_changed(self, requested: str) -> None:
        previous = self.settings.tracking.gaze_backend
        self._cancel_sessions()
        try:
            active = self.pipeline.set_backend(requested)
        except Exception as exc:
            combo = self.dashboard.cmb_backend
            combo.blockSignals(True)
            combo.setCurrentIndex(combo.findData(previous))
            combo.blockSignals(False)
            self.dashboard.show_error("Gaze Engine Error", str(exc))
            return
        self.settings.tracking.gaze_backend = requested
        self.settings.save()
        self._load_active_profile()
        logger.info("Switched gaze backend to '%s'", active)

    def _on_calibration_failed(self, message: str) -> None:
        self._cal_window = None
        self.dashboard.show_error("Calibration Failed", message)

    def _on_calibration_cancelled(self) -> None:
        self._cal_window = None

    def start_accuracy_test(self, condition_label: str, num_targets: int) -> None:
        if self._cal_window is not None or self._acc_window is not None:
            return
        prof = self.pipeline.profile
        if prof is None:
            self.dashboard.show_error(
                "Not Calibrated",
                "Run calibration first so the accuracy test measures your calibrated model.",
            )
            return
        if not self.pipeline.is_running:
            self.start_tracking()
            if not self.pipeline.is_running:
                return
        self.overlay.hide()
        self.grid_overlay.hide_overlay()
        self._clear_discovery_ring()
        session = AccuracyTestSession(
            screen=self.screen_info,
            model_name=prof.model.model_name,
            num_targets=num_targets,
            condition_label=condition_label,
        )
        win = AccuracyTestWindow(session, target_screen=self.qscreen, accent_hex=self.settings.overlay.color_hex,
                                 filter_settings=self.settings.filter)
        win.test_failed.connect(self._on_accuracy_failed)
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

    def _on_accuracy_failed(self, message: str) -> None:
        self._acc_window = None
        self.dashboard.show_error("Accuracy test incomplete", message)

    def _on_accuracy_cancelled(self) -> None:
        self._acc_window = None

    def _on_overlay_toggled(self, enabled: bool) -> None:
        self.settings.overlay.enabled = enabled
        self.overlay.update_settings(self.settings.overlay, self.screen_info)

    def _on_camera_changed(self, device_index: int) -> None:
        self.settings.camera.device_index = device_index if device_index >= 0 else None
        self.settings.save()
        if self.pipeline.camera.is_running:
            self._cancel_sessions()
            self._clear_discovery_ring()
            self._active_grid_cell = self._pending_grid_cell = None
            self.pipeline.set_profile(self.pipeline.profile)
            self.pipeline.switch_camera(self.settings.camera.device_index)

    def _on_profile_selected(self, name: str) -> None:
        if not name:
            self.settings.calibration.active_profile_name = ""
            self.settings.save()
            self.pipeline.set_profile(None)
            self._refresh_grid_anchors()
            self.dashboard.show_profile(None)
            return
        try:
            prof = load_profile(name, self.settings.profiles_dir)
            self.pipeline.set_profile(prof)
            self._refresh_grid_anchors()
            self.dashboard.show_profile(prof)
            self.settings.calibration.active_profile_name = prof.name
            self.settings.save()
        except Exception as exc:
            current = self.pipeline.profile
            self.dashboard.refresh_profiles(select_name=current.name if current else "")
            self.dashboard.show_error("Profile Load Error", str(exc))

    def _on_profile_deleted(self, name: str) -> None:
        delete_profile(name, self.settings.profiles_dir)
        if self.settings.calibration.active_profile_name == name:
            self.settings.calibration.active_profile_name = ""
            self.pipeline.set_profile(None)
            self._refresh_grid_anchors()
            self.dashboard.show_profile(None)
            self.settings.save()
        self.dashboard.refresh_profiles(select_name="")

    def _motion_signature(self) -> tuple[bool, bool, bool]:
        f = self.settings.filter
        return (f.open_hand_move_enabled and self.settings.interaction.enable_hand_gestures,
                f.blink_to_move_enabled, f.fixation_lock_enabled)

    def _on_settings_changed(self) -> None:
        self.pipeline.apply_filter_settings()
        self.overlay.update_settings(self.settings.overlay, self.screen_info)
        self.click_executor.enabled = bool(self.settings.interaction.enable_click_actions)
        self.tray.set_click_actions_checked(bool(self.settings.interaction.enable_click_actions))
        grid_sig = (
            bool(self.settings.grid.enabled),
            int(self.settings.grid.rows),
            int(self.settings.grid.cols),
            bool(self.settings.grid.scan_full_cell),
        )
        motion = self._motion_signature()
        grid_changed = grid_sig != self._last_grid_sig or motion != self._last_motion
        self._last_motion = motion
        self._last_grid_sig = grid_sig
        self.tray.set_grid_mode_checked(bool(self.settings.grid.enabled))
        self.tray.set_grid_visibility_checked(bool(self.settings.grid.show_grid_overlay))
        self.tray.set_circle_checked(bool(self.settings.interaction.show_circle))
        self.discovery_overlay.set_show_circle(bool(self.settings.interaction.show_circle))
        self.grid_overlay.set_show_circle(bool(self.settings.interaction.show_circle))
        self.grid_overlay.update_config(self.settings.grid, self.screen_info)
        if grid_changed:
            self._active_grid_cell = None
            self._active_grid_frac = 0.0
            self._pending_grid_cell = None
            self._pending_grid_since_ts = 0.0
            self._last_grid_render_key = None
            self._clear_discovery_ring()
        if not self.settings.grid.enabled:
            self.grid_overlay.hide_overlay()
        elif self.pipeline.is_running and self._cal_window is None and self._acc_window is None:
            idx = self._active_grid_cell.index if self._active_grid_cell is not None else -1
            self.grid_overlay.update_state(idx, self._active_grid_frac, circle_phys=None, is_steering=False)
        if not self.settings.interaction.enable_discovery_ring:
            self._clear_discovery_ring()
        if self.pipeline.is_running:
            if self.settings.interaction.enable_hand_gestures:
                self.hand_tracker.start()
            else:
                self.hand_tracker.stop()
        else:
            if self._standby_enabled() and not self._standby_active:
                self._start_two_hand_standby()
            elif not self._standby_enabled() and self._standby_active:
                self._stop_two_hand_standby(stop_camera=True)
                self.dashboard.set_running_state(False, "STOPPED")
                self.tray.set_running(False, "Stopped")
        self.settings.save()

    def _on_tick(self) -> None:
        err = self.pipeline.last_error
        if err:
            self.stop_tracking("ERROR")
            self.dashboard.show_error("Tracking Error", err)
            return

        if (self._last_camera_state == CameraState.ERROR
                and (self._cal_window is not None or self._acc_window is not None)):
            self._cancel_sessions()
            self.dashboard.show_error("Camera unavailable", self.pipeline.camera_status_message)
            return

        if self._last_camera_state in (CameraState.CONNECTING, CameraState.RECONNECTING, CameraState.ERROR):
            self.dashboard.set_running_state(True, self._last_camera_state.value.upper())
            self.tray.set_running(True, self._last_camera_state.value.title())
        elif self.pipeline.is_running:
            self.dashboard.set_running_state(True, "TRACKING")

        now_ui = time.perf_counter()

        # Consume finished background UIA element scan on the UI thread.
        pending = None
        with self._scan_lock:
            if self._pending_scan is not None:
                pending = self._pending_scan
                self._pending_scan = None
        if pending is not None:
            rid, elems = pending
            if rid == self._active_scan_id and self._ring_active:
                self._ring_scanning = False
                self._detected_elements = elems
                self._selected_element_idx = -1
                if elems:
                    self._empty_rescan_after_ts = 0.0
                    self._empty_rescan_count = 0
                elif self.settings.grid.enabled and self._empty_rescan_count < 1:
                    # Retry once after 650 ms in case a minimize/desktop transition was mid-flight.
                    self._empty_rescan_after_ts = now_ui + 0.65
                    self._empty_rescan_count += 1
                if self._ring_hold_anchor:
                    # Re-pin cursor at the ring center right as scan completes so glancing at
                    # newly highlighted element boxes inside the ring never shifts the cursor.
                    self.pipeline.hold_ring_anchor(
                        self._ring_center_phys[0],
                        self._ring_center_phys[1],
                        self._ring_radius_phys,
                        now_ui,
                    )
                    self._ring_pinned_until_ts = now_ui + 0.55
                    self._cursor_phys = self._ring_center_phys
                self.discovery_overlay.update_state(
                    center_phys=self._ring_center_phys,
                    radius_phys=self._ring_radius_phys,
                    elements=self._detected_elements,
                    selected_index=-1,
                    scanning=False,
                    clip_rect_phys=self._ring_clip_rect_phys,
                )

        # Sync open-hand move gesture -> unlocks eye movement (fist / lowered = locked dead-still!).
        hand_snap = self.hand_tracker.get_latest_snapshot()
        if hand_snap and (now_ui - hand_snap.timestamp_sec > 0.35 or not self.settings.interaction.enable_hand_gestures):
            hand_snap = None
        if self.hand_tracker.last_error and self.settings.filter.open_hand_move_enabled and self.settings.interaction.enable_hand_gestures:
            self.dashboard.select_motion("free")
        # Two open hands held steady -> stop tracking back into standby (requires hand release to avoid bounce).
        if (
            hand_snap is not None
            and self.settings.interaction.two_hand_start_enabled
            and self.settings.interaction.enable_hand_gestures
            and self._cal_window is None
            and self._acc_window is None
            and hand_snap.timestamp_sec != self._stop_last_hand_ts
        ):
            self._stop_last_hand_ts = hand_snap.timestamp_sec
            if self._two_hand_stopper.update(hand_snap.open_hand_count, hand_snap.timestamp_sec):
                logger.info("Two open hands detected — stopping EYE68 tracking")
                self.tray.notify("EYE68 Tracking Stopped", "Detected 2 open hands — tracking returned to standby.")
                self.stop_tracking(status_label="STOPPED", rearm_standby=True, require_standby_release=True)
                return
        hand_steering = bool(
            self.settings.filter.open_hand_move_enabled
            and self.settings.interaction.enable_hand_gestures
            and hand_snap is not None
            and hand_snap.move_cursor_active
        )
        if self._cal_window is not None or self._acc_window is not None:
            self.pipeline.set_move_gesture_active(False, now_ui)
        else:
            self.pipeline.set_move_gesture_active(hand_steering, now_ui)
            # In free-cursor mode, hide the discovery ring while actively steering.
            # In Grid Mode, keep the current cell's numbered elements visible until you move cells!
            if hand_steering and self._ring_active:
                if not self.settings.grid.enabled:
                    self._clear_discovery_ring()
                elif self._selected_element_idx >= 0:
                    self._selected_element_idx = -1
                    self.discovery_overlay.update_state(
                        center_phys=self._ring_center_phys, radius_phys=self._ring_radius_phys,
                        elements=self._detected_elements, selected_index=-1, scanning=self._ring_scanning,
                        clip_rect_phys=self._ring_clip_rect_phys,
                    )

        # Always drain events, including while testing. Never replay a stale
        # click after a blink, camera dropout, dialog or movement gesture.
        snap = self.pipeline.get_latest_snapshot()
        fresh = bool(snap and snap.features and snap.features.is_valid
                     and not snap.stabilized.is_outlier and now_ui - snap.timestamp_sec < 0.25)
        events = self.hand_tracker.drain_events(now_ui)
        if (fresh and self._last_sample_time is not None and self._cal_window is None and self._acc_window is None
                and self.settings.interaction.enable_hand_gestures and not hand_steering
                and not self.app.activeModalWidget()):
            for ev in events:
                if now_ui - ev.timestamp > 0.35:
                    continue
                if ev.event_type == GestureEventType.PINCH_CYCLE:
                    self._handle_pinch_cycle(now_ui)
                elif ev.event_type == GestureEventType.SINGLE_CLICK:
                    self._handle_finger_click(double=False)
                elif ev.event_type == GestureEventType.DOUBLE_CLICK:
                    self._handle_finger_click(double=True)

        if snap is None:
            self.overlay.hide()
            return

        is_new_frame = snap.timestamp_sec != self._last_sample_time
        self._last_sample_time = snap.timestamp_sec
        cell_prefix = (
            f"{self._active_grid_cell.label} • "
            if self.settings.grid.enabled and self._active_grid_cell is not None
            else ""
        )
        elem_text = f"{cell_prefix}—" if cell_prefix else "—"
        if self._ring_scanning:
            elem_text = f"{cell_prefix}Scanning…"
        elif self._ring_active:
            if 0 <= self._selected_element_idx < len(self._detected_elements):
                el = self._detected_elements[self._selected_element_idx]
                elem_text = f"{cell_prefix}{self._selected_element_idx + 1}/{len(self._detected_elements)}: {el.label}"
            else:
                elem_text = f"{cell_prefix}{len(self._detected_elements)} detected (3-finger pinch to cycle)"

        in_session = self._cal_window is not None or self._acc_window is not None
        if is_new_frame:
            self.dashboard.update_telemetry(snap, hand_snapshot=hand_snap, elements_text=elem_text)
            if self.pipeline.is_running and snap.frame_bgr is not None:
                self.tray.set_running(True, f"Tracking ({snap.processing_fps:.0f} FPS)")
            if self._cal_window is not None:
                self._cal_window.feed_sample(snap.features, snap.head_pose, snap.timestamp_sec)
            if self._acc_window is not None:
                valid = bool(snap.features and snap.features.is_valid and snap.is_calibrated)
                confidence = snap.features.confidence if snap.features else 0.0
                self._acc_window.feed_sample(snap.raw_px, confidence, snap.latency_ms, valid, snap.timestamp_sec)

        if in_session:
            return

        stab = snap.stabilized if is_new_frame else self.pipeline.tick_fade(now_ui)
        grid_enabled = bool(self.settings.grid.enabled)
        ring_r = float(self.settings.interaction.ring_radius_px)

        if grid_enabled and self.grid_overlay.cells:
            # Fixation glides may be shorter than the dwell. Continue
            # evaluating a parked gaze unless hand gating is active.
            gated = self.settings.filter.open_hand_move_enabled and self.settings.interaction.enable_hand_gestures
            is_steering_grid = bool(
                stab.valid
                and fresh and (hand_steering or not gated)
                and not stab.is_element_locked
            )
            prev_cell_idx = self._active_grid_cell.index if self._active_grid_cell is not None else None
            if (is_steering_grid or self._active_grid_cell is None) and fresh and is_new_frame:
                prof = self.pipeline.profile
                matching_model = (
                    prof.model
                    if (
                        prof is not None
                        and snap.features is not None
                        and prof.backend_name == snap.features.backend_name
                    )
                    else None
                )
                feat_vec = snap.features.feature_vector if snap.features is not None else None
                cand_cell, cand_frac, eff_r = select_grid_cell_calibrated(
                    self.grid_overlay.cells,
                    self.screen_info,
                    stab.x,
                    stab.y,
                    ring_r,
                    # While parked, use the locked position alone. Raw eye
                    # features may already be exploring another part of the screen.
                    feature_vector=feat_vec if not stab.is_locked or self._active_grid_cell is None else None,
                    model=matching_model,
                    anchors=self._grid_anchors if matching_model is not None else None,
                    anchor_sigma=self._grid_anchor_sigma,
                    cv_mean_px=self._grid_cv_mean_px if matching_model is not None else 0.0,
                    current_cell=self._active_grid_cell,
                    switch_margin=float(self.settings.grid.switch_margin),
                    use_calibration_match=bool(self.settings.grid.use_calibration_matching),
                )
                dwell_s = max(0.0, float(self.settings.grid.cell_switch_dwell_ms) / 1000.0)
                if self._active_grid_cell is None:
                    self._active_grid_cell = cand_cell
                    self._active_grid_frac = cand_frac
                    self._pending_grid_cell = None
                elif cand_cell.index == self._active_grid_cell.index:
                    self._active_grid_frac = cand_frac
                    self._pending_grid_cell = None
                else:
                    if (
                        self._pending_grid_cell is None
                        or self._pending_grid_cell.index != cand_cell.index
                    ):
                        self._pending_grid_cell = cand_cell
                        self._pending_grid_since_ts = now_ui
                    if (now_ui - self._pending_grid_since_ts) >= dwell_s:
                        self._active_grid_cell = cand_cell
                        self._active_grid_frac = cand_frac
                        self._pending_grid_cell = None
                cell = self._active_grid_cell
                self._cursor_phys = cell.center_phys
                render_key = (cell.index, round(self._active_grid_frac * 100), is_steering_grid,
                              round(stab.x), round(stab.y), round(eff_r))
                if render_key != self._last_grid_render_key:
                    self._last_grid_render_key = render_key
                    self.grid_overlay.update_state(
                        cell.index, self._active_grid_frac,
                        circle_phys=(stab.x, stab.y, eff_r) if is_steering_grid else None,
                        is_steering=is_steering_grid,
                    )
            elif not is_steering_grid:
                self._pending_grid_cell = None
                idx = self._active_grid_cell.index if self._active_grid_cell is not None else -1
                render_key = (idx, round(self._active_grid_frac * 100), False)
                if render_key != self._last_grid_render_key:
                    self._last_grid_render_key = render_key
                    self.grid_overlay.update_state(
                        idx, self._active_grid_frac, circle_phys=None, is_steering=False,
                    )
                if self._active_grid_cell is not None and not stab.is_element_locked and not self._ring_active:
                    self._cursor_phys = self._active_grid_cell.center_phys

            # Whenever Grid Mode moves into a confirmed cell, immediately scan & number
            # ONLY the elements belonging to that grid cell!
            if (
                self._active_grid_cell is not None
                and self.settings.interaction.enable_discovery_ring
                and stab.valid and fresh
            ):
                cur_cell = self._active_grid_cell
                cell_changed = cur_cell.index != prev_cell_idx
                if cell_changed:
                    self._empty_rescan_after_ts = 0.0
                    self._empty_rescan_count = 0
                ext_fg = self._current_external_fg_hwnd()
                fg_changed = (
                    ext_fg is not None
                    and ext_fg != self._last_scan_fg_hwnd
                    and not self._ring_scanning
                    and not stab.is_element_locked
                )
                empty_retry_due = (
                    self._empty_rescan_after_ts > 0.0
                    and now_ui >= self._empty_rescan_after_ts
                    and not self._ring_scanning
                )
                if (
                    cell_changed
                    or self._last_scanned_grid_cell_idx != cur_cell.index
                    or fg_changed
                    or empty_retry_due
                ):
                    if fg_changed:
                        self._empty_rescan_after_ts = 0.0
                        self._empty_rescan_count = 0
                    elif empty_retry_due:
                        self._empty_rescan_after_ts = 0.0
                    self._trigger_scan_for_current_mode(
                        cur_cell.center_phys[0],
                        cur_cell.center_phys[1],
                        hold_anchor=False,
                    )
                elif self._ring_scanning:
                    self.discovery_overlay.update()
        else:
            if not stab.is_element_locked and not self._ring_active:
                self._cursor_phys = (stab.x, stab.y)

        # Manage discovery ring lifecycle automatically from fixation-lock state (free mode)
        # or keep active grid cell's numbered elements visible (grid mode).
        if not stab.valid or not self.settings.interaction.enable_discovery_ring:
            if self._ring_active:
                self._clear_discovery_ring()
        elif not grid_enabled:
            if hand_steering:
                if self._ring_active:
                    self._clear_discovery_ring()
            elif fresh and stab.is_locked and stab.locked_duration_ms >= float(self.settings.interaction.ring_appear_delay_ms):
                if not self._ring_active:
                    self._trigger_scan_for_current_mode(stab.x, stab.y)
                elif self._ring_scanning:
                    # Animate radar sweep while scan is running.
                    self.discovery_overlay.update()
            elif not stab.is_locked and self._ring_active and now_ui >= self._ring_pinned_until_ts:
                self._clear_discovery_ring()

        # Keep click ripple animated smoothly even when ring itself is stationary.
        if self.discovery_overlay.isVisible() and (now_ui - self.discovery_overlay._ripple_start_ts) <= 0.48:
            self.discovery_overlay.update()

        use_smooth_glide = bool(
            stab.is_element_locked
            or (grid_enabled and self._active_grid_cell is not None)
            or (not grid_enabled and not self._ring_active)
        )
        draw_x, draw_y = self._cursor_phys
        if stab.is_element_locked:
            glide_ms = 180.0
        elif grid_enabled and self._active_grid_cell is not None:
            glide_ms = float(self.settings.grid.cursor_glide_ms)
        else:
            # Fixation and blink glides already interpolate at display rate.
            # Continuous motion needs only a short bridge between frames.
            glide_ms = 78.0
            if not hand_steering and not stab.is_locked and (
                    self.settings.filter.fixation_lock_enabled or self.settings.filter.blink_to_move_enabled):
                use_smooth_glide = False
        self.overlay.update_cursor_physical(
            phys_x=draw_x,
            phys_y=draw_y,
            fade_opacity=stab.opacity,
            is_frozen=stab.is_frozen or (not fresh and stab.opacity > 0 and snap.raw_px is None),
            smooth_glide=use_smooth_glide,
            glide_ms=glide_ms,
            now_ts=now_ui,
        )

    def exit_app(self) -> None:
        self.dashboard.allow_close()
        self.shutdown()
        self.app.quit()

    def shutdown(self) -> None:
        if self._is_shutting_down:
            return
        self._is_shutting_down = True
        self._poll_timer.stop()
        self._cancel_sessions()
        self._stop_two_hand_standby(stop_camera=False)
        self.hotkey.unregister()
        self.tray.hide()
        self.hand_tracker.stop()
        self.element_detector.stop()
        self.discovery_overlay.clear()
        self.grid_overlay.hide_overlay()
        self.overlay.hide()
        self.pipeline.close()
        self.settings.save()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EYE68 — Eye-Controlled Virtual Cursor")
    parser.add_argument("--minimized", action="store_true", help="Start minimized to the system tray.")
    parser.add_argument("--self-test", action="store_true", help="Run standalone runtime verification and exit.")
    parser.add_argument("--no-camera", action="store_true", help="Skip webcam capture during self-test.")
    parser.add_argument("--self-test-out", type=str, default="", help="Optional JSON output path for --self-test.")
    args, qt_args = parser.parse_known_args(argv)

    _enable_dpi_awareness()
    log_path = _configure_logging()
    logger.info("Starting EYE68 v%s (compiled=%s, log=%s)", APP_VERSION, is_compiled(), log_path)

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("EYE68")
    app.setApplicationVersion(APP_VERSION)
    app.setQuitOnLastWindowClosed(False)
    icon_file = app_icon_path()
    if icon_file.is_file():
        app.setWindowIcon(QIcon(str(icon_file)))

    if args.self_test:
        return _run_self_test(app, output_path=args.self_test_out, no_camera=args.no_camera)

    guard = SingleInstanceGuard()
    if not guard.try_acquire():
        logger.info("Another EYE68 instance is already running; requesting focus and exiting.")
        guard.notify_existing()
        return 0

    controller = Eye68Controller(app)
    guard.set_activate_callback(controller.dashboard.restore_and_focus)
    start_min = args.minimized or controller.settings.desktop.start_minimized
    controller.show(start_minimized=start_min)
    try:
        return app.exec()
    finally:
        controller.shutdown()
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())
