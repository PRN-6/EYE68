"""Tests for native Windows integration, asset path resolution, and multi-monitor settings."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from config.paths import app_icon_path, default_model_path, notices_path, resolve_asset, user_data_dir
from config.settings import AppSettings, ScreenInfo
from desktop.hotkey import parse_hotkey
from desktop.single_instance import SingleInstanceGuard
from desktop.startup import build_startup_command, get_startup_enabled, set_startup_enabled


def test_user_data_dir_defaults_to_localappdata_on_windows(monkeypatch) -> None:
    monkeypatch.delenv("EYE68_DATA_DIR", raising=False)
    if sys.platform == "win32":
        d = user_data_dir()
        assert d.name == "EYE68"
        assert "Local" in str(d) or str(d).lower().startswith(str(Path(os.environ["LOCALAPPDATA"])).lower())

    monkeypatch.setenv("EYE68_DATA_DIR", str(Path("D:/temp_eye68_test")))
    assert user_data_dir() == Path("D:/temp_eye68_test")


def test_bundled_assets_resolve() -> None:
    assert default_model_path().is_file()
    assert app_icon_path().is_file()
    assert notices_path().is_file()
    assert resolve_asset("LICENSE").is_file()


def test_hotkey_parser_valid_and_invalid() -> None:
    mods, vk = parse_hotkey("Ctrl+Alt+Shift+E")
    assert mods == (0x0002 | 0x0001 | 0x0004)
    assert vk == ord("E")

    mods2, vk2 = parse_hotkey("Ctrl+F12")
    assert mods2 == 0x0002
    assert vk2 == 0x7B

    with pytest.raises(ValueError):
        parse_hotkey("E")  # Must include a modifier.
    with pytest.raises(ValueError):
        parse_hotkey("")


def test_startup_disabled_by_default_and_hkcu_roundtrip() -> None:
    s = AppSettings()
    assert s.desktop.launch_at_startup is False
    cmd = build_startup_command()
    assert "--minimized" in cmd

    if sys.platform == "win32":
        test_key = "EYE68_TestStartupEntry"
        try:
            ok_on, msg_on = set_startup_enabled(True, value_name=test_key)
            assert ok_on, msg_on
            assert get_startup_enabled(value_name=test_key) is True
            ok_off, msg_off = set_startup_enabled(False, value_name=test_key)
            assert ok_off, msg_off
            assert get_startup_enabled(value_name=test_key) is False
        finally:
            set_startup_enabled(False, value_name=test_key)


def test_single_instance_guard_blocks_duplicate() -> None:
    g1 = SingleInstanceGuard(name="EYE68_TestIPC_Unit", mutex_name="Local\\EYE68_TestMutex_Unit")
    g2 = SingleInstanceGuard(name="EYE68_TestIPC_Unit", mutex_name="Local\\EYE68_TestMutex_Unit")
    try:
        assert g1.try_acquire() is True
        assert g2.try_acquire() is False
    finally:
        g2.release()
        g1.release()


def test_multimonitor_negative_origin_mapping() -> None:
    left_mon = ScreenInfo.from_physical(2560, 1440, device_pixel_ratio=1.5, name="DP-1", logical_x=-1707, logical_y=0)
    lx, ly = left_mon.norm_to_logical(0.5, 0.5)
    assert lx == pytest.approx(-1707 + left_mon.logical_width * 0.5)
    assert ly == pytest.approx(left_mon.logical_height * 0.5)
    px, py = left_mon.logical_to_physical(lx, ly)
    assert px == pytest.approx(1280.0)
    assert py == pytest.approx(720.0)


def test_tray_icon_initializes() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "windows" if sys.platform == "win32" else "offscreen")
    from PySide6.QtWidgets import QApplication

    from desktop.tray import Eye68TrayIcon

    _ = QApplication.instance() or QApplication([])
    tray = Eye68TrayIcon()
    tray.set_running(True, "Tracking (30 FPS)")
    tray.set_running(False, "Stopped")
    tray.hide()
