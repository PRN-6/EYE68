"""Dedicated webcam capture thread with auto-detection, reconnect, and zero frame queueing.

Only the newest captured frame is retained in a single-slot mailbox so downstream
inference always operates on the freshest image with minimal latency.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Callable

import cv2
import numpy as np

from config.settings import CameraSettings

logger = logging.getLogger(__name__)


class CameraState(str, Enum):
    STOPPED = "stopped"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    ERROR = "error"


@dataclass(frozen=True)
class CameraDevice:
    index: int
    name: str
    backend_name: str
    width: int
    height: int
    fps: float


@dataclass(frozen=True)
class CapturedFrame:
    frame_id: int
    image_bgr: np.ndarray
    timestamp: float  # time.perf_counter()
    width: int
    height: int


def _backend_candidates(preferred: str) -> list[tuple[str, int]]:
    pref = (preferred or "auto").lower()
    if sys.platform == "win32":
        mapping = {
            "msmf": [("msmf", cv2.CAP_MSMF)],
            "dshow": [("dshow", cv2.CAP_DSHOW)],
            "default": [("default", cv2.CAP_ANY)],
            # Empirically MSMF delivers full 30 FPS on modern Windows laptops where DSHOW often halves FPS.
            "auto": [("msmf", cv2.CAP_MSMF), ("dshow", cv2.CAP_DSHOW), ("default", cv2.CAP_ANY)],
        }
        return mapping.get(pref, mapping["auto"])
    return [("default", cv2.CAP_ANY)]


def _windows_camera_names() -> list[str]:
    """Query friendly camera names on Windows via WMI/PowerShell without extra deps."""
    if sys.platform != "win32":
        return []
    try:
        import subprocess

        cmd = [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Get-CimInstance Win32_PnPEntity | Where-Object { $_.PNPClass -in @('Camera','Image') } | Select-Object -ExpandProperty Name",
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=3.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            return [line.strip() for line in result.stdout.splitlines() if line.strip()]
    except Exception:
        pass
    return []


def detect_cameras(max_indices: int = 5, backend: str = "auto") -> list[CameraDevice]:
    """Probe available webcam indices and return working devices."""
    devices: list[CameraDevice] = []
    friendly_names = _windows_camera_names()
    backends = _backend_candidates(backend)

    for idx in range(max(1, max_indices)):
        found: CameraDevice | None = None
        for bname, bflag in backends:
            cap = None
            try:
                cap = cv2.VideoCapture(idx, bflag)
                if not cap.isOpened():
                    continue
                ok, frame = cap.read()
                if not ok or frame is None or frame.size == 0:
                    continue
                h, w = frame.shape[:2]
                fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
                if fps <= 0.0:
                    fps = 30.0
                name = friendly_names[idx] if idx < len(friendly_names) else f"Camera {idx}"
                found = CameraDevice(
                    index=idx,
                    name=name,
                    backend_name=bname,
                    width=int(w),
                    height=int(h),
                    fps=fps,
                )
                break
            except Exception as exc:
                logger.debug("Camera probe failed for index=%d backend=%s: %s", idx, bname, exc)
            finally:
                if cap is not None:
                    cap.release()
        if found is not None:
            devices.append(found)
    return devices


def _open_configured_capture(
    index: int,
    settings: CameraSettings,
) -> tuple[cv2.VideoCapture | None, str]:
    """Open a camera using the fastest working backend and requested resolution/FPS."""
    res_candidates: list[tuple[int, int]] = [
        (int(settings.preferred_width), int(settings.preferred_height)),
    ]
    for fallback in [(1280, 720), (640, 480)]:
        if fallback not in res_candidates:
            res_candidates.append(fallback)

    for bname, bflag in _backend_candidates(settings.backend):
        cap: cv2.VideoCapture | None = None
        try:
            cap = cv2.VideoCapture(index, bflag)
            if not cap.isOpened():
                cap.release()
                continue

            # Try MJPG first for higher frame rates over USB/UVC, then let driver choose.
            for fourcc in ("MJPG", None):
                if fourcc is not None:
                    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
                for w, h in res_candidates:
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
                    cap.set(cv2.CAP_PROP_FPS, float(settings.preferred_fps))
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                    ok, frame = cap.read()
                    if ok and frame is not None and frame.size > 0:
                        aw, ah = frame.shape[1], frame.shape[0]
                        logger.info(
                            "Opened camera %d via %s (%s) at %dx%d (req %dx%d@%d)",
                            index,
                            bname,
                            fourcc or "default",
                            aw,
                            ah,
                            w,
                            h,
                            settings.preferred_fps,
                        )
                        return cap, bname
            cap.release()
        except Exception as exc:
            logger.warning("Failed opening camera %d via %s: %s", index, bname, exc)
            if cap is not None:
                cap.release()
    return None, ""


class CameraCapture:
    """Dedicated capture thread exposing only the latest available webcam frame."""

    def __init__(
        self,
        settings: CameraSettings,
        on_state_change: Callable[[CameraState, str], None] | None = None,
    ) -> None:
        self.settings = settings
        self._on_state_change = on_state_change
        self._lock = threading.Lock()
        self._new_frame_cond = threading.Condition(self._lock)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._latest_frame: CapturedFrame | None = None
        self._frame_id: int = 0
        self._dropped_count: int = 0
        self._read_timestamps: deque[float] = deque(maxlen=90)
        self._state: CameraState = CameraState.STOPPED
        self._status_message: str = "Stopped"
        self._active_index: int | None = None
        self._active_backend: str = ""
        self._active_size: tuple[int, int] = (0, 0)
        self._last_consumed_id: int = 0

    @property
    def state(self) -> CameraState:
        with self._lock:
            return self._state

    @property
    def status_message(self) -> str:
        with self._lock:
            return self._status_message

    @property
    def active_device_info(self) -> str:
        with self._lock:
            if self._active_index is None:
                return "No camera"
            w, h = self._active_size
            return f"Camera {self._active_index} ({self._active_backend.upper()}, {w}x{h})"

    @property
    def camera_fps(self) -> float:
        with self._lock:
            if len(self._read_timestamps) < 2:
                return 0.0
            span = self._read_timestamps[-1] - self._read_timestamps[0]
            if span <= 1e-6:
                return 0.0
            # Guard against stale FPS after camera disconnects.
            if (time.perf_counter() - self._read_timestamps[-1]) > 1.5:
                return 0.0
            return (len(self._read_timestamps) - 1) / span

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _set_state(self, state: CameraState, message: str) -> None:
        with self._lock:
            self._state = state
            self._status_message = message
        if self._on_state_change is not None:
            try:
                self._on_state_change(state, message)
            except Exception:
                logger.exception("on_state_change callback failed")

    def start(self, device_index: int | None = None) -> None:
        if device_index is not None:
            self.settings.device_index = device_index
        if self.is_running:
            return
        self._stop_event.clear()
        with self._lock:
            self._latest_frame = None
            self._read_timestamps.clear()
            self._dropped_count = 0
        self._thread = threading.Thread(
            target=self._run_loop,
            name="EYE68-CameraCapture",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        with self._new_frame_cond:
            self._new_frame_cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        self._set_state(CameraState.STOPPED, "Stopped")

    def switch_camera(self, device_index: int | None) -> None:
        was_running = self.is_running
        self.stop()
        self.settings.device_index = device_index
        if was_running:
            self.start(device_index)

    def get_latest_frame(self, copy: bool = False) -> CapturedFrame | None:
        """Return the newest captured frame without blocking."""
        with self._lock:
            f = self._latest_frame
            if f is None:
                return None
            if copy:
                return CapturedFrame(
                    frame_id=f.frame_id,
                    image_bgr=f.image_bgr.copy(),
                    timestamp=f.timestamp,
                    width=f.width,
                    height=f.height,
                )
            return f

    def wait_for_next_frame(
        self,
        last_frame_id: int,
        timeout: float = 0.25,
    ) -> CapturedFrame | None:
        """Block until a frame newer than ``last_frame_id`` arrives or timeout expires."""
        deadline = time.perf_counter() + max(0.01, timeout)
        with self._new_frame_cond:
            while not self._stop_event.is_set():
                if self._latest_frame is not None and self._latest_frame.frame_id > last_frame_id:
                    self._last_consumed_id = self._latest_frame.frame_id
                    return self._latest_frame
                remaining = deadline - time.perf_counter()
                if remaining <= 0.0:
                    return None
                self._new_frame_cond.wait(timeout=remaining)
        return None

    def _acquire_capture(self) -> tuple[cv2.VideoCapture, str, int] | None:
        if self.settings.device_index is not None:
            idx = int(self.settings.device_index)
            cap, backend_name = _open_configured_capture(idx, self.settings)
            if cap is not None:
                return cap, backend_name, idx
            return None
        for idx in range(max(1, int(self.settings.probe_max_indices))):
            cap, backend_name = _open_configured_capture(idx, self.settings)
            if cap is not None:
                return cap, backend_name, idx
        return None

    def _run_loop(self) -> None:
        cap: cv2.VideoCapture | None = None
        consecutive_failures = 0
        reconnect_attempt = 0

        try:
            while not self._stop_event.is_set():
                if cap is None or not cap.isOpened():
                    state = CameraState.CONNECTING if reconnect_attempt == 0 else CameraState.RECONNECTING
                    self._set_state(state, f"{state.value.capitalize()} webcam...")
                    acquired = self._acquire_capture()
                    if acquired is None:
                        reconnect_attempt += 1
                        msg = (
                            f"Could not open camera {self.settings.device_index}. Retrying ({reconnect_attempt})..."
                            if self.settings.device_index is not None
                            else "No webcam detected. Retrying..."
                        )
                        self._set_state(CameraState.RECONNECTING if self.settings.device_index is not None else CameraState.ERROR, msg)
                        self._stop_event.wait(self.settings.reconnect_interval_sec)
                        continue
                    cap, backend_name, idx = acquired
                    consecutive_failures = 0
                    reconnect_attempt = 0
                    with self._lock:
                        self._active_index = idx
                        self._active_backend = backend_name
                        self._read_timestamps.clear()
                    self._set_state(CameraState.CONNECTED, f"Connected: camera {idx} ({backend_name.upper()})")

                ok, frame = cap.read()
                now = time.perf_counter()
                if not ok or frame is None or frame.size == 0:
                    consecutive_failures += 1
                    if consecutive_failures >= max(1, int(self.settings.max_consecutive_failures)):
                        logger.warning("Camera disconnected after %d failed reads", consecutive_failures)
                        cap.release()
                        cap = None
                        self._set_state(CameraState.RECONNECTING, "Camera disconnected. Reconnecting...")
                        self._stop_event.wait(self.settings.reconnect_interval_sec)
                    else:
                        time.sleep(0.01)
                    continue

                consecutive_failures = 0
                h, w = frame.shape[:2]
                with self._new_frame_cond:
                    if self._frame_id > self._last_consumed_id:
                        self._dropped_count += 1
                    self._frame_id += 1
                    self._active_size = (int(w), int(h))
                    self._latest_frame = CapturedFrame(
                        frame_id=self._frame_id,
                        image_bgr=frame,
                        timestamp=now,
                        width=int(w),
                        height=int(h),
                    )
                    self._read_timestamps.append(now)
                    self._new_frame_cond.notify_all()
        except Exception as exc:
            logger.exception("Unhandled error in camera capture loop")
            self._set_state(CameraState.ERROR, f"Camera error: {exc}")
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
