"""Safe, opt-in Windows mouse click dispatcher (ONLY module permitted to send click events).

Used exclusively when the user performs an explicit one-finger click / double-click
gesture on a selected UI element, and only when ``InteractionSettings.enable_click_actions``
is enabled. Gaze tracking alone never moves or clicks the real Windows mouse cursor.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time

logger = logging.getLogger(__name__)

_INPUT_MOUSE = 0
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_ABSOLUTE = 0x8000

_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


def _to_virtual_desk_abs(phys_x: float, phys_y: float) -> tuple[int, int]:
    user32 = ctypes.windll.user32
    vx = user32.GetSystemMetrics(_SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(_SM_YVIRTUALSCREEN)
    vw = max(2, user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN))
    vh = max(2, user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN))
    ax = int(round(((phys_x - vx) * 65535.0) / float(vw - 1)))
    ay = int(round(((phys_y - vy) * 65535.0) / float(vh - 1)))
    return max(0, min(65535, ax)), max(0, min(65535, ay))


def _send_mouse_input(dx: int, dy: int, flags: int) -> bool:
    inp = _INPUT()
    inp.type = _INPUT_MOUSE
    inp.union.mi = _MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=None)
    sent = ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
    return sent == 1


class ClickExecutor:
    """Dispatches single or double left clicks via Win32 SendInput when explicitly enabled."""

    def __init__(self, enabled: bool = False, dry_run: bool = False) -> None:
        self.enabled = bool(enabled)
        self.dry_run = bool(dry_run)
        self.history: list[tuple[str, float, float]] = []

    def click(self, phys_x: float, phys_y: float, double: bool = False) -> bool:
        action = "double_click" if double else "click"
        if not self.enabled:
            logger.info("Click action '%s' skipped (click actions disabled).", action)
            return False

        self.history.append((action, float(phys_x), float(phys_y)))
        if self.dry_run or sys.platform != "win32":
            logger.info("[DRY RUN] %s at (%.0f, %.0f)", action, phys_x, phys_y)
            return True

        try:
            ax, ay = _to_virtual_desk_abs(phys_x, phys_y)
            move_flags = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
            if not _send_mouse_input(ax, ay, move_flags):
                return False
            time.sleep(0.012)
            for i in range(2 if double else 1):
                if i:
                    time.sleep(0.055)
                if not _send_mouse_input(ax, ay, _MOUSEEVENTF_LEFTDOWN | move_flags):
                    return False
                time.sleep(0.018)
                if not _send_mouse_input(ax, ay, _MOUSEEVENTF_LEFTUP | move_flags):
                    # Best effort release if Windows rejected the combined event.
                    _send_mouse_input(0, 0, _MOUSEEVENTF_LEFTUP)
                    return False
            logger.info("Dispatched %s at physical (%.0f, %.0f)", action, phys_x, phys_y)
            return True
        except Exception:
            logger.exception("Failed dispatching %s at (%.0f, %.0f)", action, phys_x, phys_y)
            return False
