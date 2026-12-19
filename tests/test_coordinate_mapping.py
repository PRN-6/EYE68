"""Unit tests for DPI-aware screen coordinate mapping."""

from __future__ import annotations

import pytest

from config.settings import AppSettings, ScreenInfo


@pytest.mark.parametrize(
    "phys_w,phys_h,dpr,lx,ly",
    [
        (1920, 1080, 1.0, 0, 0),
        (1920, 1080, 1.25, 0, 0),
        (2560, 1440, 1.5, 1920, 0),
        (3840, 2160, 2.0, -1920, 0),
    ],
)
def test_screen_info_roundtrip(phys_w: int, phys_h: int, dpr: float, lx: int, ly: int) -> None:
    info = ScreenInfo.from_physical(phys_w, phys_h, dpr, logical_x=lx, logical_y=ly)
    assert info.logical_width == round(phys_w / dpr)
    assert info.logical_height == round(phys_h / dpr)

    for u, v in [(0.0, 0.0), (0.25, 0.75), (0.5, 0.5), (1.0, 1.0)]:
        px, py = info.norm_to_physical(u, v)
        u2, v2 = info.physical_to_norm(px, py)
        assert u2 == pytest.approx(u)
        assert v2 == pytest.approx(v)

        log_x, log_y = info.physical_to_logical(px, py)
        px2, py2 = info.logical_to_physical(log_x, log_y)
        assert px2 == pytest.approx(px)
        assert py2 == pytest.approx(py)
        assert log_x == pytest.approx(lx + u * info.logical_width)
        assert log_y == pytest.approx(ly + v * info.logical_height)


def test_screen_clamping() -> None:
    info = ScreenInfo.from_physical(1920, 1080, 1.25, logical_x=100, logical_y=50)
    assert info.clamp_physical(-50.0, 5000.0) == (0.0, 1079.0)
    assert info.clamp_logical(0.0, 9999.0) == (100.0, 50.0 + info.logical_height - 1)


def test_settings_json_roundtrip(tmp_path) -> None:
    s = AppSettings()
    s.filter.min_cutoff = 1.75
    s.overlay.color_hex = "#D4FF00"
    s.calibration.grid_points = 16
    p = tmp_path / "settings.json"
    s.save(p)
    loaded = AppSettings.load(p)
    assert loaded.filter.min_cutoff == pytest.approx(1.75)
    assert loaded.overlay.color_hex == "#D4FF00"
    assert loaded.calibration.grid_points == 16
