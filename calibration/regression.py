"""Personalized gaze-to-screen regression training, comparison, drift correction, and JSON I/O.

Compares complementary linear, polynomial, and RBF kernel models using BOTH:
1. Stratified held-out validation samples (per-target train/val split).
2. Target-grouped cross-validation (Leave-One-Target-Out / GroupKFold), which
   measures true generalization to unseen screen locations without frame leakage.

Models compared:
- ``polynomial_deg2``: Degree-2 Polynomial OLS on core gaze (nn_gx/nn_gy or u_iris/v_corner).
- ``ridge_gaze_only``: Ridge regression on eye/neural/blendshape features (NO head pose).
- ``ridge_linear``: Ridge regression on gaze + blendshapes + head pose.
- ``poly_ridge_pose``: Degree-2 polynomial core gaze + pose + interactions -> Ridge.
- ``rbf_kernel_ridge``: RBF KernelRidge on gaze + blendshapes + head pose (captures nonlinear corners).

All fitted models serialize strictly to plain JSON (no pickle) and include optional
fast drift bias/scale parameters for 1-point or 4-point recalibration without refitting.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.kernel_ridge import KernelRidge
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.model_selection import GroupKFold, LeaveOneGroupOut
from sklearn.preprocessing import PolynomialFeatures

from config.settings import ScreenInfo

_ALPHA_GRID = (0.05, 0.15, 0.5, 1.0, 2.5, 5.0, 10.0, 25.0, 50.0, 100.0)
_RBF_ALPHA_GRID = (0.05, 0.2, 0.8)
_RBF_GAMMA_GRID = (0.03, 0.08, 0.20)


@dataclass(frozen=True)
class ModelMetrics:
    model_name: str
    display_name: str
    best_alpha: float | None
    val_mean_px: float
    val_median_px: float
    val_p95_px: float
    val_rmse_px: float
    cv_mean_px: float
    cv_median_px: float
    cv_p95_px: float
    cv_rmse_px: float
    train_mean_px: float
    best_gamma: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "display_name": self.display_name,
            "best_alpha": self.best_alpha,
            "best_gamma": self.best_gamma,
            "val_mean_px": round(self.val_mean_px, 2),
            "val_median_px": round(self.val_median_px, 2),
            "val_p95_px": round(self.val_p95_px, 2),
            "val_rmse_px": round(self.val_rmse_px, 2),
            "cv_mean_px": round(self.cv_mean_px, 2),
            "cv_median_px": round(self.cv_median_px, 2),
            "cv_p95_px": round(self.cv_p95_px, 2),
            "cv_rmse_px": round(self.cv_rmse_px, 2),
            "train_mean_px": round(self.train_mean_px, 2),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ModelMetrics":
        return cls(
            model_name=str(d["model_name"]),
            display_name=str(d.get("display_name", d["model_name"])),
            best_alpha=None if d.get("best_alpha") is None else float(d["best_alpha"]),
            best_gamma=None if d.get("best_gamma") is None else float(d["best_gamma"]),
            val_mean_px=float(d["val_mean_px"]),
            val_median_px=float(d["val_median_px"]),
            val_p95_px=float(d["val_p95_px"]),
            val_rmse_px=float(d.get("val_rmse_px", d["val_mean_px"])),
            cv_mean_px=float(d.get("cv_mean_px", d["val_mean_px"])),
            cv_median_px=float(d.get("cv_median_px", d["val_median_px"])),
            cv_p95_px=float(d.get("cv_p95_px", d["val_p95_px"])),
            cv_rmse_px=float(d.get("cv_rmse_px", d["val_rmse_px"])),
            train_mean_px=float(d.get("train_mean_px", 0.0)),
        )


def _rbf_kernel_matrix(A: np.ndarray, B: np.ndarray, gamma: float) -> np.ndarray:
    """Fast vectorized exp(-gamma * ||a - b||^2) matrix without extra deps."""
    a_sq = np.sum(A * A, axis=1, keepdims=True)
    b_sq = np.sum(B * B, axis=1, keepdims=True).T
    d2 = np.maximum(a_sq + b_sq - 2.0 * (A @ B.T), 0.0)
    return np.exp(-float(gamma) * d2)


@dataclass
class FittedGazeModel:
    """JSON-serializable, fast NumPy gaze-to-normalized-screen mapping model."""

    model_name: str
    display_name: str
    feature_names: tuple[str, ...]
    core_indices: tuple[int, ...]
    pose_indices: tuple[int, ...]
    poly_degree: int
    raw_mean: np.ndarray
    raw_scale: np.ndarray
    raw_active_mask: np.ndarray
    design_mean: np.ndarray
    design_scale: np.ndarray
    coef_x: np.ndarray
    intercept_x: float
    coef_y: np.ndarray
    intercept_y: float
    alpha: float | None = None
    include_pose_interactions: bool = False
    kernel_type: str = "linear"  # "linear" | "rbf"
    gamma: float | None = None
    x_fit: np.ndarray | None = None  # Standardized design basis rows for RBF kernel models
    # Optional fast post-calibration drift correction in normalized [0, 1]^2 screen space.
    drift_offset_x: float = 0.0
    drift_offset_y: float = 0.0
    drift_scale_x: float = 1.0
    drift_scale_y: float = 1.0

    def _standardize_raw(self, X: np.ndarray) -> np.ndarray:
        Z = (X - self.raw_mean) / self.raw_scale
        Z = Z * self.raw_active_mask
        return np.clip(Z, -8.0, 8.0)

    def _build_design(self, X: np.ndarray) -> np.ndarray:
        Z = self._standardize_raw(X)
        parts: list[np.ndarray] = []

        if self.core_indices:
            Zc = Z[:, list(self.core_indices)]
            if self.poly_degree >= 2:
                poly = PolynomialFeatures(degree=self.poly_degree, include_bias=False)
                parts.append(poly.fit_transform(Zc))
            else:
                parts.append(Zc)

        if self.pose_indices:
            Zp = Z[:, list(self.pose_indices)]
            parts.append(Zp)
            if self.include_pose_interactions and len(self.core_indices) >= 2 and Zp.shape[1] >= 2:
                inter = np.column_stack(
                    [
                        Z[:, self.core_indices[0]] * Zp[:, 0],
                        Z[:, self.core_indices[1]] * Zp[:, 1],
                    ]
                )
                parts.append(inter)

        D = np.hstack(parts) if len(parts) > 1 else parts[0]
        return (D - self.design_mean) / self.design_scale

    def predict_raw_norm_batch(self, X: np.ndarray) -> np.ndarray:
        """Predict base normalized screen coordinates BEFORE drift correction."""
        X_arr = np.atleast_2d(np.asarray(X, dtype=np.float64))
        D = self._build_design(X_arr)
        if self.kernel_type == "rbf" and self.x_fit is not None and self.gamma is not None:
            K = _rbf_kernel_matrix(D, self.x_fit, self.gamma)
            ux = K @ self.coef_x + self.intercept_x
            uy = K @ self.coef_y + self.intercept_y
        else:
            ux = D @ self.coef_x + self.intercept_x
            uy = D @ self.coef_y + self.intercept_y
        return np.column_stack([ux, uy])

    def predict_norm_batch(self, X: np.ndarray) -> np.ndarray:
        """Predict normalized screen coordinates (N, 2) with drift correction applied."""
        base = self.predict_raw_norm_batch(X)
        ux = (base[:, 0] - 0.5) * self.drift_scale_x + 0.5 + self.drift_offset_x
        uy = (base[:, 1] - 0.5) * self.drift_scale_y + 0.5 + self.drift_offset_y
        return np.column_stack([ux, uy])

    def predict_norm(self, feature_vector: np.ndarray) -> tuple[float, float]:
        pred = self.predict_norm_batch(feature_vector.reshape(1, -1))
        return float(pred[0, 0]), float(pred[0, 1])

    def predict_physical(self, feature_vector: np.ndarray, screen: ScreenInfo) -> tuple[float, float]:
        u, v = self.predict_norm(feature_vector)
        return screen.norm_to_physical(u, v)

    def apply_drift_correction(self, base_pred_norm: np.ndarray, true_norm: np.ndarray) -> tuple[float, float]:
        """Update fast drift offset (and gentle linear scale when >= 4 spread targets are given).

        Returns ``(before_mean_norm_err, after_mean_norm_err)``.
        """
        pred = np.asarray(base_pred_norm, dtype=np.float64)
        true = np.asarray(true_norm, dtype=np.float64)
        if pred.shape != true.shape or pred.shape[0] == 0:
            raise ValueError("Expected non-empty matching (N, 2) arrays for drift correction.")

        before_err = float(np.mean(np.hypot(pred[:, 0] - true[:, 0], pred[:, 1] - true[:, 1])))
        # Pure robust bias offset when only 1 target or narrow spread.
        dx_med = float(np.median(true[:, 0] - pred[:, 0]))
        dy_med = float(np.median(true[:, 1] - pred[:, 1]))
        off_x = float(np.clip(dx_med, -0.35, 0.35))
        off_y = float(np.clip(dy_med, -0.35, 0.35))
        scale_x, scale_y = 1.0, 1.0

        # When >= 4 distinct spread targets exist, fit regularized 1D gain + offset per axis.
        if pred.shape[0] >= 4 and np.std(pred[:, 0]) > 0.10 and np.std(pred[:, 1]) > 0.10:
            px_c = pred[:, 0] - 0.5
            py_c = pred[:, 1] - 0.5
            tx_c = true[:, 0] - 0.5
            ty_c = true[:, 1] - 0.5
            # Shrink slope strongly toward 1.0 to avoid blowing up from 4 noisy points.
            lam = 0.08
            sx = float((np.dot(px_c, tx_c - np.mean(tx_c)) + lam * 1.0) / (np.dot(px_c, px_c) + lam))
            sy = float((np.dot(py_c, ty_c - np.mean(ty_c)) + lam * 1.0) / (np.dot(py_c, py_c) + lam))
            sx = float(np.clip(sx, 0.72, 1.45))
            sy = float(np.clip(sy, 0.72, 1.45))
            ox = float(np.clip(np.median(tx_c - sx * px_c), -0.35, 0.35))
            oy = float(np.clip(np.median(ty_c - sy * py_c), -0.35, 0.35))
            cand_x = px_c * sx + 0.5 + ox
            cand_y = py_c * sy + 0.5 + oy
            err_affine = float(np.mean(np.hypot(cand_x - true[:, 0], cand_y - true[:, 1])))
            err_bias = float(np.mean(np.hypot((pred[:, 0] + off_x) - true[:, 0], (pred[:, 1] + off_y) - true[:, 1])))
            if err_affine + 0.008 < err_bias:
                scale_x, scale_y, off_x, off_y = sx, sy, ox, oy

        self.drift_offset_x = off_x
        self.drift_offset_y = off_y
        self.drift_scale_x = scale_x
        self.drift_scale_y = scale_y

        after_x = (pred[:, 0] - 0.5) * scale_x + 0.5 + off_x
        after_y = (pred[:, 1] - 0.5) * scale_y + 0.5 + off_y
        after_err = float(np.mean(np.hypot(after_x - true[:, 0], after_y - true[:, 1])))
        return before_err, after_err

    def reset_drift(self) -> None:
        self.drift_offset_x = 0.0
        self.drift_offset_y = 0.0
        self.drift_scale_x = 1.0
        self.drift_scale_y = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "display_name": self.display_name,
            "feature_names": list(self.feature_names),
            "core_indices": list(self.core_indices),
            "pose_indices": list(self.pose_indices),
            "poly_degree": int(self.poly_degree),
            "include_pose_interactions": bool(self.include_pose_interactions),
            "alpha": self.alpha,
            "kernel_type": self.kernel_type,
            "gamma": self.gamma,
            "x_fit": None if self.x_fit is None else self.x_fit.tolist(),
            "raw_mean": self.raw_mean.tolist(),
            "raw_scale": self.raw_scale.tolist(),
            "raw_active_mask": self.raw_active_mask.tolist(),
            "design_mean": self.design_mean.tolist(),
            "design_scale": self.design_scale.tolist(),
            "coef_x": self.coef_x.tolist(),
            "intercept_x": float(self.intercept_x),
            "coef_y": self.coef_y.tolist(),
            "intercept_y": float(self.intercept_y),
            "drift_offset_x": float(self.drift_offset_x),
            "drift_offset_y": float(self.drift_offset_y),
            "drift_scale_x": float(self.drift_scale_x),
            "drift_scale_y": float(self.drift_scale_y),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FittedGazeModel":
        xf = data.get("x_fit")
        return cls(
            model_name=str(data["model_name"]),
            display_name=str(data.get("display_name", data["model_name"])),
            feature_names=tuple(str(n) for n in data["feature_names"]),
            core_indices=tuple(int(i) for i in data["core_indices"]),
            pose_indices=tuple(int(i) for i in data["pose_indices"]),
            poly_degree=int(data["poly_degree"]),
            raw_mean=np.asarray(data["raw_mean"], dtype=np.float64),
            raw_scale=np.asarray(data["raw_scale"], dtype=np.float64),
            raw_active_mask=np.asarray(data["raw_active_mask"], dtype=np.float64),
            design_mean=np.asarray(data["design_mean"], dtype=np.float64),
            design_scale=np.asarray(data["design_scale"], dtype=np.float64),
            coef_x=np.asarray(data["coef_x"], dtype=np.float64),
            intercept_x=float(data["intercept_x"]),
            coef_y=np.asarray(data["coef_y"], dtype=np.float64),
            intercept_y=float(data["intercept_y"]),
            alpha=None if data.get("alpha") is None else float(data["alpha"]),
            include_pose_interactions=bool(data.get("include_pose_interactions", False)),
            kernel_type=str(data.get("kernel_type", "linear")),
            gamma=None if data.get("gamma") is None else float(data["gamma"]),
            x_fit=None if xf is None else np.asarray(xf, dtype=np.float64),
            drift_offset_x=float(data.get("drift_offset_x", 0.0)),
            drift_offset_y=float(data.get("drift_offset_y", 0.0)),
            drift_scale_x=float(data.get("drift_scale_x", 1.0)),
            drift_scale_y=float(data.get("drift_scale_y", 1.0)),
        )


@dataclass(frozen=True)
class RegressionComparison:
    winner_name: str
    winner_model: FittedGazeModel
    metrics: list[ModelMetrics]
    cv_per_target_px: dict[int, float]

    @property
    def winner_metrics(self) -> ModelMetrics:
        for m in self.metrics:
            if m.model_name == self.winner_name:
                return m
        return self.metrics[0]


def _feature_indices(feature_names: tuple[str, ...]) -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]:
    """Identify (core_2d, all_gaze_features, pose_features) column indices cleanly."""
    name_to_idx = {n: i for i, n in enumerate(feature_names)}
    if "nn_gx" in name_to_idx and "nn_gy" in name_to_idx:
        core_2d = (name_to_idx["nn_gx"], name_to_idx["nn_gy"])
    elif "u_iris" in name_to_idx and "v_corner" in name_to_idx:
        core_2d = (name_to_idx["u_iris"], name_to_idx["v_corner"])
    else:
        core_2d = tuple(range(min(2, len(feature_names))))

    gaze_names = (
        "nn_gx",
        "nn_gy",
        "nn_yaw",
        "nn_pitch",
        "u_iris",
        "v_corner",
        "v_lid",
        "u_head3d",
        "v_head3d",
        "bs_look_x",
        "bs_look_y",
        "bs_look_up",
        "bs_look_down",
    )
    core_gaze = tuple(name_to_idx[n] for n in gaze_names if n in name_to_idx)
    if not core_gaze:
        core_gaze = tuple(range(len(feature_names)))

    pose_names = ("yaw_rad", "pitch_rad", "roll_rad", "head_cx", "head_cy", "head_scale")
    pose_idx = tuple(name_to_idx[n] for n in pose_names if n in name_to_idx)
    return core_2d, core_gaze, pose_idx


def _make_design(
    X: np.ndarray,
    core_indices: tuple[int, ...],
    pose_indices: tuple[int, ...],
    poly_degree: int,
    include_pose_interactions: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    raw_mean = np.mean(X, axis=0)
    stds = np.std(X, axis=0)
    raw_active_mask = (stds >= 1e-4).astype(np.float64)
    raw_scale = np.where(stds >= 1e-4, stds, 1.0)
    Z = np.clip(((X - raw_mean) / raw_scale) * raw_active_mask, -8.0, 8.0)

    parts: list[np.ndarray] = []
    if core_indices:
        Zc = Z[:, list(core_indices)]
        if poly_degree >= 2:
            poly = PolynomialFeatures(degree=poly_degree, include_bias=False)
            parts.append(poly.fit_transform(Zc))
        else:
            parts.append(Zc)
    if pose_indices:
        Zp = Z[:, list(pose_indices)]
        parts.append(Zp)
        if include_pose_interactions and len(core_indices) >= 2 and Zp.shape[1] >= 2:
            parts.append(
                np.column_stack(
                    [
                        Z[:, core_indices[0]] * Zp[:, 0],
                        Z[:, core_indices[1]] * Zp[:, 1],
                    ]
                )
            )
    D = np.hstack(parts) if len(parts) > 1 else parts[0]
    return D, raw_mean, raw_scale, raw_active_mask


def _fit_single_model(
    X: np.ndarray,
    y_norm: np.ndarray,
    model_name: str,
    display_name: str,
    feature_names: tuple[str, ...],
    core_indices: tuple[int, ...],
    pose_indices: tuple[int, ...],
    poly_degree: int,
    use_ridge: bool,
    alpha: float | None,
    include_pose_interactions: bool,
    kernel_type: str = "linear",
    gamma: float | None = None,
) -> FittedGazeModel:
    D, raw_mean, raw_scale, raw_active = _make_design(
        X, core_indices, pose_indices, poly_degree, include_pose_interactions
    )
    design_mean = np.mean(D, axis=0)
    d_std = np.std(D, axis=0)
    design_scale = np.where(d_std >= 1e-8, d_std, 1.0)
    Ds = (D - design_mean) / design_scale

    if kernel_type == "rbf":
        a = float(alpha if alpha is not None else 0.2)
        g = float(gamma if gamma is not None else 0.06)
        # Center targets so intercept handles mean cleanly even far from training points.
        mean_x = float(np.mean(y_norm[:, 0]))
        mean_y = float(np.mean(y_norm[:, 1]))
        kx = KernelRidge(alpha=a, kernel="rbf", gamma=g)
        ky = KernelRidge(alpha=a, kernel="rbf", gamma=g)
        kx.fit(Ds, y_norm[:, 0] - mean_x)
        ky.fit(Ds, y_norm[:, 1] - mean_y)
        return FittedGazeModel(
            model_name=model_name,
            display_name=display_name,
            feature_names=feature_names,
            core_indices=core_indices,
            pose_indices=pose_indices,
            poly_degree=poly_degree,
            raw_mean=raw_mean,
            raw_scale=raw_scale,
            raw_active_mask=raw_active,
            design_mean=design_mean,
            design_scale=design_scale,
            coef_x=np.asarray(kx.dual_coef_, dtype=np.float64),
            intercept_x=mean_x,
            coef_y=np.asarray(ky.dual_coef_, dtype=np.float64),
            intercept_y=mean_y,
            alpha=a,
            include_pose_interactions=include_pose_interactions,
            kernel_type="rbf",
            gamma=g,
            x_fit=Ds.astype(np.float64),
        )

    if use_ridge:
        a = float(alpha if alpha is not None else 1.0)
        rx = Ridge(alpha=a, fit_intercept=True)
        ry = Ridge(alpha=a, fit_intercept=True)
    else:
        rx = LinearRegression(fit_intercept=True)
        ry = LinearRegression(fit_intercept=True)

    rx.fit(Ds, y_norm[:, 0])
    ry.fit(Ds, y_norm[:, 1])

    return FittedGazeModel(
        model_name=model_name,
        display_name=display_name,
        feature_names=feature_names,
        core_indices=core_indices,
        pose_indices=pose_indices,
        poly_degree=poly_degree,
        raw_mean=raw_mean,
        raw_scale=raw_scale,
        raw_active_mask=raw_active,
        design_mean=design_mean,
        design_scale=design_scale,
        coef_x=np.asarray(rx.coef_, dtype=np.float64),
        intercept_x=float(rx.intercept_),
        coef_y=np.asarray(ry.coef_, dtype=np.float64),
        intercept_y=float(ry.intercept_),
        alpha=alpha if use_ridge else None,
        include_pose_interactions=include_pose_interactions,
        kernel_type="linear",
    )


def _pixel_errors(y_true_norm: np.ndarray, y_pred_norm: np.ndarray, screen: ScreenInfo) -> np.ndarray:
    dx = (y_pred_norm[:, 0] - y_true_norm[:, 0]) * float(screen.physical_width)
    dy = (y_pred_norm[:, 1] - y_true_norm[:, 1]) * float(screen.physical_height)
    return np.hypot(dx, dy)


def _summarize_errors(errors: np.ndarray) -> tuple[float, float, float, float]:
    if errors.size == 0:
        return 0.0, 0.0, 0.0, 0.0
    mean_e = float(np.mean(errors))
    med_e = float(np.median(errors))
    p95_e = float(np.percentile(errors, 95))
    rmse_e = float(math.sqrt(float(np.mean(errors ** 2))))
    return mean_e, med_e, p95_e, rmse_e


def _stratified_target_split(
    target_ids: np.ndarray,
    validation_fraction: float,
    seed: int = 68,
) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    train_idx: list[int] = []
    val_idx: list[int] = []
    for tid in np.unique(target_ids):
        idxs = np.where(target_ids == tid)[0]
        rng.shuffle(idxs)
        if idxs.size <= 2:
            train_idx.extend(idxs.tolist())
            continue
        n_val = max(1, int(round(idxs.size * validation_fraction)))
        n_val = min(n_val, idxs.size - 1)
        val_idx.extend(idxs[:n_val].tolist())
        train_idx.extend(idxs[n_val:].tolist())
    return np.array(train_idx, dtype=np.int64), np.array(val_idx, dtype=np.int64)


def _group_cv_splits(target_ids: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    unique_t = np.unique(target_ids)
    n_groups = len(unique_t)
    if n_groups < 3:
        return []
    if n_groups <= 16:
        splitter = LeaveOneGroupOut()
        return list(splitter.split(np.zeros((target_ids.size, 1)), groups=target_ids))
    n_splits = min(8, n_groups)
    splitter = GroupKFold(n_splits=n_splits)
    return list(splitter.split(np.zeros((target_ids.size, 1)), groups=target_ids))


def _eval_group_cv(
    X: np.ndarray,
    y_norm: np.ndarray,
    splits: list[tuple[np.ndarray, np.ndarray]],
    screen: ScreenInfo,
    spec: dict[str, Any],
    feature_names: tuple[str, ...],
    alpha: float | None,
    gamma: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(concat_errors_px, concat_sample_indices)`` across target-grouped folds."""
    if not splits:
        return np.array([], dtype=np.float64), np.array([], dtype=np.int64)
    errs: list[np.ndarray] = []
    idxs: list[np.ndarray] = []
    for tr, te in splits:
        model = _fit_single_model(
            X[tr],
            y_norm[tr],
            model_name=spec["name"],
            display_name=spec["display_name"],
            feature_names=feature_names,
            core_indices=spec["core_indices"],
            pose_indices=spec["pose_indices"],
            poly_degree=spec["poly_degree"],
            use_ridge=spec["use_ridge"],
            alpha=alpha,
            include_pose_interactions=spec["interactions"],
            kernel_type=spec.get("kernel_type", "linear"),
            gamma=gamma,
        )
        preds = model.predict_raw_norm_batch(X[te])
        errs.append(_pixel_errors(y_norm[te], preds, screen))
        idxs.append(te)
    return np.concatenate(errs), np.concatenate(idxs)


def compare_and_train_models(
    X: np.ndarray,
    y_norm: np.ndarray,
    target_ids: np.ndarray,
    feature_names: tuple[str, ...],
    screen: ScreenInfo,
    validation_fraction: float = 0.25,
) -> RegressionComparison:
    """Compare polynomial, ridge (gaze-only & pose), poly-ridge, and RBF KernelRidge models."""
    X_arr = np.asarray(X, dtype=np.float64)
    y_arr = np.asarray(y_norm, dtype=np.float64)
    t_ids = np.asarray(target_ids, dtype=np.int64)

    if X_arr.ndim != 2 or y_arr.shape != (X_arr.shape[0], 2):
        raise ValueError("Expected X shape (N, F) and y_norm shape (N, 2).")
    if X_arr.shape[0] < 6:
        raise ValueError(f"Need at least 6 calibration samples, got {X_arr.shape[0]}.")

    core_2d, core_gaze, pose_idx = _feature_indices(feature_names)
    has_pose = len(pose_idx) > 0

    specs: list[dict[str, Any]] = [
        {
            "name": "polynomial_deg2",
            "display_name": "Polynomial (deg 2, core)",
            "core_indices": core_2d,
            "pose_indices": (),
            "poly_degree": 2,
            "use_ridge": False,
            "interactions": False,
            "kernel_type": "linear",
        },
        {
            "name": "ridge_gaze_only",
            "display_name": "Ridge (eyes/NN, no pose)",
            "core_indices": core_gaze,
            "pose_indices": (),
            "poly_degree": 1,
            "use_ridge": True,
            "interactions": False,
            "kernel_type": "linear",
        },
    ]
    if has_pose:
        specs.extend(
            [
                {
                    "name": "ridge_linear",
                    "display_name": "Ridge (linear + pose)",
                    "core_indices": core_gaze,
                    "pose_indices": pose_idx,
                    "poly_degree": 1,
                    "use_ridge": True,
                    "interactions": False,
                    "kernel_type": "linear",
                },
                {
                    "name": "poly_ridge_pose",
                    "display_name": "Ridge (poly deg 2 + pose)",
                    "core_indices": core_2d,
                    "pose_indices": pose_idx,
                    "poly_degree": 2,
                    "use_ridge": True,
                    "interactions": True,
                    "kernel_type": "linear",
                },
            ]
        )
    specs.append(
        {
            "name": "rbf_kernel_ridge",
            "display_name": "RBF KernelRidge (nonlinear)",
            "core_indices": core_gaze,
            "pose_indices": pose_idx,
            "poly_degree": 1,
            "use_ridge": True,
            "interactions": False,
            "kernel_type": "rbf",
        }
    )

    train_idx, val_idx = _stratified_target_split(t_ids, validation_fraction=validation_fraction)
    cv_splits = _group_cv_splits(t_ids)
    # Use a compact 5-fold group split for RBF hyperparameter tuning to keep training snappy (<1.5s).
    unique_t = np.unique(t_ids)
    if len(unique_t) >= 5:
        rbf_tune_splits = list(GroupKFold(n_splits=min(5, len(unique_t))).split(np.zeros((t_ids.size, 1)), groups=t_ids))
    else:
        rbf_tune_splits = cv_splits

    metrics_list: list[ModelMetrics] = []
    chosen_params: dict[str, tuple[float | None, float | None]] = {}
    cv_detail_by_model: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    for spec in specs:
        best_alpha: float | None = None
        best_gamma: float | None = None
        is_rbf = spec.get("kernel_type") == "rbf"

        if is_rbf and rbf_tune_splits:
            best_score = float("inf")
            for alpha in _RBF_ALPHA_GRID:
                for gamma in _RBF_GAMMA_GRID:
                    cv_errs, _ = _eval_group_cv(X_arr, y_arr, rbf_tune_splits, screen, spec, feature_names, alpha, gamma)
                    mean_e = float(np.mean(cv_errs)) if cv_errs.size else float("inf")
                    if mean_e < best_score:
                        best_score = mean_e
                        best_alpha = float(alpha)
                        best_gamma = float(gamma)
        elif is_rbf:
            best_alpha, best_gamma = 0.2, 0.06
        elif spec["use_ridge"] and cv_splits:
            best_score = float("inf")
            for alpha in _ALPHA_GRID:
                cv_errs, _ = _eval_group_cv(X_arr, y_arr, cv_splits, screen, spec, feature_names, alpha)
                mean_e = float(np.mean(cv_errs)) if cv_errs.size else float("inf")
                if mean_e < best_score:
                    best_score = mean_e
                    best_alpha = float(alpha)
        elif spec["use_ridge"]:
            best_alpha = 1.0

        chosen_params[spec["name"]] = (best_alpha, best_gamma)

        # 1) Held-out validation samples (per-target stratified split).
        split_model = _fit_single_model(
            X_arr[train_idx],
            y_arr[train_idx],
            model_name=spec["name"],
            display_name=spec["display_name"],
            feature_names=feature_names,
            core_indices=spec["core_indices"],
            pose_indices=spec["pose_indices"],
            poly_degree=spec["poly_degree"],
            use_ridge=spec["use_ridge"],
            alpha=best_alpha,
            include_pose_interactions=spec["interactions"],
            kernel_type=spec["kernel_type"],
            gamma=best_gamma,
        )
        tr_errs = _pixel_errors(y_arr[train_idx], split_model.predict_raw_norm_batch(X_arr[train_idx]), screen)
        val_errs = (
            _pixel_errors(y_arr[val_idx], split_model.predict_raw_norm_batch(X_arr[val_idx]), screen)
            if val_idx.size > 0
            else tr_errs
        )
        val_mean, val_med, val_p95, val_rmse = _summarize_errors(val_errs)

        # 2) Target-grouped CV (unseen screen target generalization).
        cv_errs, cv_idxs = _eval_group_cv(
            X_arr, y_arr, cv_splits, screen, spec, feature_names, best_alpha, best_gamma
        )
        cv_detail_by_model[spec["name"]] = (cv_errs, cv_idxs)
        if cv_errs.size > 0:
            cv_mean, cv_med, cv_p95, cv_rmse = _summarize_errors(cv_errs)
        else:
            cv_mean, cv_med, cv_p95, cv_rmse = val_mean, val_med, val_p95, val_rmse

        metrics_list.append(
            ModelMetrics(
                model_name=spec["name"],
                display_name=spec["display_name"],
                best_alpha=best_alpha,
                best_gamma=best_gamma,
                val_mean_px=val_mean,
                val_median_px=val_med,
                val_p95_px=val_p95,
                val_rmse_px=val_rmse,
                cv_mean_px=cv_mean,
                cv_median_px=cv_med,
                cv_p95_px=cv_p95,
                cv_rmse_px=cv_rmse,
                train_mean_px=float(np.mean(tr_errs)),
            )
        )

    def rank_key(m: ModelMetrics) -> float:
        tie_bonus = -1.5 if m.model_name != "polynomial_deg2" else 0.0
        return m.cv_mean_px + 0.15 * m.cv_p95_px + tie_bonus

    winner_metrics = min(metrics_list, key=rank_key)
    winner_spec = next(s for s in specs if s["name"] == winner_metrics.model_name)
    w_alpha, w_gamma = chosen_params[winner_spec["name"]]

    winner_model = _fit_single_model(
        X_arr,
        y_arr,
        model_name=winner_spec["name"],
        display_name=winner_spec["display_name"],
        feature_names=feature_names,
        core_indices=winner_spec["core_indices"],
        pose_indices=winner_spec["pose_indices"],
        poly_degree=winner_spec["poly_degree"],
        use_ridge=winner_spec["use_ridge"],
        alpha=w_alpha,
        include_pose_interactions=winner_spec["interactions"],
        kernel_type=winner_spec["kernel_type"],
        gamma=w_gamma,
    )

    cv_per_target: dict[int, float] = {}
    w_cv_errs, w_cv_idxs = cv_detail_by_model.get(winner_spec["name"], (np.array([]), np.array([])))
    if w_cv_errs.size > 0 and w_cv_idxs.size == w_cv_errs.size:
        fold_tids = t_ids[w_cv_idxs]
        for tid in np.unique(fold_tids):
            cv_per_target[int(tid)] = float(np.mean(w_cv_errs[fold_tids == tid]))

    return RegressionComparison(
        winner_name=winner_metrics.model_name,
        winner_model=winner_model,
        metrics=metrics_list,
        cv_per_target_px=cv_per_target,
    )
