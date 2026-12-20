"""MediaPipe Hand Landmarker worker thread sharing CameraCapture's latest frame."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np

from camera.capture import CameraCapture
from config.settings import InteractionSettings
from interaction.gesture_controller import (
    GestureEvent,
    GestureEventType,
    GestureRecognizer,
    is_open_hand_pose,
)
from tracking.face_tracker import _ensure_mediapipe_drawing_stub

_ensure_mediapipe_drawing_stub()

import mediapipe as mp  # noqa: E402
from mediapipe.tasks import python as mp_python  # noqa: E402
from mediapipe.tasks.python import vision  # noqa: E402

logger = logging.getLogger(__name__)

# Minimal hand skeleton edges for webcam preview visualization.
HAND_CONNECTIONS: tuple[tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
)


@dataclass(frozen=True)
class HandSnapshot:
    landmarks_norm: np.ndarray | None  # (21, 3) float32
    landmarks_px: np.ndarray | None  # (21, 3) float32
    pinch_ratio: float
    gesture_state: str
    timestamp_sec: float
    move_cursor_active: bool = False
    hand_count: int = 0
    open_hand_count: int = 0


class HandTrackerWorker:
    """Runs offline MediaPipe HandLandmarker in parallel with gaze tracking."""

    def __init__(self, camera: CameraCapture, settings: InteractionSettings) -> None:
        self._camera = camera
        self.settings = settings
        self._recognizer = GestureRecognizer(settings)
        self._lock = threading.Lock()
        self._latest_snapshot: HandSnapshot | None = None
        self._pending_events: list[GestureEvent] = []
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._error_message: str = ""
        self._standby_only: bool = False

    def set_standby_only(self, standby: bool) -> None:
        """Toggle lightweight 2-hand standby detection without firing gesture events."""
        with self._lock:
            changed = self._standby_only != bool(standby)
            self._standby_only = bool(standby)
            if changed:
                self._recognizer.reset()
                self._pending_events.clear()
                self._latest_snapshot = None

    @property
    def last_error(self) -> str:
        with self._lock:
            return self._error_message

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._recognizer.reset()
        self._stop_event.clear()
        with self._lock:
            self._latest_snapshot = None
            self._pending_events.clear()
            self._error_message = ""
        self._thread = threading.Thread(
            target=self._run_loop,
            name="EYE68-HandTracker",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 2.5) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        with self._lock:
            self._pending_events.clear()
            self._latest_snapshot = None

    def get_latest_snapshot(self) -> HandSnapshot | None:
        with self._lock:
            return self._latest_snapshot

    def drain_events(self, now_ts: float | None = None) -> list[GestureEvent]:
        ts = time.perf_counter() if now_ts is None else now_ts
        with self._lock:
            ev = self._recognizer.flush_timers(ts)
            if ev is not None:
                self._pending_events.append(ev)
            out = list(self._pending_events)
            self._pending_events.clear()
            return out

    def _run_loop(self) -> None:
        model_path = self.settings.resolved_hand_model_path()
        if not model_path.is_file():
            msg = f"Hand model missing at '{model_path}'. Run setup.bat to download hand_landmarker.task."
            logger.warning(msg)
            with self._lock:
                self._error_message = msg
            return

        try:
            options = vision.HandLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
                running_mode=vision.RunningMode.VIDEO,
                num_hands=2,
                min_hand_detection_confidence=float(self.settings.min_hand_detection_confidence),
                min_hand_presence_confidence=float(self.settings.min_hand_detection_confidence),
                min_tracking_confidence=float(self.settings.min_hand_tracking_confidence),
            )
            landmarker = vision.HandLandmarker.create_from_options(options)
        except Exception as exc:
            logger.exception("Failed initializing HandLandmarker")
            with self._lock:
                self._error_message = str(exc)
            return

        last_frame_id = 0
        last_ts_ms = -1
        had_hand = False
        idle_skip = 0

        try:
            while not self._stop_event.is_set():
                with self._lock:
                    standby_only = self._standby_only
                if standby_only:
                    if not self.settings.two_hand_start_enabled:
                        self._stop_event.wait(0.15)
                        continue
                elif not self.settings.enable_hand_gestures:
                    self._stop_event.wait(0.15)
                    continue

                frame = self._camera.wait_for_next_frame(last_frame_id, timeout=0.15)
                if frame is None:
                    continue
                last_frame_id = frame.frame_id

                # Throttle when idle to cut CPU usage (~10 Hz in standby, ~15 Hz while tracking).
                if standby_only or not had_hand:
                    stride = 3 if (standby_only and not had_hand) else 2
                    idle_skip = (idle_skip + 1) % stride
                    if idle_skip != 0:
                        continue

                h, w = frame.image_bgr.shape[:2]
                # Downscale moderately for fast hand inference (~8 ms on Ryzen 5 8645HS).
                if w > 640:
                    scale = 640.0 / float(w)
                    small = cv2.resize(frame.image_bgr, (640, int(round(h * scale))))
                else:
                    small = frame.image_bgr
                rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
                mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

                ts_ms = int(round(frame.timestamp * 1000.0))
                if ts_ms <= last_ts_ms:
                    ts_ms = last_ts_ms + 1
                last_ts_ms = ts_ms

                res = landmarker.detect_for_video(mp_img, ts_ms)
                now = time.perf_counter()

                hand_count = len(res.hand_landmarks) if res.hand_landmarks else 0
                open_hand_count = 0
                if hand_count > 0:
                    had_hand = True
                    open_ratio_thresh = float(self.settings.pinch_open_ratio)
                    for idx_h, h_lms in enumerate(res.hand_landmarks):
                        h_arr = np.array([[p.x, p.y, p.z] for p in h_lms], dtype=np.float32)
                        if is_open_hand_pose(h_arr, open_ratio_thresh):
                            open_hand_count += 1
                        if idx_h == 0:
                            arr_norm = h_arr
                    arr_px = arr_norm.copy()
                    arr_px[:, 0] *= float(w)
                    arr_px[:, 1] *= float(h)
                else:
                    had_hand = False
                    arr_norm = None
                    arr_px = None

                with self._lock:
                    if self._standby_only:
                        if hand_count >= 2:
                            state_label = "2 HANDS → START TRACKING"
                        elif hand_count == 1:
                            state_label = "1 hand visible (show 2 to start)"
                        else:
                            state_label = "Standby (show 2 hands to start)"
                        self._latest_snapshot = HandSnapshot(
                            landmarks_norm=arr_norm,
                            landmarks_px=arr_px,
                            pinch_ratio=1.0,
                            gesture_state=state_label,
                            timestamp_sec=now,
                            move_cursor_active=False,
                            hand_count=hand_count,
                            open_hand_count=open_hand_count,
                        )
                    else:
                        event = self._recognizer.update(arr_norm, now)
                        if event.event_type != GestureEventType.NONE:
                            self._pending_events.append(event)
                        g_state = (
                            "2 OPEN HANDS → STOP TRACKING"
                            if open_hand_count >= 2
                            else event.debug_state
                        )
                        self._latest_snapshot = HandSnapshot(
                            landmarks_norm=arr_norm,
                            landmarks_px=arr_px,
                            pinch_ratio=self._recognizer.last_pinch_ratio,
                            gesture_state=g_state,
                            timestamp_sec=now,
                            move_cursor_active=event.move_cursor_active,
                            hand_count=hand_count,
                            open_hand_count=open_hand_count,
                        )
        except Exception as exc:
            logger.exception("Unhandled error in HandTrackerWorker")
            with self._lock:
                self._error_message = str(exc)
        finally:
            try:
                landmarker.close()
            except Exception:
                pass
