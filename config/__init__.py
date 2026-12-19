"""EYE68 configuration package."""

from config.paths import (
    app_icon_path,
    default_hand_model_path,
    is_compiled,
    notices_path,
    resolve_asset,
    user_data_dir,
)
from config.settings import (
    APP_VERSION,
    AppSettings,
    CalibrationSettings,
    CameraSettings,
    DashboardSettings,
    DesktopSettings,
    FilterSettings,
    InteractionSettings,
    OverlaySettings,
    ScreenInfo,
    TrackingSettings,
    default_data_dir,
    default_model_path,
    project_root,
)

__all__ = [
    "APP_VERSION",
    "AppSettings",
    "CalibrationSettings",
    "CameraSettings",
    "DashboardSettings",
    "DesktopSettings",
    "FilterSettings",
    "InteractionSettings",
    "OverlaySettings",
    "ScreenInfo",
    "TrackingSettings",
    "app_icon_path",
    "default_data_dir",
    "default_hand_model_path",
    "default_model_path",
    "is_compiled",
    "notices_path",
    "project_root",
    "resolve_asset",
    "user_data_dir",
]
