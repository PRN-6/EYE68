"""Global Windows emergency keyboard shortcut using RegisterHotKey + Qt native filter."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import sys
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication

logger = logging.getLogger(__name__)

_WM_HOTKEY = 0x0312
_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_WIN = 0x0008
_MOD_NOREPEAT = 0x4000

_SPECIAL_VK: dict[str, int] = {
    "SPACE": 0x20,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "PAUSE": 0x13,
    "END": 0x23,
    "HOME": 0x24,
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
}


def parse_hotkey(combo: str) -> tuple[int, int]:
    """Parse a human-readable hotkey like 'Ctrl+Alt+Shift+E' into (modifiers, vk_code)."""
    parts = [p.strip().upper() for p in (combo or "").split("+") if p.strip()]
    if not parts:
        raise ValueError("Hotkey string is empty.")

    mods = 0
    key_token: str | None = None
    for token in parts:
        if token in ("CTRL", "CONTROL"):
            mods |= _MOD_CONTROL
        elif token == "ALT":
            mods |= _MOD_ALT
        elif token == "SHIFT":
            mods |= _MOD_SHIFT
        elif token in ("WIN", "META", "SUPER"):
            mods |= _MOD_WIN
        else:
            if key_token is not None:
                raise ValueError(f"Multiple key tokens in hotkey '{combo}'.")
            key_token = token

    if key_token is None:
        raise ValueError(f"No primary key specified in hotkey '{combo}'.")
    if mods == 0:
        raise ValueError(f"Global hotkey '{combo}' must include at least one modifier (Ctrl/Alt/Shift).")

    if key_token in _SPECIAL_VK:
        vk = _SPECIAL_VK[key_token]
    elif len(key_token) == 1 and ("A" <= key_token <= "Z" or "0" <= key_token <= "9"):
        vk = ord(key_token)
    else:
        raise ValueError(f"Unsupported key token '{key_token}' in hotkey '{combo}'.")

    return mods, vk


class _WinHotkeyEventFilter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, callback: Callable[[], None]) -> None:
        super().__init__()
        self._hotkey_id = hotkey_id
        self._callback = callback

    def nativeEventFilter(self, event_type: bytes, message: int) -> tuple[bool, int]:
        if event_type != b"windows_generic_MSG" or not message:
            return False, 0
        try:
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == _WM_HOTKEY and int(msg.wParam) == self._hotkey_id:
                self._callback()
                return True, 0
        except Exception:
            logger.exception("Error handling WM_HOTKEY event")
        return False, 0


class GlobalHotkeyManager:
    """Registers and listens for a global Windows emergency kill-switch hotkey."""

    HOTKEY_ID = 0x6801

    def __init__(self, on_triggered: Callable[[], None]) -> None:
        self._on_triggered = on_triggered
        self._registered = False
        self._active_combo = ""
        self._filter: _WinHotkeyEventFilter | None = None

    @property
    def is_registered(self) -> bool:
        return self._registered

    @property
    def active_combo(self) -> str:
        return self._active_combo

    def register(self, combo: str) -> tuple[bool, str]:
        self.unregister()
        try:
            mods, vk = parse_hotkey(combo)
        except ValueError as exc:
            return False, str(exc)

        if sys.platform != "win32":
            return False, "Global hotkeys are only supported on Windows."

        app = QCoreApplication.instance()
        if app is None:
            return False, "Qt application not initialized."

        ok = bool(ctypes.windll.user32.RegisterHotKey(None, self.HOTKEY_ID, mods | _MOD_NOREPEAT, vk))
        if not ok:
            err = ctypes.windll.kernel32.GetLastError()
            return False, f"Could not register '{combo}' (Windows error {err}; may be in use by another app)."

        self._filter = _WinHotkeyEventFilter(self.HOTKEY_ID, self._on_triggered)
        app.installNativeEventFilter(self._filter)
        self._registered = True
        self._active_combo = combo
        logger.info("Registered global emergency hotkey: %s", combo)
        return True, f"Emergency stop hotkey active: {combo}"

    def unregister(self) -> None:
        if sys.platform == "win32" and self._registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(None, self.HOTKEY_ID)
            except Exception:
                pass
        app = QCoreApplication.instance()
        if app is not None and self._filter is not None:
            try:
                app.removeNativeEventFilter(self._filter)
            except Exception:
                pass
        self._filter = None
        self._registered = False
        self._active_combo = ""
