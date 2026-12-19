"""Native Windows desktop integration: single instance, tray icon, global hotkey, startup."""

from desktop.hotkey import GlobalHotkeyManager, parse_hotkey
from desktop.single_instance import SingleInstanceGuard
from desktop.startup import get_startup_enabled, set_startup_enabled
from desktop.tray import Eye68TrayIcon

__all__ = [
    "Eye68TrayIcon",
    "GlobalHotkeyManager",
    "SingleInstanceGuard",
    "get_startup_enabled",
    "parse_hotkey",
    "set_startup_enabled",
]
