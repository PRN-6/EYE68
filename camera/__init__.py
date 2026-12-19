"""Threaded webcam capture with latest-frame mailbox semantics."""

from camera.capture import CameraCapture, CameraDevice, CameraState, CapturedFrame, detect_cameras

__all__ = ["CameraCapture", "CameraDevice", "CameraState", "CapturedFrame", "detect_cameras"]
