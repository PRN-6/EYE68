"""Typed settings, path helpers, and DPI-aware screen geometry utilities."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any


from config.paths import default_gaze_onnx_path as _resolve_default_gaze_onnx_path
from config.paths import default_hand_model_path as _resolve_default_hand_model_path
from config.paths import default_model_path as _resolve_default_model_path
from config.paths import user_data_dir as _resolve_user_data_dir

APP_VERSION = "0.1.0"


def project_root() -> Path:
    """Return the root directory of the EYE68 repository or bundle."""
    return Path(__file__).resolve().parent.parent


def default_data_dir() -> Path:
    """Return the writable per-user data directory (%LOCALAPPDATA%\\EYE68 on Windows)."""
    return _resolve_user_data_dir()


def default_model_path() -> Path:
    """Return the bundled offline MediaPipe Face Landmarker model path."""
    return _resolve_default_model_path()


def default_hand_model_path() -> Path:
    """Return the bundled offline MediaPipe Hand Landmarker model path."""
    return _resolve_default_hand_model_path()


def default_gaze_onnx_path() -> Path:
    """Return the bundled offline MobileOne-S0 Gaze360 ONNX model path."""
    return _resolve_default_gaze_onnx_path()


@dataclass(frozen=True)
class ScreenInfo:
    """Canonical representation of a display's logical and physical geometry.

    Qt widgets operate in device-independent logical coordinates:
        (logical_x, logical_y) .. (logical_x + logical_width, logical_y + logical_height)
    Physical pixel coordinates are scaled by ``device_pixel_ratio``.
    Normalized coordinates (u, v) lie in [0, 1] x [0, 1] across the display.
    """

    name: str = "Primary"
    logical_x: int = 0
    logical_y: int = 0
    logical_width: int = 1536
    logical_height: int = 864
    device_pixel_ratio: float = 1.25
    physical_width: int = 1920
    physical_height: int = 1080

    @classmethod
    def from_physical(
        cls,
        physical_width: int,
        physical_height: int,
        device_pixel_ratio: float = 1.0,
        name: str = "Primary",
        logical_x: int = 0,
        logical_y: int = 0,
    ) -> "ScreenInfo":
        dpr = max(0.5, float(device_pixel_ratio))
        return cls(
            name=name,
            logical_x=int(logical_x),
            logical_y=int(logical_y),
            logical_width=max(1, int(round(physical_width / dpr))),
            logical_height=max(1, int(round(physical_height / dpr))),
            device_pixel_ratio=dpr,
            physical_width=max(1, int(physical_width)),
            physical_height=max(1, int(physical_height)),
        )

    @classmethod
    def from_qscreen(cls, screen: Any) -> "ScreenInfo":
        """Build ScreenInfo from a PySide6 QScreen instance."""
        geom = screen.geometry()
        dpr = float(screen.devicePixelRatio())
        phys_w = int(round(geom.width() * dpr))
        phys_h = int(round(geom.height() * dpr))
        return cls(
            name=screen.name() or "Primary",
            logical_x=int(geom.x()),
            logical_y=int(geom.y()),
            logical_width=max(1, int(geom.width())),
            logical_height=max(1, int(geom.height())),
            device_pixel_ratio=dpr,
            physical_width=max(1, phys_w),
            physical_height=max(1, phys_h),
        )

    def norm_to_logical(self, u: float, v: float) -> tuple[float, float]:
        return (
            self.logical_x + u * self.logical_width,
            self.logical_y + v * self.logical_height,
        )

    def logical_to_norm(self, x: float, y: float) -> tuple[float, float]:
        return (
            (x - self.logical_x) / max(1, self.logical_width),
            (y - self.logical_y) / max(1, self.logical_height),
        )

    def norm_to_physical(self, u: float, v: float) -> tuple[float, float]:
        return (u * self.physical_width, v * self.physical_height)

    def physical_to_norm(self, px: float, py: float) -> tuple[float, float]:
        return (px / max(1, self.physical_width), py / max(1, self.physical_height))

    def physical_to_logical(self, px: float, py: float) -> tuple[float, float]:
        u, v = self.physical_to_norm(px, py)
        return self.norm_to_logical(u, v)

    def logical_to_physical(self, lx: float, ly: float) -> tuple[float, float]:
        u, v = self.logical_to_norm(lx, ly)
        return self.norm_to_physical(u, v)

    def clamp_physical(self, px: float, py: float) -> tuple[float, float]:
        return (
            min(max(px, 0.0), float(self.physical_width - 1)),
            min(max(py, 0.0), float(self.physical_height - 1)),
        )

    def clamp_logical(self, lx: float, ly: float) -> tuple[float, float]:
        min_x = float(self.logical_x)
        min_y = float(self.logical_y)
        max_x = float(self.logical_x + self.logical_width - 1)
        max_y = float(self.logical_y + self.logical_height - 1)
        return (min(max(lx, min_x), max_x), min(max(ly, min_y), max_y))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ScreenInfo":
        return _from_dict(cls, data)


@dataclass
class CameraSettings:
    device_index: int | None = None
    preferred_width: int = 1280
    preferred_height: int = 720
    preferred_fps: int = 30
    backend: str = "auto"  # "auto" | "msmf" | "dshow" | "default"
    mirror_preview: bool = True
    reconnect_interval_sec: float = 1.5
    max_consecutive_failures: int = 10
    probe_max_indices: int = 5


@dataclass
class TrackingSettings:
    # Empty means resolve dynamically via config.paths.default_model_path() so dev and
    # compiled installs never retain stale paths across upgrades or folder moves.
    model_path: str = ""
    gaze_backend: str = "auto"  # "auto" | "mobileone_hybrid_v1" | "iris_landmark_v1"
    gaze_onnx_path: str = ""
    use_subpixel_pupil_refinement: bool = True
    min_face_detection_confidence: float = 0.5
    min_face_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.5
    blink_close_ear: float = 0.19
    blink_open_ear: float = 0.23
    blink_blendshape_close: float = 0.55
    blink_blendshape_open: float = 0.35
    blink_recovery_ms: float = 90.0
    min_gaze_confidence: float = 0.22
    max_head_yaw_deg: float = 38.0
    max_head_pitch_deg: float = 30.0
    use_pose_compensation: bool = True

    def resolved_model_path(self) -> Path:
        return Path(self.model_path) if self.model_path else default_model_path()

    def resolved_gaze_onnx_path(self) -> Path:
        return Path(self.gaze_onnx_path) if self.gaze_onnx_path else default_gaze_onnx_path()


@dataclass
class FilterSettings:
    # Tuned for physical-pixel coordinates (e.g. 1920x1080 at ~30 FPS).
    # Fixation-lock holds the cursor dead-still when gazing inside lock_radius_px so it
    # moves smoothly to a position and stays there without micro-shaking.
    min_cutoff: float = 0.55
    beta: float = 0.004
    d_cutoff: float = 1.0
    outlier_velocity_px_per_s: float = 7500.0
    outlier_confirm_frames: int = 2
    outlier_confirm_radius_px: float = 220.0
    confidence_smoothing_strength: float = 0.65
    freeze_on_blink: bool = True
    lost_fade_delay_ms: float = 150.0
    lost_fade_duration_ms: float = 350.0
    fixation_deadzone_px: float = 0.0
    blink_to_move_enabled: bool = False
    blink_move_min_distance_px: float = 80.0
    blink_settle_frames: int = 4
    open_hand_move_enabled: bool = True
    fixation_lock_enabled: bool = True
    fixation_lock_radius_px: float = 120.0
    fixation_break_ms: float = 200.0
    fixation_median_window: int = 7
    fixation_glide_ms: float = 160.0
    fixation_settle_radius_px: float = 55.0
    fixation_settle_ms: float = 220.0
    element_break_multiplier: float = 1.85


@dataclass
class InteractionSettings:
    """Discovery ring, hand gestures (pinch cycle + one-finger click), and click actions."""

    hand_model_path: str = ""
    enable_discovery_ring: bool = True
    show_circle: bool = False
    ring_appear_delay_ms: float = 160.0
    ring_radius_px: int = 140
    max_detected_elements: int = 60
    enable_hand_gestures: bool = True
    two_hand_start_enabled: bool = True
    two_hand_start_hold_frames: int = 4
    enable_click_actions: bool = False
    open_hand_hold_frames: int = 2
    open_hand_release_frames: int = 2
    pinch_close_ratio: float = 0.37
    pinch_open_ratio: float = 0.45
    pinch_hold_frames: int = 2
    pinch_cooldown_ms: float = 260.0
    pinch_repeat_hold_ms: float = 0.0  # 0 = strictly one element per deliberate pinch (no auto-cycling).
    post_pinch_click_guard_ms: float = 550.0
    one_finger_min_pinch_ratio: float = 0.56
    finger_click_hold_frames: int = 5
    finger_click_release_frames: int = 3
    one_finger_tap_velocity: float = 1.25
    one_finger_tap_delta: float = 0.19
    double_click_window_ms: float = 420.0
    click_cooldown_ms: float = 500.0
    min_hand_detection_confidence: float = 0.55
    min_hand_tracking_confidence: float = 0.50

    def resolved_hand_model_path(self) -> Path:
        return Path(self.hand_model_path) if self.hand_model_path else default_hand_model_path()


@dataclass
class CalibrationSettings:
    grid_points: int = 16  # 9, 16, or 25
    margin_ratio: float = 0.06
    settle_duration_ms: float = 480.0
    sample_duration_ms: float = 950.0
    min_samples_per_target: int = 10
    target_samples_per_target: int = 28
    max_head_speed_deg_per_s: float = 20.0
    max_head_shift_per_s: float = 0.20
    head_drift_warn_deg: float = 7.0
    mad_outlier_sigma: float = 2.5
    validation_fraction: float = 0.25
    randomize_order: bool = False
    active_profile_name: str = "default"


@dataclass
class OverlaySettings:
    enabled: bool = True
    color_hex: str = "#D4FF00"
    radius_px: int = 15
    outline_width_px: float = 2.4
    center_dot_radius_px: float = 2.8
    opacity: float = 0.92
    glow_intensity: float = 0.65
    glow_radius_px: int = 16


@dataclass
class DashboardSettings:
    preview_fps: int = 25
    show_mesh: bool = False
    show_eye_landmarks: bool = True
    show_iris_landmarks: bool = True
    show_head_pose_axes: bool = True
    show_gaze_vector: bool = True


@dataclass
class GridSettings:
    """Screen grid targeting mode (defaults to invisible grid + hidden circle)."""

    enabled: bool = True  # Toggleable in dashboard Controls, Settings, and system tray.
    rows: int = 4
    cols: int = 4
    show_grid_overlay: bool = False
    show_grid_lines: bool = True
    show_cell_labels: bool = True
    grid_line_opacity: float = 0.24
    scan_full_cell: bool = True
    switch_margin: float = 0.14
    cell_switch_dwell_ms: float = 220.0
    cursor_glide_ms: float = 420.0
    use_calibration_matching: bool = True
    max_elements_per_cell: int = 80


@dataclass
class DesktopSettings:
    minimize_to_tray: bool = True
    start_minimized: bool = False
    launch_at_startup: bool = False  # Disabled by default; per-user HKCU Run key only.
    emergency_hotkey: str = "Ctrl+Alt+Shift+E"
    target_monitor_name: str = ""  # Empty means primary monitor.


@dataclass
class AppSettings:
    camera: CameraSettings = field(default_factory=CameraSettings)
    tracking: TrackingSettings = field(default_factory=TrackingSettings)
    filter: FilterSettings = field(default_factory=FilterSettings)
    calibration: CalibrationSettings = field(default_factory=CalibrationSettings)
    overlay: OverlaySettings = field(default_factory=OverlaySettings)
    dashboard: DashboardSettings = field(default_factory=DashboardSettings)
    desktop: DesktopSettings = field(default_factory=DesktopSettings)
    interaction: InteractionSettings = field(default_factory=InteractionSettings)
    grid: GridSettings = field(default_factory=GridSettings)

    @property
    def data_dir(self) -> Path:
        return default_data_dir()

    @property
    def profiles_dir(self) -> Path:
        return self.data_dir / "profiles"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def settings_path(self) -> Path:
        return self.data_dir / "settings.json"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def save(self, path: Path | None = None) -> Path:
        target = path or self.settings_path
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        tmp.replace(target)
        return target

    @classmethod
    def load(cls, path: Path | None = None) -> "AppSettings":
        target = path or (default_data_dir() / "settings.json")
        if not target.exists():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        return cls(
            camera=_from_dict(CameraSettings, raw.get("camera", {})),
            tracking=_from_dict(TrackingSettings, raw.get("tracking", {})),
            filter=_from_dict(FilterSettings, raw.get("filter", {})),
            calibration=_from_dict(CalibrationSettings, raw.get("calibration", {})),
            overlay=_from_dict(OverlaySettings, raw.get("overlay", {})),
            dashboard=_from_dict(DashboardSettings, raw.get("dashboard", {})),
            desktop=_from_dict(DesktopSettings, raw.get("desktop", {})),
            interaction=_from_dict(InteractionSettings, raw.get("interaction", {})),
            grid=_from_dict(GridSettings, raw.get("grid", {})),
        )


def _from_dict(cls: type, data: Any) -> Any:
    if not isinstance(data, dict):
        return cls()
    valid = {f.name for f in fields(cls)}
    filtered = {k: v for k, v in data.items() if k in valid}
    return cls(**filtered)
