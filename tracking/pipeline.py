"""Decoupled background tracking pipeline connecting camera, MediaPipe, gaze, and stabilizer."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from typing import Callable

import numpy as np

from calibration.calibrator import CalibrationProfile
from camera.capture import CameraCapture, CameraState
from config.settings import AppSettings, FilterSettings, ScreenInfo
from filters.one_euro import GazeStabilizer, StabilizedGaze
from tracking.eye_tracker import BinocularEyeResult, EyeTracker
from tracking.face_tracker import FaceDetection, FaceTracker
from tracking.gaze_estimator import GazeBackend, GazeFeatures, create_gaze_backend
from tracking.head_pose import HeadPose, HeadPoseEstimator

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TrackingSnapshot:
    """Immutable snapshot emitted by TrackingPipeline after each processed frame."""

    frame_id: int
    timestamp_sec: float
    frame_bgr: np.ndarray | None
    face: FaceDetection | None
    head_pose: HeadPose | None
    eyes: BinocularEyeResult | None
    features: GazeFeatures | None
    raw_px: tuple[float, float] | None
    stabilized: StabilizedGaze
    camera_fps: float
    processing_fps: float
    inference_ms: float
    latency_ms: float
    is_calibrated: bool
    status_text: str


class TrackingPipeline:
    """Runs capture -> face/eye/pose -> gaze -> regression -> stabilizer off the UI thread."""

    def __init__(
        self,
        settings: AppSettings,
        screen: ScreenInfo,
        backend_name: str | None = None,
        on_camera_state: Callable[[CameraState, str], None] | None = None,
    ) -> None:
        self.settings = settings
        self.screen = screen
        req_backend = backend_name if backend_name is not None else settings.tracking.gaze_backend
        self._on_camera_state = on_camera_state

        self._camera = CameraCapture(settings.camera, on_state_change=self._handle_camera_state)
        self._head_pose = HeadPoseEstimator()
        self._eye_tracker = EyeTracker(settings.tracking)
        try:
            self._gaze_backend: GazeBackend = create_gaze_backend(req_backend, settings.tracking)
        except Exception:
            if backend_name is not None or req_backend == "auto":
                raise
            logger.warning("Unavailable saved gaze engine %s, switching to auto", req_backend)
            settings.tracking.gaze_backend = "auto"
            self._gaze_backend = create_gaze_backend("auto", settings.tracking)
        self.backend_name = self._gaze_backend.name
        self._stabilizer = GazeStabilizer(self._effective_filter(), screen)

        self._lock = threading.Lock()
        self._profile: CalibrationProfile | None = None
        self._latest_snapshot: TrackingSnapshot | None = None
        self._proc_timestamps: deque[float] = deque(maxlen=90)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._error_message: str = ""

    @property
    def backend(self) -> GazeBackend:
        return self._gaze_backend

    def set_backend(self, requested_name: str) -> str:
        """Swap gaze backend safely (restarts worker briefly if currently running)."""
        new_backend = create_gaze_backend(requested_name, self.settings.tracking)
        was_running = self.is_running
        if was_running:
            self.stop()
        old = self._gaze_backend
        old.close()
        self._gaze_backend = new_backend
        self.backend_name = new_backend.name
        if self.profile is not None and not self.matches_profile(self.profile):
            self.set_profile(None)
        else:
            self._stabilizer.reset()
        if was_running:
            self.start()
        return self.backend_name

    def close(self) -> None:
        self.stop()
        self._gaze_backend.close()

    @property
    def camera(self) -> CameraCapture:
        return self._camera

    def snap_to_element(self, phys_x: float, phys_y: float, timestamp: float | None = None) -> StabilizedGaze:
        ts = time.perf_counter() if timestamp is None else float(timestamp)
        with self._lock:
            return self._stabilizer.snap_to_element(phys_x, phys_y, ts)

    def hold_ring_anchor(
        self,
        phys_x: float,
        phys_y: float,
        ring_radius_px: float,
        timestamp: float | None = None,
    ) -> StabilizedGaze:
        ts = time.perf_counter() if timestamp is None else float(timestamp)
        with self._lock:
            return self._stabilizer.hold_ring_anchor(phys_x, phys_y, ring_radius_px, ts)

    def release_ring_hold(self) -> None:
        with self._lock:
            self._stabilizer.release_ring_hold()

    def release_element_lock(self) -> None:
        with self._lock:
            self._stabilizer.release_element_lock()

    def set_move_gesture_active(self, active: bool, timestamp: float | None = None) -> None:
        ts = time.perf_counter() if timestamp is None else float(timestamp)
        with self._lock:
            self._stabilizer.set_gaze_move_active(active, ts)

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def camera_state(self) -> CameraState:
        return self._camera.state

    @property
    def camera_info(self) -> str:
        return self._camera.active_device_info

    @property
    def camera_status_message(self) -> str:
        return self._camera.status_message

    @property
    def last_error(self) -> str:
        with self._lock:
            return self._error_message

    @property
    def profile(self) -> CalibrationProfile | None:
        with self._lock:
            return self._profile

    def matches_profile(self, profile: CalibrationProfile) -> bool:
        return (profile.backend_name == self.backend_name
                and profile.model.feature_names == self.backend.feature_names)

    def set_profile(self, profile: CalibrationProfile | None) -> None:
        if profile is not None:
            if not self.matches_profile(profile):
                raise ValueError("Profile uses a different gaze engine or feature set. Switch engines or recalibrate.")
            model = profile.model
            if (not profile.model_comparison or model.raw_mean.shape != (len(model.feature_names),)
                    or model.poly_degree not in (1, 2) or np.any(model.raw_scale <= 0)
                    or np.any(model.design_scale <= 0)
                    or not np.isfinite(model.predict_norm_batch(model.raw_mean)).all()):
                raise ValueError("This calibration profile is incomplete. Please recalibrate.")
        with self._lock:
            self._profile = profile
            self._latest_snapshot = None
            self._stabilizer.reset()

    def _effective_filter(self) -> FilterSettings:
        # A disabled hand detector must never leave gaze permanently gated.
        f = replace(self.settings.filter)
        if not self.settings.interaction.enable_hand_gestures:
            f.open_hand_move_enabled = False
        if f.blink_to_move_enabled:
            f.freeze_on_blink = True
        return f

    def set_screen(self, screen: ScreenInfo) -> None:
        with self._lock:
            self.screen = screen
            self._latest_snapshot = None
            self._stabilizer.update_settings(self._effective_filter(), screen)
            self._stabilizer.reset()

    def apply_filter_settings(self) -> None:
        with self._lock:
            prev, new = self._stabilizer.settings, self._effective_filter()
            self._stabilizer.update_settings(new, self.screen)
            if any(getattr(prev, k) != getattr(new, k) for k in
                   ("open_hand_move_enabled", "blink_to_move_enabled", "fixation_lock_enabled")):
                self._stabilizer.reset()
                self._latest_snapshot = None

    def switch_camera(self, device_index: int | None) -> None:
        self._camera.switch_camera(device_index)

    def _handle_camera_state(self, state: CameraState, message: str) -> None:
        if state in (CameraState.RECONNECTING, CameraState.ERROR):
            self._head_pose.reset()
            self._eye_tracker.reset()
        if self._on_camera_state is not None:
            self._on_camera_state(state, message)

    def start(self) -> None:
        if self.is_running:
            return
        with self._lock:
            self._error_message = ""
            self._latest_snapshot = None
            self._proc_timestamps.clear()
        self._head_pose.reset()
        self._eye_tracker.reset()
        self._gaze_backend.reset()
        self._stabilizer.reset()
        self._stop_event.clear()

        self._camera.start()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="EYE68-TrackingWorker",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        self._camera.stop(timeout=timeout)
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    def get_latest_snapshot(self) -> TrackingSnapshot | None:
        with self._lock:
            return self._latest_snapshot

    def tick_fade(self, now_ts: float | None = None) -> StabilizedGaze:
        ts = time.perf_counter() if now_ts is None else now_ts
        with self._lock:
            return self._stabilizer.tick_fade(ts)

    def _processing_fps(self) -> float:
        if len(self._proc_timestamps) < 2:
            return 0.0
        span = self._proc_timestamps[-1] - self._proc_timestamps[0]
        if span <= 1e-6 or (time.perf_counter() - self._proc_timestamps[-1]) > 1.5:
            return 0.0
        return (len(self._proc_timestamps) - 1) / span

    def _map_to_screen_px(
        self,
        features: GazeFeatures,
        profile: CalibrationProfile | None,
        screen: ScreenInfo,
    ) -> tuple[float, float]:
        if profile is not None and profile.backend_name == features.backend_name:
            return profile.model.predict_physical(features.feature_vector, screen)
        # Uncalibrated preview fallback: map approximate [-1, 1] gaze around screen center.
        u = 0.5 + features.raw_gaze_x * 0.48
        v = 0.5 + features.raw_gaze_y * 0.48
        return screen.norm_to_physical(u, v)

    def _run_loop(self) -> None:
        face_tracker: FaceTracker | None = None
        try:
            face_tracker = FaceTracker(self.settings.tracking)
        except Exception as exc:
            logger.exception("Failed initializing FaceTracker")
            with self._lock:
                self._error_message = str(exc)
            self._camera.stop()
            return

        last_frame_id = 0
        try:
            while not self._stop_event.is_set():
                frame = self._camera.wait_for_next_frame(last_frame_id, timeout=0.15)
                if frame is None:
                    # Periodically update tracking-loss fade even if camera stalls.
                    now = time.perf_counter()
                    with self._lock:
                        if self._latest_snapshot is not None:
                            stab = self._stabilizer.tick_fade(now)
                            prev = self._latest_snapshot
                            self._latest_snapshot = TrackingSnapshot(
                                frame_id=prev.frame_id,
                                timestamp_sec=now,
                                frame_bgr=None,
                                face=None,
                                head_pose=None,
                                eyes=None,
                                features=None,
                                raw_px=None,
                                stabilized=stab,
                                camera_fps=self._camera.camera_fps,
                                processing_fps=self._processing_fps(),
                                inference_ms=0.0,
                                latency_ms=0.0,
                                is_calibrated=self._profile is not None,
                                status_text=self._camera.status_message,
                            )
                    continue

                last_frame_id = frame.frame_id
                face = face_tracker.detect(frame.image_bgr, frame.timestamp)

                with self._lock:
                    profile = self._profile
                    screen = self.screen

                head_pose: HeadPose | None = None
                eyes: BinocularEyeResult | None = None
                features: GazeFeatures | None = None
                raw_px: tuple[float, float] | None = None
                inference_ms = face.inference_ms if face is not None else 0.0
                status_text = "Tracking"

                if face is not None:
                    head_pose = self._head_pose.estimate(face)
                    eyes = self._eye_tracker.update(face, head_pose)
                    if eyes is not None:
                        features = self._gaze_backend.estimate(face, head_pose, eyes)
                        nn_ms = float(features.details.get("nn_ms", 0.0))
                        inference_ms += nn_ms
                        if features.is_blinking:
                            status_text = "Blink (frozen)"
                        elif features.is_occluded:
                            status_text = "Eye occluded"
                        elif features.is_valid:
                            raw_px = self._map_to_screen_px(features, profile, screen)
                            if profile is not None and profile.backend_name == features.backend_name:
                                status_text = "Tracking"
                            else:
                                status_text = "Uncalibrated preview"
                        else:
                            status_text = "Low confidence"
                    else:
                        status_text = "Iris unavailable"
                else:
                    status_text = "No face detected"

                now_done = time.perf_counter()
                with self._lock:
                    if profile is not self._profile or screen != self.screen:
                        continue
                    if features is not None and features.is_valid and raw_px is not None:
                        stab = self._stabilizer.update(
                            raw_x=raw_px[0],
                            raw_y=raw_px[1],
                            confidence=features.confidence,
                            timestamp=now_done,
                            is_blinking=False,
                            is_valid=True,
                        )
                    elif features is not None and features.is_blinking:
                        stab = self._stabilizer.update(
                            raw_x=None,
                            raw_y=None,
                            confidence=0.0,
                            timestamp=now_done,
                            is_blinking=True,
                            is_valid=False,
                        )
                    else:
                        stab = self._stabilizer.update(
                            raw_x=None,
                            raw_y=None,
                            confidence=0.0,
                            timestamp=now_done,
                            is_blinking=False,
                            is_valid=False,
                        )

                    self._proc_timestamps.append(now_done)
                    proc_fps = self._processing_fps()
                    latency_ms = max(0.0, (now_done - frame.timestamp) * 1000.0)

                    self._latest_snapshot = TrackingSnapshot(
                        frame_id=frame.frame_id,
                        timestamp_sec=frame.timestamp,
                        frame_bgr=frame.image_bgr,
                        face=face,
                        head_pose=head_pose,
                        eyes=eyes,
                        features=features,
                        raw_px=raw_px,
                        stabilized=stab,
                        camera_fps=self._camera.camera_fps,
                        processing_fps=proc_fps,
                        inference_ms=inference_ms,
                        latency_ms=latency_ms,
                        is_calibrated=profile is not None,
                        status_text=status_text,
                    )
        except Exception as exc:
            logger.exception("Unhandled error in TrackingPipeline worker")
            with self._lock:
                self._error_message = str(exc)
        finally:
            if face_tracker is not None:
                face_tracker.close()
