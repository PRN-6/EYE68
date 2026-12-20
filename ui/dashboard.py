"""EYE68 debug dashboard: live webcam preview, telemetry, calibration, and tuning."""

from __future__ import annotations

import logging
import math
import time
from typing import Any

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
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

logger = logging.getLogger(__name__)

ACCENT_HEX = "#D4FF00"
ACCENT_BGR = (0, 255, 212)  # #D4FF00 in OpenCV BGR order

_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #101216;
    color: #E6EBF2;
    font-family: "Segoe UI", sans-serif;
    font-size: 12px;
}
QGroupBox {
    background-color: #171A21;
    border: 1px solid #262B35;
    border-radius: 8px;
    margin-top: 10px;
    padding: 10px 10px 8px 10px;
    font-weight: 600;
    color: #C8D0DC;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
    color: #9BA5B4;
}
QPushButton {
    background-color: #20252F;
    border: 1px solid #323947;
    border-radius: 6px;
    padding: 7px 14px;
    color: #E6EBF2;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #282E3A;
    border-color: #485266;
}
QPushButton:pressed {
    background-color: #1B1F27;
}
QPushButton#primaryBtn {
    background-color: #D4FF00;
    color: #0E1014;
    border: none;
}
QPushButton#primaryBtn:hover {
    background-color: #E2FF4D;
}
QPushButton#accentOutline {
    border: 1px solid #D4FF00;
    color: #D4FF00;
}
QPushButton#accentOutline:hover {
    background-color: rgba(212, 255, 0, 0.12);
}
QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #101216;
    border: 1px solid #323947;
    border-radius: 5px;
    padding: 4px 8px;
    color: #E6EBF2;
}
QProgressBar {
    background-color: #101216;
    border: 1px solid #2D3340;
    border-radius: 5px;
    text-align: center;
    height: 18px;
    color: #E6EBF2;
    font-weight: 600;
}
QProgressBar::chunk {
    background-color: #D4FF00;
    border-radius: 4px;
}
QTableWidget {
    background-color: #101216;
    border: 1px solid #262B35;
    gridline-color: #232832;
    border-radius: 5px;
}
QHeaderView::section {
    background-color: #1C2029;
    color: #AEB8C7;
    padding: 4px;
    border: none;
    border-bottom: 1px solid #2D3340;
    font-weight: 600;
}
QTabWidget::pane {
    border: 1px solid #262B35;
    border-radius: 6px;
    background-color: #14171D;
}
QTabBar::tab {
    background-color: #171A21;
    border: 1px solid #262B35;
    padding: 6px 14px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    color: #9BA5B4;
}
QTabBar::tab:selected {
    background-color: #20252F;
    color: #D4FF00;
    border-bottom-color: #20252F;
}
"""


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
                if settings.dashboard.show_gaze_vector and snapshot.features is not None:
                    gx = snapshot.features.raw_gaze_x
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

    # Compact status pill in top-left corner of preview.
    badge_color = (90, 220, 120) if snapshot.status_text == "Tracking" else (
        ACCENT_BGR if "preview" in snapshot.status_text.lower() else (70, 170, 255)
    )
    cv2.rectangle(img, (10, 10), (250, 38), (16, 18, 22), -1)
    cv2.rectangle(img, (10, 10), (250, 38), badge_color, 1)
    cv2.putText(
        img,
        snapshot.status_text[:28],
        (18, 29),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.52,
        badge_color,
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
        self.resize(1140, 740)
        self.setMinimumSize(940, 620)
        self.setStyleSheet(_STYLESHEET)

        self._build_ui()
        self.refresh_cameras()
        self.refresh_profiles()

    def _build_ui(self) -> None:
        root = QWidget(self)
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        # Header action bar.
        header = QHBoxLayout()
        title = QLabel("EYE68")
        title.setStyleSheet(f"font-size: 20px; font-weight: 800; color: {ACCENT_HEX}; letter-spacing: 2px;")
        self.lbl_screen_subtitle = QLabel(self._format_screen_subtitle())
        self.lbl_screen_subtitle.setStyleSheet("color: #8E99A8; font-size: 12px;")
        header.addWidget(title)
        header.addSpacing(8)
        header.addWidget(self.lbl_screen_subtitle)
        header.addStretch(1)

        self.status_chip = QLabel("STOPPED")
        self.status_chip.setStyleSheet(
            "background-color: #20252F; border: 1px solid #323947; border-radius: 10px; "
            "padding: 4px 12px; font-weight: 700; color: #AEB8C7;"
        )
        header.addWidget(self.status_chip)
        outer.addLayout(header)

        # Main horizontal split: preview on left, telemetry & controls on right.
        body = QHBoxLayout()
        body.setSpacing(12)
        outer.addLayout(body, stretch=1)

        # LEFT: Live preview + action strip.
        left_col = QVBoxLayout()
        left_col.setSpacing(8)
        body.addLayout(left_col, stretch=3)

        preview_group = QGroupBox("Live Webcam Preview")
        pv_layout = QVBoxLayout(preview_group)
        self.preview_label = QLabel("Camera stopped — press Start Tracking")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumSize(520, 360)
        self.preview_label.setStyleSheet(
            "background-color: #0B0D10; border: 1px solid #262B35; border-radius: 6px; color: #7C8797;"
        )
        pv_layout.addWidget(self.preview_label, stretch=1)

        preview_opts = QHBoxLayout()
        self.chk_mirror = QCheckBox("Mirror preview")
        self.chk_mirror.setChecked(self.settings.camera.mirror_preview)
        self.chk_eye = QCheckBox("Eye contours")
        self.chk_eye.setChecked(self.settings.dashboard.show_eye_landmarks)
        self.chk_iris = QCheckBox("Iris & gaze vector")
        self.chk_iris.setChecked(self.settings.dashboard.show_iris_landmarks)
        self.chk_axes = QCheckBox("Head pose axes")
        self.chk_axes.setChecked(self.settings.dashboard.show_head_pose_axes)
        self.chk_mesh = QCheckBox("Face mesh")
        self.chk_mesh.setChecked(self.settings.dashboard.show_mesh)
        for chk in (self.chk_mirror, self.chk_eye, self.chk_iris, self.chk_axes, self.chk_mesh):
            chk.toggled.connect(self._on_tuning_changed)
            preview_opts.addWidget(chk)
        preview_opts.addStretch(1)
        pv_layout.addLayout(preview_opts)
        left_col.addWidget(preview_group, stretch=1)

        # Primary action controls.
        ctrl_group = QGroupBox("Controls")
        ctrl_layout = QGridLayout(ctrl_group)
        self.btn_start_stop = QPushButton("Start Tracking")
        self.btn_start_stop.setObjectName("primaryBtn")
        self.btn_start_stop.clicked.connect(self._toggle_running)

        self.cmb_grid = QComboBox()
        self.cmb_grid.addItem("9-point (fast)", 9)
        self.cmb_grid.addItem("16-point (balanced)", 16)
        self.cmb_grid.addItem("25-point (precise)", 25)
        idx_g = self.cmb_grid.findData(self.settings.calibration.grid_points)
        if idx_g >= 0:
            self.cmb_grid.setCurrentIndex(idx_g)

        self.btn_calibrate = QPushButton("Calibrate / Recalibrate")
        self.btn_calibrate.setObjectName("accentOutline")
        self.btn_calibrate.clicked.connect(self._emit_calibrate)

        self.btn_drift_fix = QPushButton("Quick Drift Fix (4-pt)")
        self.btn_drift_fix.setToolTip("4-second corner offset correction without redoing full calibration")
        self.btn_drift_fix.clicked.connect(lambda: self.drift_fix_requested.emit(4))

        self.btn_overlay = QPushButton(
            "Hide Virtual Cursor" if self.settings.overlay.enabled else "Show Virtual Cursor"
        )
        self.btn_overlay.setCheckable(True)
        self.btn_overlay.setChecked(self.settings.overlay.enabled)
        self.btn_overlay.clicked.connect(self._on_overlay_btn)

        self.cmb_condition = QComboBox()
        self.cmb_condition.addItems(["normal", "bright", "dim", "head_movement"])
        self.btn_accuracy = QPushButton("Run Accuracy Test")
        self.btn_accuracy.clicked.connect(
            lambda: self.accuracy_test_requested.emit(self.cmb_condition.currentText(), 10)
        )

        self.cmb_camera = QComboBox()
        self.cmb_camera.currentIndexChanged.connect(self._on_camera_combo)
        self.btn_refresh_cam = QPushButton("Refresh")
        self.btn_refresh_cam.clicked.connect(self.refresh_cameras)

        ctrl_layout.addWidget(self.btn_start_stop, 0, 0)
        ctrl_layout.addWidget(self.cmb_grid, 0, 1)
        ctrl_layout.addWidget(self.btn_calibrate, 0, 2)
        ctrl_layout.addWidget(self.btn_overlay, 0, 3)

        cam_row = QHBoxLayout()
        cam_row.addWidget(QLabel("Camera:"))
        cam_row.addWidget(self.cmb_camera, stretch=1)
        cam_row.addWidget(self.btn_refresh_cam)
        ctrl_layout.addLayout(cam_row, 1, 0, 1, 2)
        ctrl_layout.addWidget(self.btn_drift_fix, 1, 2)
        ctrl_layout.addWidget(self.btn_accuracy, 1, 3)
        cond_row = QHBoxLayout()
        cond_row.addWidget(QLabel("Accuracy condition label:"))
        cond_row.addWidget(self.cmb_condition, stretch=1)
        ctrl_layout.addLayout(cond_row, 2, 2, 1, 2)

        self.btn_grid_mode = QPushButton(
            f"{self.settings.grid.rows}×{self.settings.grid.cols} Grid Snap: ON"
            if self.settings.grid.enabled
            else f"{self.settings.grid.rows}×{self.settings.grid.cols} Grid Snap: OFF"
        )
        self.btn_grid_mode.setCheckable(True)
        self.btn_grid_mode.setChecked(self.settings.grid.enabled)
        self.btn_grid_mode.setToolTip(
            "Keep ON for zero-shake grid targeting! Use 'Grid: Hidden' next to it to make the grid invisible."
        )
        self.btn_grid_mode.clicked.connect(self._on_grid_btn)
        ctrl_layout.addWidget(self.btn_grid_mode, 2, 0)

        self.btn_show_grid = QPushButton(
            "Grid: Visible" if self.settings.grid.show_grid_overlay else "Grid: Hidden"
        )
        self.btn_show_grid.setCheckable(True)
        self.btn_show_grid.setChecked(self.settings.grid.show_grid_overlay)
        self.btn_show_grid.setToolTip("Show or hide the grid overlay (lines, cell box, labels) while keeping grid targeting active")
        self.btn_show_grid.clicked.connect(self._on_grid_vis_btn)
        ctrl_layout.addWidget(self.btn_show_grid, 2, 1)

        self.btn_show_circle = QPushButton(
            "Circle: Visible" if self.settings.interaction.show_circle else "Circle: Hidden"
        )
        self.btn_show_circle.setCheckable(True)
        self.btn_show_circle.setChecked(self.settings.interaction.show_circle)
        self.btn_show_circle.setToolTip("Show or hide the outer dashed discovery/grid circle while keeping element boxes and numbers")
        self.btn_show_circle.clicked.connect(self._on_circle_btn)
        ctrl_layout.addWidget(self.btn_show_circle, 3, 0, 1, 2)
        left_col.addWidget(ctrl_group)

        # RIGHT: Tabs for Telemetry & Settings.
        self.tabs = QTabWidget()
        body.addWidget(self.tabs, stretch=2)

        # Tab 1: Live telemetry + calibration comparison.
        tab_tel = QWidget()
        tel_layout = QVBoxLayout(tab_tel)
        tel_layout.setContentsMargins(8, 8, 8, 8)
        tel_layout.setSpacing(8)

        perf_group = QGroupBox("Performance & Gaze Telemetry")
        pf = QFormLayout(perf_group)
        pf.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.lbl_cam_fps = self._mono_label("0.0 FPS")
        self.lbl_proc_fps = self._mono_label("0.0 FPS")
        self.lbl_latency = self._mono_label("0.0 ms (inf: 0.0 ms)")
        self.lbl_pose = self._mono_label("Y 0.0°  P 0.0°  R 0.0°")
        self.lbl_raw_gaze = self._mono_label("— , —")
        self.lbl_filt_gaze = self._mono_label("— , —")
        self.lbl_cursor_mode = self._mono_label("MOVING")
        self.lbl_elements = self._mono_label("0 detected")
        self.lbl_gesture = self._mono_label("—")
        self.lbl_eye_weights = self._mono_label("L 50%  •  R 50%  •  EAR —")
        self.bar_conf = QProgressBar()
        self.bar_conf.setRange(0, 100)
        self.bar_conf.setValue(0)
        self.bar_conf.setFormat("%p%")

        pf.addRow("Camera FPS:", self.lbl_cam_fps)
        pf.addRow("Processing FPS:", self.lbl_proc_fps)
        pf.addRow("Est. Latency:", self.lbl_latency)
        pf.addRow("Tracking Confidence:", self.bar_conf)
        pf.addRow("Head Pose:", self.lbl_pose)
        pf.addRow("Eye Fusion:", self.lbl_eye_weights)
        pf.addRow("Raw Gaze (px):", self.lbl_raw_gaze)
        pf.addRow("Filtered Gaze (px):", self.lbl_filt_gaze)
        pf.addRow("Cursor State:", self.lbl_cursor_mode)
        pf.addRow("Discovery Ring:", self.lbl_elements)
        pf.addRow("Hand Gesture:", self.lbl_gesture)
        tel_layout.addWidget(perf_group)

        cal_group = QGroupBox("Calibration Profile & Model Comparison")
        cl = QVBoxLayout(cal_group)
        prof_row = QHBoxLayout()
        self.cmb_profile = QComboBox()
        self.cmb_profile.currentTextChanged.connect(self._on_profile_combo)
        self.btn_del_profile = QPushButton("Delete")
        self.btn_del_profile.clicked.connect(self._on_delete_profile)
        prof_row.addWidget(QLabel("Profile:"))
        prof_row.addWidget(self.cmb_profile, stretch=1)
        prof_row.addWidget(self.btn_del_profile)
        cl.addLayout(prof_row)

        self.lbl_cal_summary = QLabel("Uncalibrated — press Calibrate to train your personalized model.")
        self.lbl_cal_summary.setWordWrap(True)
        self.lbl_cal_summary.setStyleSheet("color: #C2CCD8; font-weight: 500;")
        cl.addWidget(self.lbl_cal_summary)

        self.tbl_models = QTableWidget(0, 4)
        self.tbl_models.setHorizontalHeaderLabels(["Model", "Held-out px", "CV mean px", "CV p95 px"])
        self.tbl_models.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3):
            self.tbl_models.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_models.verticalHeader().setVisible(False)
        self.tbl_models.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_models.setMaximumHeight(130)
        cl.addWidget(self.tbl_models)

        self.lbl_acc_summary = QLabel("Last accuracy test: not run yet")
        self.lbl_acc_summary.setWordWrap(True)
        self.lbl_acc_summary.setStyleSheet("color: #9BA5B4; font-size: 11px;")
        cl.addWidget(self.lbl_acc_summary)
        tel_layout.addWidget(cal_group)
        tel_layout.addStretch(1)
        self.tabs.addTab(tab_tel, "Telemetry")

        # Tab 2: Smoothing, Overlay & Windows Desktop Settings.
        tab_tune = QWidget()
        tune_layout = QVBoxLayout(tab_tune)
        tune_layout.setContentsMargins(8, 8, 8, 8)
        tune_layout.setSpacing(8)

        flt_group = QGroupBox("One Euro Filter & Stabilization")
        ff = QFormLayout(flt_group)
        self.spn_min_cutoff = self._dbl_spin(0.1, 10.0, 0.05, self.settings.filter.min_cutoff)
        self.spn_beta = self._dbl_spin(0.0, 0.1, 0.001, self.settings.filter.beta, decimals=4)
        self.spn_d_cutoff = self._dbl_spin(0.1, 10.0, 0.1, self.settings.filter.d_cutoff)
        self.spn_outlier_vel = self._dbl_spin(1000.0, 20000.0, 250.0, self.settings.filter.outlier_velocity_px_per_s, decimals=0)
        self.chk_blink_freeze = QCheckBox("Freeze cursor during blinks")
        self.chk_blink_freeze.setChecked(self.settings.filter.freeze_on_blink)
        self.chk_open_hand_move = QCheckBox("Open hand = move cursor with eyes (fist/down locks)")
        self.chk_open_hand_move.setChecked(self.settings.filter.open_hand_move_enabled)
        self.chk_blink_to_move = QCheckBox("Blink to move cursor (stays locked until next blink)")
        self.chk_blink_to_move.setChecked(self.settings.filter.blink_to_move_enabled)
        self.chk_fix_lock = QCheckBox("Fixation-lock cursor (zero shake)")
        self.chk_fix_lock.setChecked(self.settings.filter.fixation_lock_enabled)
        self.spn_lock_radius = QSpinBox()
        self.spn_lock_radius.setRange(25, 280)
        self.spn_lock_radius.setValue(int(self.settings.filter.fixation_lock_radius_px))
        for w in (self.spn_min_cutoff, self.spn_beta, self.spn_d_cutoff, self.spn_outlier_vel, self.spn_lock_radius):
            w.valueChanged.connect(self._on_tuning_changed)
        self.chk_blink_freeze.toggled.connect(self._on_tuning_changed)
        self.chk_open_hand_move.toggled.connect(self._on_tuning_changed)
        self.chk_blink_to_move.toggled.connect(self._on_tuning_changed)
        self.chk_fix_lock.toggled.connect(self._on_tuning_changed)
        ff.addRow("Min cutoff (Hz):", self.spn_min_cutoff)
        ff.addRow("Speed coeff (β):", self.spn_beta)
        ff.addRow("Derivative cutoff (Hz):", self.spn_d_cutoff)
        ff.addRow("Outlier vel. (px/s):", self.spn_outlier_vel)
        ff.addRow("Lock radius (px):", self.spn_lock_radius)
        ff.addRow("", self.chk_open_hand_move)
        ff.addRow("", self.chk_blink_to_move)
        ff.addRow("", self.chk_fix_lock)
        ff.addRow("", self.chk_blink_freeze)
        tune_layout.addWidget(flt_group)

        inter_group = QGroupBox("Gaze Engine, Discovery Ring & Hand Gestures")
        inf = QFormLayout(inter_group)
        self.cmb_backend = QComboBox()
        self.cmb_backend.addItem("Auto (MobileOne ONNX + Iris)", "auto")
        self.cmb_backend.addItem("MobileOne-S0 Hybrid (ONNX)", "mobileone_hybrid_v1")
        self.cmb_backend.addItem("Iris + Blendshapes (fastest)", "iris_landmark_v1")
        idx_b = self.cmb_backend.findData(self.settings.tracking.gaze_backend)
        if idx_b >= 0:
            self.cmb_backend.setCurrentIndex(idx_b)
        self.cmb_backend.currentIndexChanged.connect(
            lambda: self.gaze_backend_changed.emit(str(self.cmb_backend.currentData() or "auto"))
        )
        self.chk_subpixel_pupil = QCheckBox("Sub-pixel pupil center refinement (full-res ROI)")
        self.chk_subpixel_pupil.setChecked(self.settings.tracking.use_subpixel_pupil_refinement)
        self.chk_subpixel_pupil.toggled.connect(self._on_tuning_changed)
        inf.addRow("Gaze engine:", self.cmb_backend)
        inf.addRow("", self.chk_subpixel_pupil)
        self.chk_discovery_ring = QCheckBox("Show discovery ring & detect screen elements")
        self.chk_discovery_ring.setChecked(self.settings.interaction.enable_discovery_ring)
        self.chk_show_circle = QCheckBox("Show circle outline (uncheck to make circle invisible)")
        self.chk_show_circle.setChecked(self.settings.interaction.show_circle)
        self.spn_ring_radius = QSpinBox()
        self.spn_ring_radius.setRange(60, 320)
        self.spn_ring_radius.setValue(int(self.settings.interaction.ring_radius_px))
        self.spn_max_elements = QSpinBox()
        self.spn_max_elements.setRange(10, 120)
        self.spn_max_elements.setSingleStep(5)
        self.spn_max_elements.setValue(int(self.settings.interaction.max_detected_elements))
        self.chk_hand_gestures = QCheckBox("Enable hand gestures (3-finger pinch=cycle, index pinch/1-finger=click, 2-finger=double)")
        self.chk_hand_gestures.setChecked(self.settings.interaction.enable_hand_gestures)
        self.chk_two_hand_start = QCheckBox("Enable 2-hand start/stop (2 hands to start, 2 open hands to stop)")
        self.chk_two_hand_start.setChecked(self.settings.interaction.two_hand_start_enabled)
        self.chk_click_actions = QCheckBox("Enable OS click / double-click actions")
        self.chk_click_actions.setChecked(self.settings.interaction.enable_click_actions)
        for w in (self.chk_discovery_ring, self.chk_show_circle, self.chk_hand_gestures, self.chk_two_hand_start, self.chk_click_actions):
            w.toggled.connect(self._on_tuning_changed)
        self.spn_ring_radius.valueChanged.connect(self._on_tuning_changed)
        self.spn_max_elements.valueChanged.connect(self._on_tuning_changed)
        inf.addRow("Ring radius (px):", self.spn_ring_radius)
        inf.addRow("Max elements in ring:", self.spn_max_elements)
        inf.addRow("", self.chk_discovery_ring)
        inf.addRow("", self.chk_show_circle)
        inf.addRow("", self.chk_hand_gestures)
        inf.addRow("", self.chk_two_hand_start)
        inf.addRow("", self.chk_click_actions)
        tune_layout.addWidget(inter_group)

        grid_group = QGroupBox("Screen Grid Mode (Highest Overlap Cell)")
        gf = QFormLayout(grid_group)
        self.chk_grid_enabled = QCheckBox("Enable screen grid targeting")
        self.chk_grid_enabled.setChecked(self.settings.grid.enabled)
        self.chk_grid_visible = QCheckBox("Show grid overlay (uncheck to make grid invisible)")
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
        self.chk_grid_full_scan = QCheckBox("Scan complete winning cell for elements")
        self.chk_grid_full_scan.setChecked(self.settings.grid.scan_full_cell)
        self.chk_grid_cal_match = QCheckBox("Use calibration data & accuracy for grid matching")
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
        gf.addRow("", self.chk_grid_enabled)
        gf.addRow("", self.chk_grid_visible)
        gf.addRow("", self.chk_grid_lines)
        gf.addRow("", self.chk_grid_labels)
        gf.addRow("", self.chk_grid_full_scan)
        gf.addRow("", self.chk_grid_cal_match)
        tune_layout.addWidget(grid_group)

        ov_group = QGroupBox("Virtual Cursor Appearance (#D4FF00)")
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

        desk_group = QGroupBox("Windows Desktop Integration")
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
        self.lbl_hotkey_status.setStyleSheet("color: #9BA5B4; font-size: 11px;")
        df.addRow("", self.lbl_hotkey_status)

        self.chk_min_to_tray = QCheckBox("Minimize to system tray when closed")
        self.chk_min_to_tray.setChecked(self.settings.desktop.minimize_to_tray)
        self.chk_min_to_tray.toggled.connect(self._on_tuning_changed)
        self.chk_start_min = QCheckBox("Start minimized to system tray")
        self.chk_start_min.setChecked(self.settings.desktop.start_minimized)
        self.chk_start_min.toggled.connect(self._on_tuning_changed)
        self.chk_startup = QCheckBox("Launch at Windows startup (per-user)")
        self.chk_startup.setChecked(self.settings.desktop.launch_at_startup)
        self.chk_startup.toggled.connect(self.startup_toggled.emit)
        df.addRow("", self.chk_min_to_tray)
        df.addRow("", self.chk_start_min)
        df.addRow("", self.chk_startup)

        self.btn_open_data = QPushButton("Open Data Folder (%LOCALAPPDATA%\\EYE68)")
        self.btn_open_data.clicked.connect(self.open_data_dir_requested.emit)
        df.addRow("", self.btn_open_data)
        tune_layout.addWidget(desk_group)

        note = QLabel(
            "Gaze tracking alone never moves the real mouse cursor. OS clicks fire only on explicit thumb+index pinch / 1-finger (click) or 2-finger (double-click) gestures when enabled (press Ctrl+Alt+Shift+E to stop immediately)."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #7E8A9B; font-size: 11px; padding: 4px;")
        tune_layout.addWidget(note)
        tune_layout.addStretch(1)
        self.tabs.addTab(tab_tune, "Settings")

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

    def set_running_state(self, running: bool, status_label: str | None = None) -> None:
        self._is_running = running
        if running:
            self.btn_start_stop.setText("Stop Tracking")
            self.status_chip.setText(status_label or "RUNNING")
            self.status_chip.setStyleSheet(
                f"background-color: rgba(212, 255, 0, 0.14); border: 1px solid {ACCENT_HEX}; "
                f"border-radius: 10px; padding: 4px 12px; font-weight: 700; color: {ACCENT_HEX};"
            )
        else:
            self.btn_start_stop.setText("Start Tracking")
            self.status_chip.setText(status_label or "STOPPED")
            self.status_chip.setStyleSheet(
                "background-color: #20252F; border: 1px solid #323947; border-radius: 10px; "
                "padding: 4px 12px; font-weight: 700; color: #AEB8C7;"
            )

    def refresh_cameras(self) -> None:
        self.cmb_camera.blockSignals(True)
        self.cmb_camera.clear()
        cams = detect_cameras(max_indices=self.settings.camera.probe_max_indices, backend=self.settings.camera.backend)
        if not cams:
            self.cmb_camera.addItem("No webcam found (auto retry)", -1)
        else:
            for c in cams:
                self.cmb_camera.addItem(f"[{c.index}] {c.name} ({c.backend_name.upper()})", c.index)
            if self.settings.camera.device_index is not None:
                i = self.cmb_camera.findData(self.settings.camera.device_index)
                if i >= 0:
                    self.cmb_camera.setCurrentIndex(i)
        self.cmb_camera.blockSignals(False)

    def refresh_profiles(self, select_name: str | None = None) -> None:
        self.cmb_profile.blockSignals(True)
        self.cmb_profile.clear()
        names = list_profiles(self.settings.profiles_dir)
        self.cmb_profile.addItem("(none — preview)")
        for n in names:
            self.cmb_profile.addItem(n)
        target = select_name if select_name is not None else self.settings.calibration.active_profile_name
        idx = self.cmb_profile.findText(target)
        self.cmb_profile.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_profile.blockSignals(False)

    def show_profile(self, profile: CalibrationProfile | None) -> None:
        if profile is None:
            self.lbl_cal_summary.setText(
                "⚠ UNCALIBRATED PREVIEW — no profile in %LOCALAPPDATA%\\EYE68\\profiles yet. "
                "Click Calibrate / Recalibrate (16-pt) for steady, accurate tracking."
            )
            self.lbl_cal_summary.setStyleSheet("color: #FFB74D; font-weight: 600;")
            self.tbl_models.setRowCount(0)
            return
        self.lbl_cal_summary.setStyleSheet("color: #C2CCD8; font-weight: 500;")
        wm = profile.winner_metrics
        dpr_note = ""
        if (
            profile.screen.physical_width != self.screen.physical_width
            or profile.screen.physical_height != self.screen.physical_height
        ):
            dpr_note = (
                f" (profile was {profile.screen.physical_width}x{profile.screen.physical_height}; "
                "normalized mapping active — recalibrate recommended)"
            )
        self.lbl_cal_summary.setText(
            f"Active: {profile.name}  •  {profile.grid_points}-pt ({profile.total_samples} samples)  •  "
            f"Winner: {wm.display_name}  •  Val {wm.val_mean_px:.0f} px / CV {wm.cv_mean_px:.0f} px{dpr_note}"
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
                self.tbl_models.setItem(r, c, it)

    def show_accuracy_report(self, report: AccuracyReport, saved_path: str) -> None:
        self.lbl_acc_summary.setText(
            f"Last accuracy ({report.condition_label}): mean {report.mean_error_px:.1f} px, "
            f"median {report.median_error_px:.1f} px, p95 {report.p95_error_px:.1f} px, "
            f"jitter {report.filtered_jitter_rms_px:.1f} px (raw {report.raw_jitter_rms_px:.1f} px), "
            f"latency {report.mean_latency_ms:.1f} ms — saved to {saved_path}"
        )

    def update_telemetry(
        self,
        snapshot: TrackingSnapshot,
        hand_snapshot: HandSnapshot | None = None,
        elements_text: str = "—",
    ) -> None:
        self.lbl_cam_fps.setText(f"{snapshot.camera_fps:5.1f} FPS")
        self.lbl_proc_fps.setText(f"{snapshot.processing_fps:5.1f} FPS")
        nn_ms = float(snapshot.features.details.get("nn_ms", 0.0)) if snapshot.features else 0.0
        extra = f" | nn: {nn_ms:.1f}" if nn_ms > 0.0 else ""
        self.lbl_latency.setText(f"{snapshot.latency_ms:5.1f} ms (inf: {snapshot.inference_ms:.1f}{extra})")

        conf_pct = int(round((snapshot.features.confidence if snapshot.features else 0.0) * 100.0))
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

        if snapshot.stabilized.is_element_locked:
            self.lbl_cursor_mode.setText("SNAPPED ON ELEMENT")
        elif snapshot.stabilized.is_locked:
            if self.settings.filter.open_hand_move_enabled:
                self.lbl_cursor_mode.setText("LOCKED (open hand to move)")
            elif self.settings.filter.blink_to_move_enabled:
                self.lbl_cursor_mode.setText("LOCKED (blink to move)")
            else:
                self.lbl_cursor_mode.setText("LOCKED (0 px shake)")
        elif self.settings.filter.open_hand_move_enabled:
            self.lbl_cursor_mode.setText("MOVING (open hand)")
        elif self.settings.filter.fixation_lock_enabled or self.settings.filter.blink_to_move_enabled:
            self.lbl_cursor_mode.setText("GLIDING")
        else:
            self.lbl_cursor_mode.setText("MOVING")
        self.lbl_elements.setText(elements_text)
        if hand_snapshot is not None:
            self.lbl_gesture.setText(hand_snapshot.gesture_state)
        else:
            self.lbl_gesture.setText("No hand")

        # Throttled preview painting only when window is visible and not minimized.
        now = time.perf_counter()
        min_dt = 1.0 / max(5, int(self.settings.dashboard.preview_fps))
        if self.isVisible() and not self.isMinimized() and (now - self._last_preview_ts) >= min_dt:
            self._last_preview_ts = now
            annotated = _render_preview_frame(snapshot, self.settings, hand_snapshot=hand_snapshot)
            if annotated is not None:
                rgb = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
                h, w, ch = rgb.shape
                qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
                pm = QPixmap.fromImage(qimg).scaled(
                    self.preview_label.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
                self.preview_label.setPixmap(pm)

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
        self.btn_overlay.setText("Hide Virtual Cursor" if checked else "Show Virtual Cursor")
        self.overlay_toggled.emit(checked)
        self.settings_changed.emit()

    def _on_camera_combo(self) -> None:
        data = self.cmb_camera.currentData()
        if data is not None and int(data) >= 0:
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
        self.settings.filter.open_hand_move_enabled = self.chk_open_hand_move.isChecked()
        self.settings.filter.blink_to_move_enabled = self.chk_blink_to_move.isChecked()
        self.settings.filter.fixation_lock_enabled = self.chk_fix_lock.isChecked()
        self.settings.filter.fixation_lock_radius_px = float(self.spn_lock_radius.value())

        self.settings.tracking.use_subpixel_pupil_refinement = self.chk_subpixel_pupil.isChecked()
        self.settings.interaction.enable_discovery_ring = self.chk_discovery_ring.isChecked()
        self.settings.interaction.show_circle = self.chk_show_circle.isChecked()
        self.set_show_circle_ui(self.settings.interaction.show_circle)
        self.settings.interaction.ring_radius_px = int(self.spn_ring_radius.value())
        self.settings.interaction.max_detected_elements = int(self.spn_max_elements.value())
        self.settings.interaction.enable_hand_gestures = self.chk_hand_gestures.isChecked()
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
            f"Phase 1 Virtual Cursor  •  {self.screen.physical_width}x{self.screen.physical_height} "
            f"@ {int(round(self.screen.device_pixel_ratio * 100))}% DPI ({self.screen.name})"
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
        self.btn_grid_mode.setText(
            f"{self.settings.grid.rows}×{self.settings.grid.cols} Grid Snap: {'ON' if enabled else 'OFF'}"
        )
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
        self.btn_show_grid.setText("Grid: Visible" if visible else "Grid: Hidden")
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
        self.btn_show_circle.setText("Circle: Visible" if visible else "Circle: Hidden")
        self.btn_show_circle.blockSignals(False)
        self.chk_show_circle.blockSignals(True)
        self.chk_show_circle.setChecked(bool(visible))
        self.chk_show_circle.blockSignals(False)

    def set_click_actions_checkbox(self, enabled: bool) -> None:
        self.chk_click_actions.blockSignals(True)
        self.chk_click_actions.setChecked(bool(enabled))
        self.chk_click_actions.blockSignals(False)

    def show_settings_tab(self) -> None:
        self.tabs.setCurrentIndex(1)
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
