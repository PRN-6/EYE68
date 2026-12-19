"""Per-user Windows launch-at-startup registration (no administrator privileges required)."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from config.paths import is_compiled

logger = logging.getLogger(__name__)

_RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "EYE68"


def build_startup_command() -> str:
    """Build the command line stored in HKCU Run for current dev or compiled runtime."""
    if is_compiled():
        return f'"{Path(sys.executable).resolve()}" --minimized'

    py_exe = Path(sys.executable).resolve()
    pyw_exe = py_exe.with_name("pythonw.exe")
    runner = pyw_exe if pyw_exe.is_file() else py_exe
    main_script = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{runner}" "{main_script}" --minimized'


def get_startup_enabled(value_name: str = _VALUE_NAME) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, value_name)
            return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.debug("Could not read startup registry key: %s", exc)
        return False


def set_startup_enabled(enabled: bool, value_name: str = _VALUE_NAME) -> tuple[bool, str]:
    """Enable or disable per-user Windows auto-start in HKCU\\...\\Run."""
    if sys.platform != "win32":
        return False, "Startup registration is only supported on Windows."
    import winreg

    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            _RUN_KEY_PATH,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                cmd = build_startup_command()
                winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, cmd)
                logger.info("Enabled launch at startup: %s", cmd)
                return True, "Launch at startup enabled."
            try:
                winreg.DeleteValue(key, value_name)
            except FileNotFoundError:
                pass
            logger.info("Disabled launch at startup.")
            return True, "Launch at startup disabled."
    except OSError as exc:
        return False, f"Could not update startup setting: {exc}"
