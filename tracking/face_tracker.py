"""MediaPipe Face Landmarker wrapper (Tasks API, offline local model)."""

from __future__ import annotations

import logging
import sys
import time
import types
from dataclasses import dataclass

import cv2
import numpy as np


def _ensure_mediapipe_drawing_stub() -> None:
    """Prevent mediapipe 1.2+'s eager drawing_utils import from requiring unused matplotlib.

    EYE68 renders all overlays with OpenCV and never calls MediaPipe's plotting helpers.
    When matplotlib is intentionally excluded from standalone builds, provide minimal
    placeholder modules so ``mediapipe.tasks.python.vision`` imports cleanly without bloat.
    """
    if "matplotlib" in sys.modules:
        return
    try:
        import matplotlib  # noqa: F401
    except ImportError:
        mpl = types.ModuleType("matplotlib")
        plt = types.ModuleType("matplotlib.pyplot")
        mpl.pyplot = plt  # type: ignore[attr-defined]
        sys.modules["matplotlib"] = mpl
        sys.modules["matplotlib.pyplot"] = plt


_ensure_mediapipe_drawing_stub()

import mediapipe as mp  # noqa: E402
from mediapipe.tasks import python as mp_python  # noqa: E402
from mediapipe.tasks.python import vision  # noqa: E402

from config.settings import TrackingSettings  # noqa: E402

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FaceDetection:
    """Single-frame MediaPipe Face Landmarker result in unflipped camera coordinates."""

    landmarks_norm: np.ndarray  # (N, 3) float32, x,y in [0,1], z relative to width
    landmarks_px: np.ndarray  # (N, 3) float32, x in [0,W], y in [0,H], z in pixel units
    blendshapes: dict[str, float]
    transformation_matrix: np.ndarray | None  # (4, 4) float64 canonical-face-to-camera matrix
    frame_width: int
    frame_height: int
    timestamp_sec: float
    inference_ms: float
    frame_bgr: np.ndarray | None = None

    @property
    def has_iris_landmarks(self) -> bool:
        return self.landmarks_norm.shape[0] >= 478


class FaceTracker:
    """Runs MediaPipe Face Landmarker in VIDEO mode with monotonic timestamps."""

    def __init__(self, settings: TrackingSettings) -> None:
        self.settings = settings
        model_path = settings.resolved_model_path()
        if not model_path.is_file():
            raise FileNotFoundError(
                f"MediaPipe model not found at '{model_path}'. "
                "Re-run setup.bat (or setup_windows.ps1) to install face_landmarker.task for offline use."
            )

        base_options = mp_python.BaseOptions(model_asset_path=str(model_path))
        options = vision.FaceLandmarkerOptions(
            base_options=base_options,
            running_mode=vision.RunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=float(settings.min_face_detection_confidence),
            min_face_presence_confidence=float(settings.min_face_presence_confidence),
            min_tracking_confidence=float(settings.min_tracking_confidence),
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(options)
        self._last_timestamp_ms: int = -1
        self._closed: bool = False
        logger.info("Initialized FaceLandmarker from %s", model_path)

    def detect(self, frame_bgr: np.ndarray, timestamp_sec: float) -> FaceDetection | None:
        """Detect face, iris landmarks, blendshapes, and transformation matrix."""
        if self._closed or frame_bgr is None or frame_bgr.size == 0:
            return None

        t0 = time.perf_counter()
        h, w = frame_bgr.shape[:2]
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

        # MediaPipe VIDEO mode requires strictly increasing integer millisecond timestamps.
        ts_ms = int(round(timestamp_sec * 1000.0))
        if ts_ms <= self._last_timestamp_ms:
            ts_ms = self._last_timestamp_ms + 1
        self._last_timestamp_ms = ts_ms

        result = self._landmarker.detect_for_video(mp_image, ts_ms)
        inference_ms = (time.perf_counter() - t0) * 1000.0

        if not result.face_landmarks:
            return None

        lms = result.face_landmarks[0]
        arr_norm = np.array([[p.x, p.y, p.z] for p in lms], dtype=np.float32)
        if len(arr_norm) < 468 or not np.isfinite(arr_norm).all():
            return None
        arr_px = arr_norm.copy()
        arr_px[:, 0] *= float(w)
        arr_px[:, 1] *= float(h)
        arr_px[:, 2] *= float(w)

        blendshapes: dict[str, float] = {}
        if result.face_blendshapes:
            for cat in result.face_blendshapes[0]:
                if cat.category_name:
                    blendshapes[cat.category_name] = float(cat.score)

        matrix: np.ndarray | None = None
        if result.facial_transformation_matrixes:
            m = np.asarray(result.facial_transformation_matrixes[0], dtype=np.float64)
            if m.shape == (4, 4) and np.all(np.isfinite(m)):
                matrix = m

        return FaceDetection(
            landmarks_norm=arr_norm,
            landmarks_px=arr_px,
            blendshapes=blendshapes,
            transformation_matrix=matrix,
            frame_width=int(w),
            frame_height=int(h),
            timestamp_sec=float(timestamp_sec),
            inference_ms=inference_ms,
            frame_bgr=frame_bgr,
        )

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._landmarker.close()
            except Exception:
                pass

    def __enter__(self) -> "FaceTracker":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
