"""Native Windows system tray icon and menu for EYE68."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from config.paths import app_icon_path


class Eye68TrayIcon(QObject):
    """System tray integration with Start, Stop, Calibrate, Settings, and Exit actions."""

    show_dashboard_requested = Signal()
    start_tracking_requested = Signal()
    stop_tracking_requested = Signal()
    calibrate_requested = Signal()
    settings_requested = Signal()
    toggle_overlay_requested = Signal()
    toggle_grid_mode_requested = Signal(bool)
    toggle_grid_visibility_requested = Signal(bool)
    toggle_circle_requested = Signal(bool)
    toggle_click_actions_requested = Signal(bool)
    exit_requested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(parent)
        icon_file = app_icon_path()
        self._tray.setIcon(QIcon(str(icon_file)) if icon_file.is_file() else QIcon())
        self._tray.setToolTip("EYE68 — Stopped")

        self._menu = QMenu()
        self._act_show = QAction("Open EYE68", self._menu)
        self._act_show.triggered.connect(self.show_dashboard_requested.emit)
        self._menu.addAction(self._act_show)
        self._menu.addSeparator()

        self._act_start = QAction("Start Tracking", self._menu)
        self._act_start.triggered.connect(self.start_tracking_requested.emit)
        self._menu.addAction(self._act_start)

        self._act_stop = QAction("Stop Tracking", self._menu)
        self._act_stop.triggered.connect(self.stop_tracking_requested.emit)
        self._menu.addAction(self._act_stop)

        self._act_calibrate = QAction("Calibrate", self._menu)
        self._act_calibrate.triggered.connect(self.calibrate_requested.emit)
        self._menu.addAction(self._act_calibrate)

        self._act_overlay = QAction("Toggle Virtual Cursor", self._menu)
        self._act_overlay.triggered.connect(self.toggle_overlay_requested.emit)
        self._menu.addAction(self._act_overlay)

        self._act_grid = QAction("Grid Snap", self._menu)
        self._act_grid.setCheckable(True)
        self._act_grid.setChecked(True)
        self._act_grid.toggled.connect(self.toggle_grid_mode_requested.emit)
        self._menu.addAction(self._act_grid)

        self._act_grid_vis = QAction("Show Grid Overlay", self._menu)
        self._act_grid_vis.setCheckable(True)
        self._act_grid_vis.setChecked(False)
        self._act_grid_vis.toggled.connect(self.toggle_grid_visibility_requested.emit)
        self._menu.addAction(self._act_grid_vis)

        self._act_circle = QAction("Show Circle", self._menu)
        self._act_circle.setCheckable(True)
        self._act_circle.setChecked(False)
        self._act_circle.toggled.connect(self.toggle_circle_requested.emit)
        self._menu.addAction(self._act_circle)

        self._act_clicks = QAction("Enable Click Actions", self._menu)
        self._act_clicks.setCheckable(True)
        self._act_clicks.setChecked(False)
        self._act_clicks.toggled.connect(self.toggle_click_actions_requested.emit)
        self._menu.addAction(self._act_clicks)

        self._menu.addSeparator()
        self._act_settings = QAction("Settings", self._menu)
        self._act_settings.triggered.connect(self.settings_requested.emit)
        self._menu.addAction(self._act_settings)

        self._menu.addSeparator()
        self._act_exit = QAction("Exit", self._menu)
        self._act_exit.triggered.connect(self.exit_requested.emit)
        self._menu.addAction(self._act_exit)

        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)
        self.set_running(False)

    @property
    def is_available(self) -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def show(self) -> None:
        if self.is_available:
            self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def notify(self, title: str, message: str, duration_ms: int = 3000) -> None:
        if self.is_available and self._tray.isVisible():
            self._tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, duration_ms)

    def set_click_actions_checked(self, enabled: bool) -> None:
        self._act_clicks.blockSignals(True)
        self._act_clicks.setChecked(bool(enabled))
        self._act_clicks.blockSignals(False)

    def set_grid_mode_checked(self, enabled: bool) -> None:
        self._act_grid.blockSignals(True)
        self._act_grid.setChecked(bool(enabled))
        self._act_grid.blockSignals(False)

    def set_grid_visibility_checked(self, visible: bool) -> None:
        self._act_grid_vis.blockSignals(True)
        self._act_grid_vis.setChecked(bool(visible))
        self._act_grid_vis.blockSignals(False)

    def set_circle_checked(self, visible: bool) -> None:
        self._act_circle.blockSignals(True)
        self._act_circle.setChecked(bool(visible))
        self._act_circle.blockSignals(False)

    def set_running(self, running: bool, status_text: str = "") -> None:
        if getattr(self, "_running_status", None) == (running, status_text):
            return
        self._running_status = (running, status_text)
        self._act_start.setEnabled(not running)
        self._act_stop.setEnabled(running)
        if status_text:
            self._tray.setToolTip(f"EYE68 — {status_text}")
        else:
            self._tray.setToolTip(f"EYE68 — {'Tracking' if running else 'Stopped'}")

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.Trigger,
        ):
            self.show_dashboard_requested.emit()
