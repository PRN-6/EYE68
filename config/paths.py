"""Resource, bundle, and user-data path resolution for dev and compiled builds.

Supports:
- Source / development execution
- Nuitka standalone and onefile builds (checks ``__compiled__``, module root, and executable dir)
- PyInstaller onedir and onefile builds (checks ``sys._MEIPASS`` and executable dir)

User settings, calibration profiles, accuracy reports, and logs always live in
``%LOCALAPPDATA%\\EYE68`` on Windows (never inside the install directory) so the
application runs cleanly without administrator privileges.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_compiled() -> bool:
    """Return True when running from a Nuitka- or PyInstaller-packaged executable."""
    if getattr(sys, "frozen", False):
        return True
    if "__compiled__" in globals():
        return True
    # Nuitka injects __compiled__ per module; also check __main__ in case this module differs.
    main_mod = sys.modules.get("__main__")
    if main_mod is not None and hasattr(main_mod, "__compiled__"):
        return True
    return False


def _bundle_root_candidates() -> list[Path]:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass).resolve())

    # Module-relative project/bundle root (works in dev, Nuitka standalone, and Nuitka onefile).
    candidates.append(Path(__file__).resolve().parent.parent)

    # Executable directory (works in PyInstaller onedir and Nuitka standalone side-by-side assets).
    if sys.executable:
        candidates.append(Path(sys.executable).resolve().parent)
    if sys.argv and sys.argv[0]:
        try:
            candidates.append(Path(sys.argv[0]).resolve().parent)
        except OSError:
            pass

    # Deduplicate preserving order.
    unique: list[Path] = []
    for c in candidates:
        if c not in unique:
            unique.append(c)
    return unique


def bundle_root() -> Path:
    """Return the primary directory containing bundled read-only assets."""
    return _bundle_root_candidates()[0]


def resolve_asset(relative_path: str | Path) -> Path:
    """Locate a bundled read-only asset across dev, Nuitka, and PyInstaller layouts."""
    rel = Path(relative_path)
    if rel.is_absolute():
        return rel
    for root in _bundle_root_candidates():
        candidate = root / rel
        if candidate.exists():
            return candidate
    # Return default expected location so error messages are clear and actionable.
    return _bundle_root_candidates()[0] / rel


def user_data_dir() -> Path:
    """Return the writable per-user data directory (%LOCALAPPDATA%\\EYE68 on Windows)."""
    env_override = os.environ.get("EYE68_DATA_DIR")
    if env_override:
        return Path(env_override)
    if sys.platform == "win32":
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) if local_appdata else (Path.home() / "AppData" / "Local")
        return base / "EYE68"
    return Path.home() / ".eye68"


def default_model_path() -> Path:
    return resolve_asset(Path("models") / "face_landmarker.task")


def default_hand_model_path() -> Path:
    return resolve_asset(Path("models") / "hand_landmarker.task")


def default_gaze_onnx_path() -> Path:
    return resolve_asset(Path("models") / "mobileone_s0_gaze.onnx")


def app_icon_path() -> Path:
    ico = resolve_asset(Path("assets") / "eye68.ico")
    if ico.is_file():
        return ico
    return resolve_asset(Path("assets") / "eye68.png")


def notices_path() -> Path:
    return resolve_asset("THIRD_PARTY_NOTICES.txt")
