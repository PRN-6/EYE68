"""EYE68 Phase 1 performance & latency benchmarking utility.

Measures real, reproducible metrics on the host machine:
- Webcam capture FPS and frame resolution (live MSMF/DSHOW probe)
- MediaPipe Face Landmarker inference latency (mean, median, p95 ms)
- End-to-end processing FPS and capture-to-output latency (ms)
- Regression training & per-frame prediction latency
- One Euro Filter throughput
- Process CPU% and RAM (RSS MB)

Usage:
    python benchmark.py
    python benchmark.py --seconds 6 --no-camera
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import psutil

from calibration.regression import compare_and_train_models
from camera.capture import CameraCapture
from config.settings import AppSettings, FilterSettings, ScreenInfo
from filters.one_euro import GazeStabilizer
from tracking.eye_tracker import EyeTracker
from tracking.face_tracker import FaceTracker
from tracking.gaze_estimator import IRIS_FEATURE_NAMES, IrisLandmarkGazeBackend
from tracking.head_pose import HeadPoseEstimator


def _bench_free_gaze() -> dict[str, float]:
    """Seeded 30 Hz fixation noise and step response, independent of camera accuracy."""
    rng = np.random.default_rng(68)
    targets = [[400, 700], [1500, 250], [1100, 660], [810, 400], [100, 100], [1540, 830]]
    truth = np.repeat(targets, 90, axis=0)
    inputs = truth + rng.normal(0, 40, truth.shape)
    settings = FilterSettings(open_hand_move_enabled=False, fixation_lock_enabled=False)
    stab = GazeStabilizer(settings, ScreenInfo.from_physical(1920, 1080))
    outputs = [stab.update(x, y, 0.85, i / 30) for i, (x, y) in enumerate(inputs)]
    predicted = np.array([(o.x, o.y) for o in outputs])
    errors = np.linalg.norm(predicted - truth, axis=1).reshape(-1, 90)
    raw = np.linalg.norm(inputs - truth, axis=1).reshape(-1, 90)
    return {
        "raw_stationary_rms_px": round(float(np.mean(raw[:, 30:] ** 2) ** 0.5), 2),
        "filtered_stationary_rms_px": round(float(np.mean(errors[:, 30:] ** 2) ** 0.5), 2),
        "mean_error_100ms_after_jump_px": round(float(errors[1:, 3].mean()), 2),
    }


def _bench_regression_and_filter(screen: ScreenInfo) -> dict[str, Any]:
    rng = np.random.default_rng(68)
    xs = np.linspace(0.06, 0.94, 4)
    ys = np.linspace(0.06, 0.94, 4)
    feats, targets, tids = [], [], []
    tid = 0
    for ty in ys:
        for tx in xs:
            for _ in range(24):
                yaw = rng.normal(0.0, 0.06)
                pitch = rng.normal(0.0, 0.05)
                u = (tx - 0.5) * 0.22 - yaw * 0.25 + rng.normal(0.0, 0.004)
                v = (ty - 0.5) * 0.16 + pitch * 0.25 + 0.04 * (u ** 2) + rng.normal(0.0, 0.004)
                bs_x = (tx - 0.5) * 0.7 + rng.normal(0.0, 0.02)
                bs_y = (ty - 0.5) * 0.7 + rng.normal(0.0, 0.02)
                feats.append([u, v, v, u, v, bs_x, bs_y, max(0.0, -bs_y), max(0.0, bs_y), yaw, pitch, 0.0, 0.0, 0.0, 0.0])
                targets.append([tx, ty])
                tids.append(tid)
            tid += 1
    X = np.asarray(feats, dtype=np.float64)
    y = np.asarray(targets, dtype=np.float64)
    t_ids = np.asarray(tids, dtype=np.int64)

    t0 = time.perf_counter()
    comp = compare_and_train_models(X, y, t_ids, IRIS_FEATURE_NAMES, screen)
    train_ms = (time.perf_counter() - t0) * 1000.0

    model = comp.winner_model
    sample = X[0]
    n_pred = 2000
    t0 = time.perf_counter()
    for _ in range(n_pred):
        model.predict_physical(sample, screen)
    pred_us = ((time.perf_counter() - t0) / n_pred) * 1e6

    settings = AppSettings()
    stab = GazeStabilizer(settings.filter, screen)
    n_flt = 5000
    t0 = time.perf_counter()
    ts = 0.0
    for i in range(n_flt):
        ts += 1.0 / 30.0
        stab.update(960.0 + (i % 5), 540.0 - (i % 3), 0.9, ts)
    flt_us = ((time.perf_counter() - t0) / n_flt) * 1e6

    return {
        "train_16pt_ms": round(train_ms, 2),
        "predict_single_us": round(pred_us, 2),
        "filter_update_us": round(flt_us, 2),
        "synthetic_winner": comp.winner_name,
        "synthetic_cv_mean_px": round(comp.winner_metrics.cv_mean_px, 2),
    }


def _bench_camera_resolution(
    settings: AppSettings,
    width: int,
    height: int,
    seconds: float,
    screen: ScreenInfo,
) -> dict[str, Any]:
    proc = psutil.Process(os.getpid())
    proc.cpu_percent(interval=None)
    rss_before = proc.memory_info().rss / (1024 * 1024)

    settings.camera.preferred_width = width
    settings.camera.preferred_height = height
    cap = CameraCapture(settings.camera)
    tracker = FaceTracker(settings.tracking)
    pose_est = HeadPoseEstimator()
    eye_tr = EyeTracker(settings.tracking)
    backend = IrisLandmarkGazeBackend(settings.tracking)
    stab = GazeStabilizer(settings.filter, screen)

    inf_times: list[float] = []
    latencies: list[float] = []
    proc_frames = 0
    face_frames = 0
    actual_size = (0, 0)

    try:
        cap.start()
        # Wait briefly for first frame.
        warmup_end = time.perf_counter() + 4.0
        first = None
        while time.perf_counter() < warmup_end:
            first = cap.get_latest_frame()
            if first is not None:
                break
            time.sleep(0.05)
        if first is None:
            return {"resolution": f"{width}x{height}", "error": "No webcam frame received"}

        actual_size = (first.width, first.height)
        last_id = first.frame_id
        # Run 3 warmup inferences so delegate/JIT buffers settle.
        for _ in range(3):
            f = cap.wait_for_next_frame(last_id, timeout=0.5)
            if f is not None:
                last_id = f.frame_id
                tracker.detect(f.image_bgr, f.timestamp)

        proc.cpu_percent(interval=None)
        t_start = time.perf_counter()
        t_end = t_start + max(1.0, seconds)
        while time.perf_counter() < t_end:
            frame = cap.wait_for_next_frame(last_id, timeout=0.25)
            if frame is None:
                continue
            last_id = frame.frame_id
            face = tracker.detect(frame.image_bgr, frame.timestamp)
            if face is not None:
                face_frames += 1
                hp = pose_est.estimate(face)
                eyes = eye_tr.update(face, hp)
                if eyes is not None:
                    gf = backend.estimate(face, hp, eyes)
                    u = 0.5 + gf.raw_gaze_x * 0.48
                    v = 0.5 + gf.raw_gaze_y * 0.48
                    px, py = screen.norm_to_physical(u, v)
                    stab.update(px, py, gf.confidence, time.perf_counter(), gf.is_blinking, gf.is_valid)
                inf_ms = face.inference_ms
            else:
                inf_ms = (time.perf_counter() - frame.timestamp) * 1000.0
            done = time.perf_counter()
            inf_times.append(inf_ms)
            latencies.append((done - frame.timestamp) * 1000.0)
            proc_frames += 1

        elapsed = max(1e-6, time.perf_counter() - t_start)
        cam_fps = cap.camera_fps
        cpu_pct = proc.cpu_percent(interval=None) / max(1, psutil.cpu_count(logical=True) or 1)
        rss_after = proc.memory_info().rss / (1024 * 1024)
    finally:
        cap.stop()
        tracker.close()

    inf_arr = np.asarray(inf_times, dtype=np.float64) if inf_times else np.array([0.0])
    lat_arr = np.asarray(latencies, dtype=np.float64) if latencies else np.array([0.0])

    return {
        "requested": f"{width}x{height}",
        "actual": f"{actual_size[0]}x{actual_size[1]}",
        "device_info": cap.active_device_info,
        "duration_s": round(elapsed, 2),
        "frames_processed": proc_frames,
        "face_detected_frames": face_frames,
        "camera_fps": round(cam_fps, 2),
        "processing_fps": round(proc_frames / elapsed, 2),
        "inference_mean_ms": round(float(np.mean(inf_arr)), 2),
        "inference_median_ms": round(float(np.median(inf_arr)), 2),
        "inference_p95_ms": round(float(np.percentile(inf_arr, 95)), 2),
        "latency_mean_ms": round(float(np.mean(lat_arr)), 2),
        "latency_p95_ms": round(float(np.percentile(lat_arr, 95)), 2),
        "cpu_percent_total_norm": round(cpu_pct, 1),
        "ram_rss_mb": round(rss_after, 1),
        "ram_delta_mb": round(rss_after - rss_before, 1),
    }


def _bench_synthetic_inference(settings: AppSettings, width: int, height: int, n_frames: int = 30) -> dict[str, Any]:
    tracker = FaceTracker(settings.tracking)
    frame = np.full((height, width, 3), 120, dtype=np.uint8)
    times: list[float] = []
    ts = 1.0
    try:
        for _ in range(3):
            tracker.detect(frame, ts)
            ts += 1.0 / 30.0
        for _ in range(n_frames):
            t0 = time.perf_counter()
            tracker.detect(frame, ts)
            times.append((time.perf_counter() - t0) * 1000.0)
            ts += 1.0 / 30.0
    finally:
        tracker.close()
    arr = np.asarray(times, dtype=np.float64)
    return {
        "resolution": f"{width}x{height} (synthetic blank)",
        "mean_ms": round(float(np.mean(arr)), 2),
        "median_ms": round(float(np.median(arr)), 2),
        "p95_ms": round(float(np.percentile(arr, 95)), 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark EYE68 Phase 1 performance.")
    parser.add_argument("--seconds", type=float, default=5.0, help="Seconds per live camera resolution test.")
    parser.add_argument("--no-camera", action="store_true", help="Skip live webcam capture tests.")
    parser.add_argument("--out", type=str, default="", help="Optional output JSON path.")
    args = parser.parse_args()

    settings = AppSettings.load()
    settings.ensure_dirs()
    screen = ScreenInfo.from_physical(1920, 1080, device_pixel_ratio=1.25)

    report: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_logical": psutil.cpu_count(logical=True),
        "cpu_physical": psutil.cpu_count(logical=False),
        "ram_total_gb": round(psutil.virtual_memory().total / (1024 ** 3), 1),
        "microbenchmarks": _bench_regression_and_filter(screen),
        "synthetic_free_gaze": _bench_free_gaze(),
        "live_camera": [],
        "synthetic": [],
    }

    if not settings.tracking.resolved_model_path().is_file():
        print(f"ERROR: Model missing at {settings.tracking.resolved_model_path()}")
        return 1

    if not args.no_camera:
        for w, h in ((640, 480), (1280, 720)):
            res = _bench_camera_resolution(settings, w, h, args.seconds, screen)
            report["live_camera"].append(res)
            print(json.dumps(res))
    else:
        for w, h in ((640, 480), (1280, 720)):
            res = _bench_synthetic_inference(settings, w, h)
            report["synthetic"].append(res)
            print(json.dumps(res))

    print("\nMicrobenchmarks:", json.dumps(report["microbenchmarks"], indent=2))

    out_path = Path(args.out) if args.out else (
        settings.reports_dir / f"benchmark_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved benchmark report to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
