# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller fallback spec for EYE68 standalone Windows x64 build."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / "models" / "face_landmarker.task"), "models"),
    (str(ROOT / "models" / "hand_landmarker.task"), "models"),
    (str(ROOT / "models" / "mobileone_s0_gaze.onnx"), "models"),
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "THIRD_PARTY_NOTICES.txt"), "."),
    (str(ROOT / "LICENSE"), "."),
]
binaries = []
hiddenimports = [
    "win32gui",
    "win32con",
    "win32api",
    "uiautomation",
    "comtypes",
    "comtypes.client",
    "sklearn.utils._typedefs",
    "sklearn.utils._heap",
    "sklearn.utils._sorting",
    "sklearn.utils._vector_sentinel",
    "sklearn.linear_model._ridge",
    "sklearn.kernel_ridge",
    "sklearn.metrics.pairwise",
    "sklearn.model_selection._split",
    "sklearn.preprocessing._polynomial",
]

for pkg in ("mediapipe", "onnxruntime", "cv2"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# Exclude unused heavy Qt/dev extras to keep installer size and startup fast.
excludes = [
    "tkinter",
    "pytest",
    "matplotlib",
    "sounddevice",
    "pandas",
    "pyarrow",
    "IPython",
    "notebook",
    "sqlalchemy",
    "streamlit",
    "altair",
    "openai",
    "litellm",
    "torch",
    "tensorflow",
    "faster_whisper",
    "ctranslate2",
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdf",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtCharts",
    "PySide6.QtMultimedia",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EYE68",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "assets" / "eye68.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="EYE68",
)
