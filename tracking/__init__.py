"""EYE68 tracking modules: face landmarks, head pose, iris extraction, and gaze backends."""

from tracking.eye_tracker import BinocularEyeResult, EyeMetrics, EyeTracker
from tracking.face_tracker import FaceDetection, FaceTracker
from tracking.gaze_estimator import (
    HYBRID_NN_FEATURE_NAMES,
    IRIS_FEATURE_NAMES,
    GazeBackend,
    GazeFeatures,
    IrisLandmarkGazeBackend,
    MobileOneGazeHybridBackend,
    available_gaze_backends,
    create_gaze_backend,
    register_gaze_backend,
    resolve_backend_name,
)
from tracking.head_pose import HeadPose, HeadPoseEstimator

__all__ = [
    "BinocularEyeResult",
    "EyeMetrics",
    "EyeTracker",
    "FaceDetection",
    "FaceTracker",
    "GazeBackend",
    "GazeFeatures",
    "HYBRID_NN_FEATURE_NAMES",
    "HeadPose",
    "HeadPoseEstimator",
    "IRIS_FEATURE_NAMES",
    "IrisLandmarkGazeBackend",
    "MobileOneGazeHybridBackend",
    "available_gaze_backends",
    "create_gaze_backend",
    "register_gaze_backend",
    "resolve_backend_name",
]
