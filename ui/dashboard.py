"""EYE68 debug dashboard: live webcam preview, telemetry, calibration, and tuning."""

from __future__ import annotations

import logging
import math
import time
import threading
from typing import Any

import cv2
import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QScrollArea,
    QSizePolicy,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from calibration.accuracy_test import AccuracyReport
from calibration.calibrator import CalibrationProfile, list_profiles
from camera.capture import detect_cameras
from config.paths import app_icon_path
from config.settings import APP_VERSION, AppSettings, ScreenInfo
from tracking.hand_tracker import HAND_CONNECTIONS, HandSnapshot
from tracking.pipeline import TrackingSnapshot
from ui.preview import CameraPreview

logger = logging.getLogger(__name__)

ACCENT_HEX = "#D4FF00"
ACCENT_BGR = (0, 255, 212)  # #D4FF00 in OpenCV BGR order

_STYLESHEET = """
QWidget {
    color: #E8EDF1;
    font-family: "Segoe UI";
    font-size: 13px;
}
QMainWindow, QWidget#root, QMessageBox { background: #0E1115; }
QFrame#panel, QGroupBox {
    background: #171C22;
    border: 1px solid #2B323B;
    border-radius: 12px;
}
QLabel, QCheckBox, QScrollArea, QWidget#page, QWidget#qt_scrollarea_viewport {
    background: transparent;
    border: none;
}
QLabel#heading { font-size: 16px; font-weight: 650; color: #F1F5F7; }
QLabel#muted { color: #A7B4C1; }
QLabel#eyebrow { color: #A4B1BE; font-size: 11px; font-weight: 700; letter-spacing: 1px; }
QLabel#value { font-size: 19px; font-weight: 600; }
QGroupBox {
    margin-top: 8px;
    padding: 18px 12px 12px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
    color: #CFD8E0;
}
QPushButton, QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {
    background-color: #232A33;
    border: 1px solid #343E49;
    border-radius: 7px;
    min-height: 20px;
    padding: 6px 10px;
}
QPushButton { font-weight: 600; }
QPushButton:hover, QComboBox:hover { background: #2D3641; border-color: #526073; }
QPushButton:pressed { background: #12161A; }
QPushButton:checked, QPushButton#outline {
    color: #D4FF00;
    border-color: #647632;
    background: #262F1B;
}
QPushButton#primaryBtn { background: #D4FF00; color: #101510; padding: 9px 22px; border: 0; }
QPushButton#primaryBtn:hover { background: #E1FF54; }
QPushButton#outline:hover, QPushButton:checked:hover { background: #354223; }
QPushButton:disabled, QComboBox:disabled, QCheckBox:disabled {
    color: #7D8998;
    border-color: #29313A;
    background: #191F26;
}
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #B4CD72;
}
QCheckBox { spacing: 7px; padding: 3px 0; }
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit { background: #10151B; padding: 5px 7px; }
QComboBox QAbstractItemView {
    background: #232A33; selection-background-color: #364125; selection-color: #D4FF00;
}
QProgressBar { background: #333C46; border: none; border-radius: 3px; }
QProgressBar::chunk { background: #D4FF00; border-radius: 3px; }
QTableWidget {
    background: #10151B; border: 1px solid #2B333C; gridline-color: #242C35;
    selection-background-color: #344052; border-radius: 6px;
}
QHeaderView::section { background: #232A33; color: #BDCAD5; padding: 5px; border: none; }
QTabWidget::pane { background: transparent; border: none; }
QTabBar, QTabBar::tab { background: #0E1115; }
QTabBar::tab {
    padding: 8px 12px; color: #A1AEBC; font-weight: 600;
    border-bottom: 2px solid #2B323B; margin-bottom: 4px;
}
QTabBar::tab:hover { color: #F0F4F8; }
QTabBar::tab:selected { color: #D4FF00; border-bottom-color: #D4FF00; }
QScrollBar:vertical { background: transparent; width: 9px; }
QScrollBar::handle:vertical { background: #42505D; min-height: 28px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""


def _label(text: str, kind: str = "muted") -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(kind)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def _panel(layout: QVBoxLayout, stretch: int = 0) -> QVBoxLayout:
    card = QFrame()
    card.setObjectName("panel")
    layout.addWidget(card, stretch)
    content = QVBoxLayout(card)
    content.setContentsMargins(17, 15, 17, 16)
    content.setSpacing(12)
    return content


def _page(tabs: QTabWidget, name: str) -> QVBoxLayout:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    page = QWidget()
    page.setObjectName("page")
    scroll.setWidget(page)
    tabs.addTab(scroll, name)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 7, 5, 0)
    layout.setSpacing(12)
    return layout


def _render_preview_frame(
    snapshot: TrackingSnapshot,
    settings: AppSettings,
    hand_snapshot: HandSnapshot | None = None,
) -> np.ndarray | None:
    """Draw eye contours, iris circles, pose axes, gaze vector, and hand skeleton onto preview."""
    if snapshot.frame_bgr is None:
        return None
    img = snapshot.frame_bgr.copy()
    h, w = img.shape[:2]
    mirror = settings.camera.mirror_preview
    if mirror:
        img = cv2.flip(img, 1)

    def map_pt(x: float, y: float) -> tuple[int, int]:
        px = (w - 1.0 - x) if mirror else x
        return (int(round(px)), int(round(y)))

    if snapshot.face is not None and settings.dashboard.show_mesh:
        for p in snapshot.face.landmarks_px[::3]:
            cv2.circle(img, map_pt(float(p[0]), float(p[1])), 1, (75, 85, 98), -1, cv2.LINE_AA)

    if snapshot.eyes is not None:
        for eye in (snapshot.eyes.left, snapshot.eyes.right):
            if settings.dashboard.show_eye_landmarks:
                pts = np.array([map_pt(float(p[0]), float(p[1])) for p in eye.contour_px], dtype=np.int32)
                color = (60, 80, 255) if eye.is_blinking else (160, 190, 210)
                cv2.polylines(img, [pts], True, color, 1, cv2.LINE_AA)

            if settings.dashboard.show_iris_landmarks:
                cx, cy = map_pt(eye.iris_center_px[0], eye.iris_center_px[1])
                rad = max(3, int(round(eye.iris_diameter_px * 0.5)))
                iris_col = (50, 90, 255) if eye.is_occluded else ACCENT_BGR
                cv2.circle(img, (cx, cy), rad, iris_col, 1, cv2.LINE_AA)
                cv2.circle(img, (cx, cy), 2, iris_col, -1, cv2.LINE_AA)
                if settings.dashboard.show_gaze_vector and snapshot.features is not None and snapshot.features.is_valid:
                    gx = snapshot.features.raw_gaze_x * (1 if mirror else -1)
                    gy = snapshot.features.raw_gaze_y
                    # Mirror preview already faces the user naturally: +gx points right.
                    ex = int(round(cx + gx * 26.0))
                    ey = int(round(cy + gy * 20.0))
                    cv2.arrowedLine(img, (cx, cy), (ex, ey), ACCENT_BGR, 1, cv2.LINE_AA, tipLength=0.35)

    if snapshot.head_pose is not None and snapshot.face is not None and settings.dashboard.show_head_pose_axes:
        nose = snapshot.face.landmarks_px[1, :2]
        origin = map_pt(float(nose[0]), float(nose[1]))
        axis_len = max(35.0, snapshot.head_pose.scale * w * 0.45)
        yr = snapshot.head_pose.yaw_rad
        pr = snapshot.head_pose.pitch_rad
        rr = snapshot.head_pose.roll_rad
        # Draw compact screen-facing X (red), Y (green), Z/forward (lime) triad from pose angles.
        dx_f = math.sin(yr) * axis_len
        dy_f = -math.sin(pr) * axis_len
        cv2.arrowedLine(
            img,
            origin,
            (int(round(origin[0] + dx_f)), int(round(origin[1] + dy_f))),
            (0, 255, 212),
            2,
            cv2.LINE_AA,
            tipLength=0.25,
        )
        dx_x = math.cos(rr) * axis_len * 0.55
        dy_x = math.sin(rr) * axis_len * 0.55
        cv2.line(
            img,
            origin,
            (int(round(origin[0] + dx_x)), int(round(origin[1] + dy_x))),
            (80, 90, 255),
            2,
            cv2.LINE_AA,
        )
        dx_y = math.sin(rr) * axis_len * 0.55
        dy_y = -math.cos(rr) * axis_len * 0.55
        cv2.line(
            img,
            origin,
            (int(round(origin[0] + dx_y)), int(round(origin[1] + dy_y))),
            (90, 230, 120),
            2,
            cv2.LINE_AA,
        )

    # Hand landmarks + pinch indicator for gesture feedback.
    if hand_snapshot is not None and hand_snapshot.landmarks_px is not None:
        pts_h = [map_pt(float(p[0]), float(p[1])) for p in hand_snapshot.landmarks_px]
        for a, b in HAND_CONNECTIONS:
            cv2.line(img, pts_h[a], pts_h[b], (140, 170, 190), 1, cv2.LINE_AA)
        for i, pt in enumerate(pts_h):
            col = ACCENT_BGR if i in (4, 8) else (200, 215, 225)
            rad = 4 if i in (4, 8) else 2
            cv2.circle(img, pt, rad, col, -1, cv2.LINE_AA)
        # Highlight line connecting thumb tip (4) and index tip (8).
        pinch_col = (0, 255, 212) if hand_snapshot.pinch_ratio <= settings.interaction.pinch_close_ratio else (180, 195, 210)
        cv2.line(img, pts_h[4], pts_h[8], pinch_col, 2, cv2.LINE_AA)
        cv2.rectangle(img, (10, h - 38), (min(w - 10, 310), h - 10), (16, 18, 22), -1)
        cv2.rectangle(img, (10, h - 38), (min(w - 10, 310), h - 10), ACCENT_BGR, 1)
        cv2.putText(
            img,
            hand_snapshot.gesture_state[:34],
            (18, h - 19),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.50,
            ACCENT_BGR,
            1,
            cv2.LINE_AA,
        )

    return img


class DashboardWindow(QMainWindow):
    """Main control and telemetry dashboard for EYE68 Phase 1."""

    start_requested = Signal()
    stop_requested = Signal()
    calibrate_requested = Signal(int, str)  # grid_points, profile_name
    drift_fix_requested = Signal(int)  # num_points (4 or 1)
    accuracy_test_requested = Signal(str, int)  # condition_label, num_targets
    overlay_toggled = Signal(bool)
    camera_changed = Signal(int)
    gaze_backend_changed = Signal(str)
    profile_selected = Signal(str)
    profile_deleted = Signal(str)
    grid_mode_toggled = Signal(bool)
    grid_visibility_toggled = Signal(bool)
    circle_visibility_toggled = Signal(bool)
    monitor_changed = Signal(str)
    startup_toggled = Signal(bool)
    hotkey_apply_requested = Signal(str)
    open_data_dir_requested = Signal()
    minimize_to_tray_notified = Signal()
    settings_changed = Signal()
    cameras_found = Signal(list)

    def __init__(self, settings: AppSettings, screen: ScreenInfo) -> None:
        super().__init__()
        self.settings = settings
        self.screen = screen
        self._last_preview_ts = 0.0
        self._is_running = False
        self._force_close = False
        self._notified_tray_once = False

        self.setWindowTitle(f"EYE68 v{APP_VERSION} — Eye-Controlled Virtual Cursor")
        icon_file = app_icon_path()
        if icon_file.is_file():
            self.setWindowIcon(QIcon(str(icon_file)))
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1140, available.width() - 40), min(740, available.height() - 60))
        self.setMinimumSize(880, 550)
        self.setStyleSheet(_STYLESHEET)

        self._build_ui()
        self.cameras_found.connect(self._show_cameras)
        self._show_cameras([])
        self.refresh_profiles()
        self.show_profile(None)
        self.set_running_state(False, "STOPPED")

    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(22, 17, 18, 18)
        outer.setSpacing(17)

        header = QHBoxLayout()
        header.setSpacing(14)
        title = QLabel("EYE68")
        title.setStyleSheet("font-size: 25px; font-weight: 800; color: #D4FF00; letter-spacing: 2px;")
        header.addWidget(title)
        self.lbl_screen_subtitle = _label(self._format_screen_subtitle())
        header.addWidget(self.lbl_screen_subtitle)
        header.addStretch()
        self.status_chip = QLabel()
        header.addWidget(self.status_chip)
        self.btn_start_stop = QPushButton("Start tracking")
        self.btn_start_stop.setObjectName("primaryBtn")
        self.btn_start_stop.clicked.connect(self._toggle_running)
        header.addWidget(self.btn_start_stop)
        outer.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(18)
        outer.addLayout(body, 1)
        left = QVBoxLayout()
        left.setSpacing(14)
        body.addLayout(left, 3)
        preview = _panel(left, 1)
        row = QHBoxLayout()
        row.addWidget(_label("Camera preview", "heading"))
        row.addStretch()
        self.lbl_signal = _label("Offline")
        row.addWidget(self.lbl_signal)
        preview.addLayout(row)
        self.preview_label = CameraPreview()
        preview.addWidget(self.preview_label, 1)
        opts = QHBoxLayout()
        opts.setSpacing(14)
        self.chk_mirror = QCheckBox("Mirror")
        self.chk_eye = QCheckBox("Eyes")
        self.chk_iris = QCheckBox("Iris & gaze")
        self.chk_axes = QCheckBox("Head pose")
        self.chk_mesh = QCheckBox("Mesh")
        for chk, enabled in (
            (self.chk_mirror, self.settings.camera.mirror_preview),
            (self.chk_eye, self.settings.dashboard.show_eye_landmarks),
            (self.chk_iris, self.settings.dashboard.show_iris_landmarks),
            (self.chk_axes, self.settings.dashboard.show_head_pose_axes),
            (self.chk_mesh, self.settings.dashboard.show_mesh),
        ):
            chk.setChecked(enabled)
            chk.toggled.connect(self._on_tuning_changed)
            opts.addWidget(chk)
        opts.addStretch()
        preview.addLayout(opts)

        controls = _panel(left)
        row = QHBoxLayout()
        row.addWidget(_label("Cursor movement", "heading"))
        row.addStretch()
        self.btn_overlay = QCheckBox("Show cursor")
        self.btn_overlay.setChecked(self.settings.overlay.enabled)
        self.btn_overlay.clicked.connect(self._on_overlay_btn)
        row.addWidget(self.btn_overlay)
        controls.addLayout(row)
        modes = QHBoxLayout()
        self.motion_group = QButtonGroup(self)
        self.motion_buttons = {}
        for mode, label in (("free", "Free gaze"), ("fix", "Fixation"), ("hand", "Open hand"), ("blink", "Blink")):
            button = QPushButton(label)
            button.setCheckable(True)
            button.clicked.connect(lambda checked, key=mode: self.select_motion(key))
            self.motion_group.addButton(button)
            self.motion_buttons[mode] = button
            modes.addWidget(button, 1)
        controls.addLayout(modes)
        self.lbl_motion_hint = _label("")
        self.lbl_motion_hint.setWordWrap(True)
        controls.addWidget(self.lbl_motion_hint)
        row = QHBoxLayout()
        self.btn_grid_mode = QCheckBox()
        self.btn_grid_mode.clicked.connect(self._on_grid_btn)
        self.btn_show_grid = QCheckBox("Show grid")
        self.btn_show_grid.clicked.connect(self._on_grid_vis_btn)
        self.btn_show_circle = QCheckBox("Show circle")
        self.btn_show_circle.clicked.connect(self._on_circle_btn)
        for button in (self.btn_grid_mode, self.btn_show_grid, self.btn_show_circle):
            row.addWidget(button)
        controls.addLayout(row)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        self.tabs.tabBar().setExpanding(True)
        body.addWidget(self.tabs, 2)
        session = _page(self.tabs, "Session")
        live = _panel(session)
        metrics = QHBoxLayout()
        self.lbl_cam_fps = _label("—", "value")
        self.lbl_proc_fps = _label("—", "value")
        self.lbl_latency = _label("—", "value")
        for name, widget in (("CAMERA", self.lbl_cam_fps), ("TRACKING", self.lbl_proc_fps),
                             ("LATENCY", self.lbl_latency)):
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(_label(name, "eyebrow"))
            col.addWidget(widget)
            metrics.addLayout(col, 1)
        live.addLayout(metrics)
        row = QHBoxLayout()
        row.addWidget(_label("Eye confidence"))
        row.addStretch()
        self.lbl_confidence = QLabel("—")
        row.addWidget(self.lbl_confidence)
        live.addLayout(row)
        self.bar_conf = QProgressBar()
        self.bar_conf.setRange(0, 100)
        self.bar_conf.setValue(0)
        self.bar_conf.setTextVisible(False)
        self.bar_conf.setFixedHeight(6)
        self.bar_conf.setAccessibleName("Eye confidence")
        live.addWidget(self.bar_conf)
        self.lbl_cursor_mode = _label("Waiting for tracking")
        live.addWidget(self.lbl_cursor_mode)

        cal = _panel(session)
        cal.addWidget(_label("Calibration", "heading"))
        self.cmb_profile = QComboBox()
        self.cmb_profile.currentTextChanged.connect(self._on_profile_combo)
        self.cmb_profile.setAccessibleName("Calibration profile")
        self.btn_del_profile = QPushButton("Delete")
        self.btn_del_profile.clicked.connect(self._on_delete_profile)
        row = QHBoxLayout()
        row.addWidget(self.cmb_profile, 1)
        row.addWidget(self.btn_del_profile)
        cal.addLayout(row)
        self.lbl_cal_summary = _label("")
        self.lbl_cal_summary.setWordWrap(True)
        cal.addWidget(self.lbl_cal_summary)
        self.cmb_grid = QComboBox()
        self.cmb_grid.setAccessibleName("Calibration points")
        self.cmb_grid.addItem("9 points · Quick", 9)
        self.cmb_grid.addItem("16 points · Balanced", 16)
        self.cmb_grid.addItem("25 points · Detailed", 25)
        self.cmb_grid.setCurrentIndex(max(0, self.cmb_grid.findData(self.settings.calibration.grid_points)))
        self.btn_calibrate = QPushButton("Calibrate")
        self.btn_calibrate.setObjectName("outline")
        self.btn_calibrate.clicked.connect(self._emit_calibrate)
        row = QHBoxLayout()
        row.addWidget(self.cmb_grid, 1)
        row.addWidget(self.btn_calibrate)
        cal.addLayout(row)
        self.btn_drift_fix = QPushButton("Correct drift  ·  4 points")
        self.btn_drift_fix.clicked.connect(lambda: self.drift_fix_requested.emit(4))
        cal.addWidget(self.btn_drift_fix)
        test = _panel(session)
        test.addWidget(_label("Accuracy test", "heading"))
        self.lbl_acc_summary = _label("Look at 10 targets to measure gaze error and jitter.")
        self.lbl_acc_summary.setWordWrap(True)
        test.addWidget(self.lbl_acc_summary)
        self.cmb_condition = QComboBox()
        self.cmb_condition.setAccessibleName("Test condition")
        for label, key in (("Normal light", "normal"), ("Bright light", "bright"),
                           ("Dim light", "dim"), ("Head movement", "head_movement")):
            self.cmb_condition.addItem(label, key)
        self.btn_accuracy = QPushButton("Run test")
        self.btn_accuracy.clicked.connect(lambda: self.accuracy_test_requested.emit(self.cmb_condition.currentData(), 10))
        row = QHBoxLayout()
        row.addWidget(self.cmb_condition, 1)
        row.addWidget(self.btn_accuracy)
        test.addLayout(row)
        session.addStretch()

        details = _page(self.tabs, "Details")
        telemetry = _panel(details)
        telemetry.addWidget(_label("Tracking details", "heading"))
        self.lbl_pose = self._mono_label("—")
        self.lbl_raw_gaze = self._mono_label("—")
        self.lbl_filt_gaze = self._mono_label("—")
        self.lbl_elements = self._mono_label("—")
        self.lbl_gesture = self._mono_label("—")
        self.lbl_eye_weights = self._mono_label("—")
        self.lbl_inference = self._mono_label("—")
        for caption, value in (("Raw gaze (px)", self.lbl_raw_gaze), ("Filtered gaze (px)", self.lbl_filt_gaze),
                               ("Head pose", self.lbl_pose), ("Eye weights", self.lbl_eye_weights),
                               ("Inference", self.lbl_inference), ("Discovery", self.lbl_elements),
                               ("Gesture", self.lbl_gesture)):
            row = QHBoxLayout()
            row.addWidget(_label(caption))
            row.addStretch()
            value.setWordWrap(True)
            value.setTextFormat(Qt.TextFormat.PlainText)
            row.addWidget(value)
            telemetry.addLayout(row)

        models = _panel(details)
        models.addWidget(_label("Calibration models", "heading"))
        self.tbl_models = QTableWidget(0, 4)
        self.tbl_models.setHorizontalHeaderLabels(["Model", "Held out", "CV avg", "CV p95"])
        self.tbl_models.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3):
            self.tbl_models.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_models.verticalHeader().setVisible(False)
        self.tbl_models.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_models.setMinimumHeight(215)
        models.addWidget(self.tbl_models)
        help_text = _label("Errors are in pixels. Cross-validation (CV) tests targets left out of training.")
        help_text.setWordWrap(True)
        models.addWidget(help_text)
        details.addStretch()

        tune_layout = _page(self.tabs, "Settings")
        cam = _panel(tune_layout)
        cam.addWidget(_label("Camera source", "heading"))
        self.cmb_camera = QComboBox()
        self.cmb_camera.currentIndexChanged.connect(self._on_camera_combo)
        self.btn_refresh_cam = QPushButton("Find cameras")
        self.btn_refresh_cam.clicked.connect(self.refresh_cameras)
        row = QHBoxLayout()
        row.addWidget(self.cmb_camera, 1)
        row.addWidget(self.btn_refresh_cam)
        cam.addLayout(row)
        flt_group = QGroupBox("Smoothing")
        ff = QFormLayout(flt_group)
        self.spn_min_cutoff = self._dbl_spin(0.1, 10.0, 0.05, self.settings.filter.min_cutoff)
        self.spn_beta = self._dbl_spin(0.0, 0.1, 0.001, self.settings.filter.beta, decimals=4)
        self.spn_d_cutoff = self._dbl_spin(0.1, 10.0, 0.1, self.settings.filter.d_cutoff)
        self.spn_outlier_vel = self._dbl_spin(1000.0, 20000.0, 250.0, self.settings.filter.outlier_velocity_px_per_s, decimals=0)
        self.chk_blink_freeze = QCheckBox("Freeze cursor during blinks")
        self.chk_blink_freeze.setChecked(self.settings.filter.freeze_on_blink)
        self.spn_lock_radius = QSpinBox()
        self.spn_lock_radius.setRange(25, 280)
        self.spn_lock_radius.setValue(int(self.settings.filter.fixation_lock_radius_px))
        for w in (self.spn_min_cutoff, self.spn_beta, self.spn_d_cutoff, self.spn_outlier_vel, self.spn_lock_radius):
            w.valueChanged.connect(self._on_tuning_changed)
        self.chk_blink_freeze.toggled.connect(self._on_tuning_changed)
        ff.addRow("Min cutoff (Hz):", self.spn_min_cutoff)
        ff.addRow("Speed coeff (β):", self.spn_beta)
        ff.addRow("Derivative cutoff (Hz):", self.spn_d_cutoff)
        ff.addRow("Outlier vel. (px/s):", self.spn_outlier_vel)
        ff.addRow("Lock radius (px):", self.spn_lock_radius)
        ff.addRow(self.chk_blink_freeze)
        tune_layout.addWidget(flt_group)

        inter_group = QGroupBox("Gaze and gestures")
        inf = QFormLayout(inter_group)
        self.cmb_backend = QComboBox()
        self.cmb_backend.addItem("Auto · Hybrid or iris", "auto")
        self.cmb_backend.addItem("MobileOne hybrid", "mobileone_hybrid_v1")
        self.cmb_backend.addItem("Iris + blendshapes", "iris_landmark_v1")
        idx_b = self.cmb_backend.findData(self.settings.tracking.gaze_backend)
        if idx_b >= 0:
            self.cmb_backend.setCurrentIndex(idx_b)
        self.cmb_backend.currentIndexChanged.connect(
            lambda: self.gaze_backend_changed.emit(str(self.cmb_backend.currentData() or "auto"))
        )
        self.chk_subpixel_pupil = QCheckBox("Refine pupil centers")
        self.chk_subpixel_pupil.setChecked(self.settings.tracking.use_subpixel_pupil_refinement)
        self.chk_subpixel_pupil.toggled.connect(self._on_tuning_changed)
        inf.addRow("Gaze engine:", self.cmb_backend)
        inf.addRow(self.chk_subpixel_pupil)
        self.chk_discovery_ring = QCheckBox("Discover nearby controls")
        self.chk_discovery_ring.setChecked(self.settings.interaction.enable_discovery_ring)
        self.chk_show_circle = QCheckBox("Show discovery circle")
        self.chk_show_circle.setChecked(self.settings.interaction.show_circle)
        self.spn_ring_radius = QSpinBox()
        self.spn_ring_radius.setRange(60, 320)
        self.spn_ring_radius.setValue(int(self.settings.interaction.ring_radius_px))
        self.spn_max_elements = QSpinBox()
        self.spn_max_elements.setRange(10, 120)
        self.spn_max_elements.setSingleStep(5)
        self.spn_max_elements.setValue(int(self.settings.interaction.max_detected_elements))
        self.chk_hand_gestures = QCheckBox("Enable hand gestures")
        self.chk_hand_gestures.setChecked(self.settings.interaction.enable_hand_gestures)
        self.chk_two_hand_start = QCheckBox("Use two hands to start and stop")
        self.chk_two_hand_start.setChecked(self.settings.interaction.two_hand_start_enabled)
        self.chk_click_actions = QCheckBox("Allow gesture clicks in Windows")
        self.chk_click_actions.setChecked(self.settings.interaction.enable_click_actions)
        for w in (self.chk_discovery_ring, self.chk_show_circle, self.chk_hand_gestures, self.chk_two_hand_start, self.chk_click_actions):
            w.toggled.connect(self._on_tuning_changed)
        self.spn_ring_radius.valueChanged.connect(self._on_tuning_changed)
        self.spn_max_elements.valueChanged.connect(self._on_tuning_changed)
        inf.addRow("Ring radius (px):", self.spn_ring_radius)
        inf.addRow("Max elements in ring:", self.spn_max_elements)
        inf.addRow(self.chk_discovery_ring)
        inf.addRow(self.chk_show_circle)
        inf.addRow(self.chk_hand_gestures)
        inf.addRow(self.chk_two_hand_start)
        inf.addRow(self.chk_click_actions)
        tune_layout.addWidget(inter_group)

        grid_group = QGroupBox("Grid targeting")
        gf = QFormLayout(grid_group)
        self.chk_grid_enabled = QCheckBox("Enable screen grid targeting")
        self.chk_grid_enabled.setChecked(self.settings.grid.enabled)
        self.chk_grid_visible = QCheckBox("Show grid overlay")
        self.chk_grid_visible.setChecked(self.settings.grid.show_grid_overlay)
        self.cmb_grid_dims = QComboBox()
        self.cmb_grid_dims.addItem("3×3 (large cells)", (3, 3))
        self.cmb_grid_dims.addItem("4×4 (balanced)", (4, 4))
        self.cmb_grid_dims.addItem("5×5 (fine cells)", (5, 5))
        idx_gd = self.cmb_grid_dims.findData((self.settings.grid.rows, self.settings.grid.cols))
        if idx_gd >= 0:
            self.cmb_grid_dims.setCurrentIndex(idx_gd)
        self.chk_grid_lines = QCheckBox("Show grid lines")
        self.chk_grid_lines.setChecked(self.settings.grid.show_grid_lines)
        self.chk_grid_labels = QCheckBox("Show cell labels & overlap %")
        self.chk_grid_labels.setChecked(self.settings.grid.show_cell_labels)
        self.chk_grid_full_scan = QCheckBox("Scan entire cell for controls")
        self.chk_grid_full_scan.setChecked(self.settings.grid.scan_full_cell)
        self.chk_grid_cal_match = QCheckBox("Match grid cells using calibration")
        self.chk_grid_cal_match.setChecked(self.settings.grid.use_calibration_matching)
        self.spn_grid_dwell = QSpinBox()
        self.spn_grid_dwell.setRange(0, 800)
        self.spn_grid_dwell.setSingleStep(20)
        self.spn_grid_dwell.setValue(int(self.settings.grid.cell_switch_dwell_ms))
        self.spn_grid_glide = QSpinBox()
        self.spn_grid_glide.setRange(120, 1000)
        self.spn_grid_glide.setSingleStep(20)
        self.spn_grid_glide.setValue(int(self.settings.grid.cursor_glide_ms))
        for w in (self.chk_grid_enabled, self.chk_grid_visible, self.chk_grid_lines, self.chk_grid_labels, self.chk_grid_full_scan, self.chk_grid_cal_match):
            w.toggled.connect(self._on_tuning_changed)
        self.cmb_grid_dims.currentIndexChanged.connect(self._on_tuning_changed)
        self.spn_grid_dwell.valueChanged.connect(self._on_tuning_changed)
        self.spn_grid_glide.valueChanged.connect(self._on_tuning_changed)
        gf.addRow("Grid size:", self.cmb_grid_dims)
        gf.addRow("Cell hold delay (ms):", self.spn_grid_dwell)
        gf.addRow("Cursor glide time (ms):", self.spn_grid_glide)
        gf.addRow(self.chk_grid_enabled)
        gf.addRow(self.chk_grid_visible)
        gf.addRow(self.chk_grid_lines)
        gf.addRow(self.chk_grid_labels)
        gf.addRow(self.chk_grid_full_scan)
        gf.addRow(self.chk_grid_cal_match)
        tune_layout.addWidget(grid_group)

        ov_group = QGroupBox("Virtual cursor")
        of = QFormLayout(ov_group)
        self.spn_cursor_radius = QSpinBox()
        self.spn_cursor_radius.setRange(6, 48)
        self.spn_cursor_radius.setValue(int(self.settings.overlay.radius_px))
        self.spn_cursor_opacity = self._dbl_spin(0.15, 1.0, 0.05, self.settings.overlay.opacity)
        self.spn_glow = self._dbl_spin(0.0, 1.0, 0.05, self.settings.overlay.glow_intensity)
        for w in (self.spn_cursor_radius, self.spn_cursor_opacity, self.spn_glow):
            w.valueChanged.connect(self._on_tuning_changed)
        of.addRow("Radius (px):", self.spn_cursor_radius)
        of.addRow("Opacity:", self.spn_cursor_opacity)
        of.addRow("Glow intensity:", self.spn_glow)
        tune_layout.addWidget(ov_group)

        desk_group = QGroupBox("Windows")
        df = QFormLayout(desk_group)
        self.cmb_monitor = QComboBox()
        self.cmb_monitor.currentIndexChanged.connect(self._on_monitor_combo)
        df.addRow("Display:", self.cmb_monitor)

        hk_row = QHBoxLayout()
        self.edt_hotkey = QLineEdit(self.settings.desktop.emergency_hotkey)
        self.edt_hotkey.setPlaceholderText("e.g. Ctrl+Alt+Shift+E")
        self.btn_apply_hotkey = QPushButton("Apply")
        self.btn_apply_hotkey.clicked.connect(lambda: self.hotkey_apply_requested.emit(self.edt_hotkey.text().strip()))
        hk_row.addWidget(self.edt_hotkey, stretch=1)
        hk_row.addWidget(self.btn_apply_hotkey)
        df.addRow("Emergency Stop:", hk_row)

        self.lbl_hotkey_status = QLabel("Hotkey status: initializing...")
        self.lbl_hotkey_status.setWordWrap(True)
        self.lbl_hotkey_status.setStyleSheet("color: #9BA5B4; font-size: 11px;")
        df.addRow(self.lbl_hotkey_status)

        self.chk_min_to_tray = QCheckBox("Minimize to system tray when closed")
        self.chk_min_to_tray.setChecked(self.settings.desktop.minimize_to_tray)
        self.chk_min_to_tray.toggled.connect(self._on_tuning_changed)
        self.chk_start_min = QCheckBox("Start minimized to system tray")
        self.chk_start_min.setChecked(self.settings.desktop.start_minimized)
        self.chk_start_min.toggled.connect(self._on_tuning_changed)
        self.chk_startup = QCheckBox("Launch at Windows startup (per-user)")
        self.chk_startup.setChecked(self.settings.desktop.launch_at_startup)
        self.chk_startup.toggled.connect(self.startup_toggled.emit)
        df.addRow(self.chk_min_to_tray)
        df.addRow(self.chk_start_min)
        df.addRow(self.chk_startup)

        self.btn_open_data = QPushButton("Open data folder")
        self.btn_open_data.clicked.connect(self.open_data_dir_requested.emit)
        df.addRow(self.btn_open_data)
        tune_layout.addWidget(desk_group)

        note = QLabel(
            "Gaze moves the virtual cursor. With Windows clicks enabled, pinch your thumb and index finger or hold up one finger to click. Hold up two fingers to double-click."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #7E8A9B; font-size: 11px; padding: 4px;")
        tune_layout.addWidget(note)
        tune_layout.addStretch(1)
        for form in (ff, inf, gf, of, df):
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for combo in (self.cmb_camera, self.cmb_profile, self.cmb_monitor, self.cmb_backend):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cmb_backend.setMinimumWidth(180)
        self.set_grid_mode_ui(self.settings.grid.enabled)
        self.set_grid_visibility_ui(self.settings.grid.show_grid_overlay)
        self.set_show_circle_ui(self.settings.interaction.show_circle)

    def _mono_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("font-family: 'Cascadia Mono', 'Consolas', monospace; color: #E6EBF2;")
        return lbl

    def _dbl_spin(
        self,
        lo: float,
        hi: float,
        step: float,
        val: float,
        decimals: int = 2,
    ) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(lo, hi)
        sp.setSingleStep(step)
        sp.setDecimals(decimals)
        sp.setValue(float(val))
        return sp

    def select_motion(self, mode: str) -> None:
        f = self.settings.filter
        f.open_hand_move_enabled = mode == "hand"
        f.blink_to_move_enabled = mode == "blink"
        f.fixation_lock_enabled = mode == "fix"
        if mode == "free":
            self.settings.grid.enabled = False
            self.set_grid_mode_ui(False)
        if mode == "blink":
            f.freeze_on_blink = True
            self.chk_blink_freeze.blockSignals(True)
            self.chk_blink_freeze.setChecked(True)
            self.chk_blink_freeze.blockSignals(False)
        self._sync_motion()
        self.settings_changed.emit()

    def _sync_motion(self) -> None:
        f = self.settings.filter
        hands = self.settings.interaction.enable_hand_gestures
        mode = ("hand" if hands and f.open_hand_move_enabled else "blink" if f.blink_to_move_enabled
                else "fix" if f.fixation_lock_enabled else "free")
        self.motion_buttons[mode].setChecked(True)
        self.motion_buttons["hand"].setEnabled(hands)
        self.chk_blink_freeze.setEnabled(mode != "blink")
        self.chk_two_hand_start.setEnabled(hands)
        self.chk_click_actions.setEnabled(hands)
        help_text = {
            "free": "The cursor follows your gaze continuously.",
            "fix": "Hold your gaze on a new spot to move the cursor.",
            "hand": "Open your hand to move. Lower it to hold position.",
            "blink": "Look at a new spot and blink to move there.",
        }[mode]
        if self.settings.grid.enabled:
            help_text += " Grid snap targets cell centers."
        self.lbl_motion_hint.setText(help_text)

    def set_running_state(self, running: bool, status_label: str | None = None) -> None:
        status = status_label or ("TRACKING" if running else "STOPPED")
        if status == self.status_chip.text() and running == self._is_running:
            return
        self._is_running = running
        self.btn_start_stop.setText("Stop tracking" if running else "Start tracking")
        self.status_chip.setText(status)
        color = "#D4FF00" if running else "#AAB7C3"
        if status in ("ERROR", "RECONNECTING", "EMERGENCY STOP"):
            color = "#FFB976"
        self.status_chip.setStyleSheet(f"color: {color}; font-weight: 700; font-size: 11px; letter-spacing: 1px;")
        if not running or status in ("ERROR", "CONNECTING", "RECONNECTING"):
            standby = status.startswith("STANDBY")
            self.lbl_signal.setText("Hand detection active" if standby else "Waiting" if running else "Paused")
            self.preview_label.idle(
                "Camera on standby" if standby else "Connecting camera" if running else "Ready to track",
                "Show both hands or start tracking above" if standby else
                "Check the camera source in Settings" if running else "Start tracking to check your position",
            )
            for widget in (self.lbl_cam_fps, self.lbl_proc_fps, self.lbl_latency, self.lbl_pose, self.lbl_gesture,
                           self.lbl_raw_gaze, self.lbl_filt_gaze, self.lbl_eye_weights, self.lbl_elements,
                           self.lbl_inference, self.lbl_confidence):
                widget.setText("—")
            self.lbl_cursor_mode.setText("Waiting for tracking")
            self.bar_conf.setValue(0)

    def refresh_cameras(self) -> None:
        self.btn_refresh_cam.setEnabled(False)
        self.btn_refresh_cam.setText("Searching…")
        limit, backend = self.settings.camera.probe_max_indices, self.settings.camera.backend

        def probe() -> None:
            try:
                cameras = detect_cameras(max_indices=limit, backend=backend)
            except Exception:
                logger.exception("Camera search failed")
                cameras = []
            self.cameras_found.emit(cameras)

        threading.Thread(target=probe, name="CameraSearch", daemon=True).start()

    def _show_cameras(self, cameras: list) -> None:
        self.btn_refresh_cam.setEnabled(True)
        self.btn_refresh_cam.setText("Find cameras")
        self.cmb_camera.blockSignals(True)
        self.cmb_camera.clear()
        self.cmb_camera.addItem("Automatic", -1)
        selected = self.settings.camera.device_index
        for c in cameras:
            self.cmb_camera.addItem(f"{c.index} · {c.name}", c.index)
        if selected is not None:
            if self.cmb_camera.findData(selected) < 0:
                self.cmb_camera.addItem(f"Camera {selected}", selected)
            self.cmb_camera.setCurrentIndex(self.cmb_camera.findData(selected))
        self.cmb_camera.blockSignals(False)

    def refresh_profiles(self, select_name: str | None = None) -> None:
        self.cmb_profile.blockSignals(True)
        self.cmb_profile.clear()
        names = list_profiles(self.settings.profiles_dir)
        self.cmb_profile.addItem("(No profile)")
        for n in names:
            self.cmb_profile.addItem(n)
        target = select_name if select_name is not None else self.settings.calibration.active_profile_name
        idx = self.cmb_profile.findText(target)
        self.cmb_profile.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_profile.blockSignals(False)
        self.btn_del_profile.setEnabled(self.cmb_profile.currentIndex() > 0)

    def show_profile(self, profile: CalibrationProfile | None) -> None:
        self.lbl_acc_summary.setText("Look at 10 targets to measure gaze error and jitter.")
        self.lbl_acc_summary.setToolTip("")
        self.btn_accuracy.setEnabled(profile is not None)
        self.btn_drift_fix.setEnabled(profile is not None)
        self.btn_del_profile.setEnabled(self.cmb_profile.currentIndex() > 0)
        self.btn_calibrate.setText("Recalibrate" if profile else "Calibrate")
        if profile is None:
            self.lbl_cal_summary.setText("Keep your head still and follow the dots with your eyes.")
            self.tbl_models.setRowCount(0)
            return
        wm = profile.winner_metrics
        note = ""
        if (profile.screen.name != self.screen.name
                or profile.screen.physical_width != self.screen.physical_width
                or profile.screen.physical_height != self.screen.physical_height):
            note = " Display changed. Recalibrate for this screen."
        self.lbl_cal_summary.setText(
            f"{profile.grid_points} points  ·  {profile.total_samples} samples  ·  "
            f"{wm.cv_mean_px:.0f} px average validation error.{note}"
        )
        self.tbl_models.setRowCount(len(profile.model_comparison))
        for r, m in enumerate(profile.model_comparison):
            prefix = "★ " if m.model_name == profile.model.model_name else "  "
            items = [
                QTableWidgetItem(f"{prefix}{m.display_name}"),
                QTableWidgetItem(f"{m.val_mean_px:.1f}"),
                QTableWidgetItem(f"{m.cv_mean_px:.1f}"),
                QTableWidgetItem(f"{m.cv_p95_px:.1f}"),
            ]
            for c, it in enumerate(items):
                if m.model_name == profile.model.model_name:
                    it.setForeground(QColor(ACCENT_HEX))
                if c > 0:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it.setToolTip(it.text())
                self.tbl_models.setItem(r, c, it)

    def show_accuracy_report(self, report: AccuracyReport, saved_path: str) -> None:
        self.lbl_acc_summary.setText(
            f"{report.mean_error_px:.0f} px average error  ·  {report.p95_error_px:.0f} px p95  ·  "
            f"{report.filtered_jitter_rms_px:.0f} px jitter"
        )
        self.lbl_acc_summary.setToolTip(saved_path)

    def update_telemetry(
        self,
        snapshot: TrackingSnapshot,
        hand_snapshot: HandSnapshot | None = None,
        elements_text: str = "—",
    ) -> None:
        if not self.isVisible() or self.isMinimized():
            return
        self.lbl_signal.setText(snapshot.status_text)
        self.lbl_cam_fps.setText(f"{snapshot.camera_fps:5.1f} FPS")
        self.lbl_proc_fps.setText(f"{snapshot.processing_fps:5.1f} FPS")
        nn_ms = float(snapshot.features.details.get("nn_ms", 0.0)) if snapshot.features else 0.0
        extra = f" | nn: {nn_ms:.1f}" if nn_ms > 0.0 else ""
        self.lbl_latency.setText(f"{snapshot.latency_ms:.1f} ms")
        self.lbl_inference.setText(f"{snapshot.inference_ms:.1f} ms{extra}")

        conf_pct = int(round((snapshot.features.confidence if snapshot.features else 0.0) * 100.0))
        self.lbl_confidence.setText(f"{conf_pct}%")
        self.bar_conf.setValue(max(0, min(100, conf_pct)))

        if snapshot.head_pose is not None:
            hp = snapshot.head_pose
            self.lbl_pose.setText(
                f"Y {hp.yaw_deg:+5.1f}°  P {hp.pitch_deg:+5.1f}°  R {hp.roll_deg:+5.1f}°  (s={hp.scale:.3f})"
            )
        else:
            self.lbl_pose.setText("—")

        if snapshot.eyes is not None:
            self.lbl_eye_weights.setText(
                f"L {snapshot.eyes.left_weight * 100:2.0f}%  •  R {snapshot.eyes.right_weight * 100:2.0f}%  "
                f"•  EAR {snapshot.eyes.mean_ear:.2f}"
            )
        else:
            self.lbl_eye_weights.setText("—")

        if snapshot.raw_px is not None:
            self.lbl_raw_gaze.setText(f"{snapshot.raw_px[0]:6.0f} , {snapshot.raw_px[1]:6.0f}")
        else:
            self.lbl_raw_gaze.setText("— , —")

        if snapshot.stabilized.valid:
            self.lbl_filt_gaze.setText(
                f"{snapshot.stabilized.x:6.0f} , {snapshot.stabilized.y:6.0f}"
                + (" [BLINK]" if snapshot.stabilized.is_frozen else "")
            )
        else:
            self.lbl_filt_gaze.setText("— (lost)")

        if not snapshot.stabilized.valid:
            state = "Waiting for eyes"
        elif snapshot.stabilized.is_frozen:
            state = "Paused during blink"
        elif snapshot.stabilized.is_element_locked:
            state = "Control selected"
        elif snapshot.stabilized.is_locked:
            state = "Holding position"
        else:
            state = "Following gaze"
        if snapshot.stabilized.valid:
            state += f"    ·    {snapshot.stabilized.x:.0f}, {snapshot.stabilized.y:.0f} px"
        self.lbl_cursor_mode.setText(state)
        self.lbl_elements.setText(elements_text)
        if hand_snapshot is not None:
            self.lbl_gesture.setText(hand_snapshot.gesture_state)
        else:
            self.lbl_gesture.setText("No hand")

        # Throttled preview painting only when window is visible and not minimized.
        now = time.perf_counter()
        min_dt = 1.0 / max(5, int(self.settings.dashboard.preview_fps))
        if now - self._last_preview_ts >= min_dt:
            self._last_preview_ts = max(self._last_preview_ts + min_dt, now - min_dt * 0.5)
            annotated = _render_preview_frame(snapshot, self.settings, hand_snapshot=hand_snapshot)
            if annotated is not None:
                h, w = annotated.shape[:2]
                qimg = QImage(annotated.data, w, h, annotated.strides[0], QImage.Format.Format_BGR888)
                self.preview_label.set_frame(QPixmap.fromImage(qimg))
            else:
                self.preview_label.idle("Waiting for camera", "Check the camera source in Settings")

    def _toggle_running(self) -> None:
        if self._is_running:
            self.stop_requested.emit()
        else:
            self.start_requested.emit()

    def _emit_calibrate(self) -> None:
        pts = int(self.cmb_grid.currentData())
        self.settings.calibration.grid_points = pts
        prof = self.cmb_profile.currentText()
        if not prof or prof.startswith("("):
            prof = self.settings.calibration.active_profile_name or "default"
        self.calibrate_requested.emit(pts, prof)

    def _on_overlay_btn(self, checked: bool) -> None:
        self.settings.overlay.enabled = checked
        self.overlay_toggled.emit(checked)
        self.settings_changed.emit()

    def _on_camera_combo(self) -> None:
        data = self.cmb_camera.currentData()
        if data is not None:
            self.camera_changed.emit(int(data))

    def _on_profile_combo(self, text: str) -> None:
        if not text or text.startswith("("):
            self.profile_selected.emit("")
        else:
            self.profile_selected.emit(text)

    def _on_delete_profile(self) -> None:
        text = self.cmb_profile.currentText()
        if not text or text.startswith("("):
            return
        reply = QMessageBox.question(
            self,
            "Delete Profile",
            f"Delete calibration profile '{text}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.profile_deleted.emit(text)

    def _on_tuning_changed(self) -> None:
        self.settings.camera.mirror_preview = self.chk_mirror.isChecked()
        self.settings.dashboard.show_eye_landmarks = self.chk_eye.isChecked()
        self.settings.dashboard.show_iris_landmarks = self.chk_iris.isChecked()
        self.settings.dashboard.show_head_pose_axes = self.chk_axes.isChecked()
        self.settings.dashboard.show_mesh = self.chk_mesh.isChecked()

        self.settings.filter.min_cutoff = float(self.spn_min_cutoff.value())
        self.settings.filter.beta = float(self.spn_beta.value())
        self.settings.filter.d_cutoff = float(self.spn_d_cutoff.value())
        self.settings.filter.outlier_velocity_px_per_s = float(self.spn_outlier_vel.value())
        self.settings.filter.freeze_on_blink = self.chk_blink_freeze.isChecked()
        self.settings.filter.fixation_lock_radius_px = float(self.spn_lock_radius.value())

        self.settings.tracking.use_subpixel_pupil_refinement = self.chk_subpixel_pupil.isChecked()
        self.settings.interaction.enable_discovery_ring = self.chk_discovery_ring.isChecked()
        self.settings.interaction.show_circle = self.chk_show_circle.isChecked()
        self.set_show_circle_ui(self.settings.interaction.show_circle)
        self.settings.interaction.ring_radius_px = int(self.spn_ring_radius.value())
        self.settings.interaction.max_detected_elements = int(self.spn_max_elements.value())
        self.settings.interaction.enable_hand_gestures = self.chk_hand_gestures.isChecked()
        if not self.settings.interaction.enable_hand_gestures:
            self.settings.filter.open_hand_move_enabled = False
        self.settings.interaction.two_hand_start_enabled = self.chk_two_hand_start.isChecked()
        self.settings.interaction.enable_click_actions = self.chk_click_actions.isChecked()

        self.settings.grid.enabled = self.chk_grid_enabled.isChecked()
        self.settings.grid.show_grid_overlay = self.chk_grid_visible.isChecked()
        self.set_grid_visibility_ui(self.settings.grid.show_grid_overlay)
        dims = self.cmb_grid_dims.currentData()
        if isinstance(dims, tuple) and len(dims) == 2:
            self.settings.grid.rows, self.settings.grid.cols = int(dims[0]), int(dims[1])
        self.settings.grid.show_grid_lines = self.chk_grid_lines.isChecked()
        self.settings.grid.show_cell_labels = self.chk_grid_labels.isChecked()
        self.settings.grid.scan_full_cell = self.chk_grid_full_scan.isChecked()
        self.settings.grid.use_calibration_matching = self.chk_grid_cal_match.isChecked()
        self.settings.grid.cell_switch_dwell_ms = float(self.spn_grid_dwell.value())
        self.settings.grid.cursor_glide_ms = float(self.spn_grid_glide.value())
        self.set_grid_mode_ui(self.settings.grid.enabled)

        self.settings.overlay.radius_px = int(self.spn_cursor_radius.value())
        self.settings.overlay.opacity = float(self.spn_cursor_opacity.value())
        self.settings.overlay.glow_intensity = float(self.spn_glow.value())
        self.settings.desktop.minimize_to_tray = self.chk_min_to_tray.isChecked()
        self.settings.desktop.start_minimized = self.chk_start_min.isChecked()
        self.settings_changed.emit()

    def _format_screen_subtitle(self) -> str:
        return (
            f"{self.screen.physical_width} × {self.screen.physical_height}    ·    "
            f"{self.screen.device_pixel_ratio:.0%} scale"
        )

    def set_screen_info(self, screen: ScreenInfo) -> None:
        self.screen = screen
        self.lbl_screen_subtitle.setText(self._format_screen_subtitle())

    def refresh_monitors(self, monitors: list[ScreenInfo], selected_name: str) -> None:
        self.cmb_monitor.blockSignals(True)
        self.cmb_monitor.clear()
        self.cmb_monitor.addItem("Primary monitor", "")
        for m in monitors:
            self.cmb_monitor.addItem(
                f"{m.name} ({m.physical_width}x{m.physical_height} @ {int(round(m.device_pixel_ratio * 100))}%)",
                m.name,
            )
        idx = self.cmb_monitor.findData(selected_name or "")
        self.cmb_monitor.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_monitor.blockSignals(False)

    def _on_monitor_combo(self) -> None:
        name = str(self.cmb_monitor.currentData() or "")
        self.monitor_changed.emit(name)

    def set_hotkey_status(self, message: str, ok: bool = True) -> None:
        color = "#9AE66E" if ok else "#FF8A65"
        self.lbl_hotkey_status.setText(message)
        self.lbl_hotkey_status.setStyleSheet(f"color: {color}; font-size: 11px;")

    def set_startup_checkbox(self, enabled: bool) -> None:
        self.chk_startup.blockSignals(True)
        self.chk_startup.setChecked(enabled)
        self.chk_startup.blockSignals(False)

    def _on_grid_btn(self, checked: bool) -> None:
        self.settings.grid.enabled = bool(checked)
        self.set_grid_mode_ui(bool(checked))
        self.grid_mode_toggled.emit(bool(checked))
        self.settings_changed.emit()

    def set_grid_mode_ui(self, enabled: bool) -> None:
        self.btn_grid_mode.blockSignals(True)
        self.btn_grid_mode.setChecked(bool(enabled))
        self.btn_grid_mode.setText(f"Grid snap  {self.settings.grid.rows} × {self.settings.grid.cols}")
        self.btn_show_grid.setEnabled(enabled)
        self._sync_motion()
        self.btn_grid_mode.blockSignals(False)
        self.chk_grid_enabled.blockSignals(True)
        self.chk_grid_enabled.setChecked(bool(enabled))
        self.chk_grid_enabled.blockSignals(False)

    def _on_grid_vis_btn(self, checked: bool) -> None:
        self.settings.grid.show_grid_overlay = bool(checked)
        self.set_grid_visibility_ui(bool(checked))
        self.grid_visibility_toggled.emit(bool(checked))
        self.settings_changed.emit()

    def set_grid_visibility_ui(self, visible: bool) -> None:
        self.btn_show_grid.blockSignals(True)
        self.btn_show_grid.setChecked(bool(visible))
        self.btn_show_grid.blockSignals(False)
        self.chk_grid_visible.blockSignals(True)
        self.chk_grid_visible.setChecked(bool(visible))
        self.chk_grid_visible.blockSignals(False)

    def _on_circle_btn(self, checked: bool) -> None:
        self.settings.interaction.show_circle = bool(checked)
        self.set_show_circle_ui(bool(checked))
        self.circle_visibility_toggled.emit(bool(checked))
        self.settings_changed.emit()

    def set_show_circle_ui(self, visible: bool) -> None:
        self.btn_show_circle.blockSignals(True)
        self.btn_show_circle.setChecked(bool(visible))
        self.btn_show_circle.blockSignals(False)
        self.chk_show_circle.blockSignals(True)
        self.chk_show_circle.setChecked(bool(visible))
        self.chk_show_circle.blockSignals(False)

    def set_click_actions_checkbox(self, enabled: bool) -> None:
        self.chk_click_actions.blockSignals(True)
        self.chk_click_actions.setChecked(bool(enabled))
        self.chk_click_actions.blockSignals(False)

    def show_settings_tab(self) -> None:
        self.tabs.setCurrentIndex(2)
        self.restore_and_focus()

    def restore_and_focus(self) -> None:
        self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def allow_close(self) -> None:
        self._force_close = True

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._force_close and self.settings.desktop.minimize_to_tray:
            event.ignore()
            self.hide()
            if not self._notified_tray_once:
                self._notified_tray_once = True
                self.minimize_to_tray_notified.emit()
            return
        super().closeEvent(event)

    def show_error(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)
