"""Tests for VirtualCursorOverlay Win32 extended styles and Phase 1 cursor-safety invariants."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

from config.settings import OverlaySettings, ScreenInfo

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_only_click_executor_may_dispatch_os_click_events() -> None:
    """Safety isolation audit: gaze/overlay/UI modules never call OS mouse-injection APIs."""
    forbidden = [
        r"\bSetCursorPos\b",
        r"\bmouse_event\b",
        r"\bSendInput\b",
        r"\bShowCursor\s*\(\s*False",
        r"\bpyautogui\b",
        r"\bpynput\b",
        r"\bQCursor\.setPos\b",
    ]
    pattern = re.compile("|".join(forbidden))
    allowed_rel = Path("interaction") / "click_executor.py"
    py_files = [
        p
        for p in PROJECT_ROOT.rglob("*.py")
        if ".venv" not in p.parts and "tests" not in p.parts and p.relative_to(PROJECT_ROOT) != allowed_rel
    ]
    assert py_files, "Expected Python source files in project"
    offenders: list[str] = []
    for path in py_files:
        text = path.read_text(encoding="utf-8")
        for m in pattern.finditer(text):
            offenders.append(f"{path.relative_to(PROJECT_ROOT)}: {m.group(0)}")
    assert not offenders, f"Forbidden OS cursor control APIs outside click_executor.py: {offenders}"


def test_virtual_cursor_overlay_styles_and_opacity() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "windows" if sys.platform == "win32" else "offscreen")
    from PySide6.QtWidgets import QApplication

    from overlay.virtual_cursor import VirtualCursorOverlay, get_win32_ex_style

    app = QApplication.instance() or QApplication([])
    screen = ScreenInfo.from_physical(1920, 1080, 1.25)
    settings = OverlaySettings(enabled=True, color_hex="#D4FF00", radius_px=15, opacity=0.9)
    overlay = VirtualCursorOverlay(settings, screen)
    try:
        overlay.update_cursor_physical(960.0, 540.0, fade_opacity=1.0, is_frozen=False)
        app.processEvents()
        assert overlay.isVisible()
        assert overlay.settings.color_hex.upper() == "#D4FF00"
        assert overlay.windowOpacity() == pytest.approx(0.9, abs=0.05)

        if sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM") == "windows":
            import win32con

            ex_style = get_win32_ex_style(int(overlay.winId()))
            assert ex_style & win32con.WS_EX_LAYERED
            assert ex_style & win32con.WS_EX_TRANSPARENT
            assert ex_style & win32con.WS_EX_TOPMOST
            assert ex_style & win32con.WS_EX_TOOLWINDOW
            assert ex_style & win32con.WS_EX_NOACTIVATE
            assert not (ex_style & win32con.WS_EX_APPWINDOW)

        # Tracking loss fades and hides cleanly.
        overlay.update_cursor_physical(960.0, 540.0, fade_opacity=0.0, is_frozen=False)
        assert not overlay.isVisible()
    finally:
        overlay.hide()
        overlay.deleteLater()
