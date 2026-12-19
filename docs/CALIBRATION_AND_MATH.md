# Calibration, Gaze Geometry & Stabilization Math

This document captures the exact landmark indices, sign conventions, regression models, and filtering formulas implemented in EYE68 Phase 1.

## 1. Verified MediaPipe Landmark Indices

Verified directly against `mediapipe.tasks.python.vision.FaceLandmarksConnections` on unflipped camera frames:

| Anatomical Eye | Frame Position (unflipped) | Corners (outer, inner) | Iris Center | Iris Rim | Vertical Lid Pairs (EAR) | Blendshape |
| --- | --- | --- | --- | --- | --- | --- |
| Subject **RIGHT** | Image-left | `33`, `133` | `468` | `[469, 470, 471, 472]` | `(159, 145), (158, 153), (160, 144)` | `eyeBlinkRight` |
| Subject **LEFT** | Image-right | `263`, `362` | `473` | `[474, 475, 476, 477]` | `(386, 374), (385, 380), (387, 373)` | `eyeBlinkLeft` |

## 2. Local Eye-Corner Orthonormal Basis

To stay invariant under head roll, each eye builds a local 2D basis in pixel units:

- Orient `p_left → p_right` from the corner with smaller `x` to larger `x`.
- `e_x = (p_right - p_left) / eye_width`
- `e_y = (-e_x.y, e_x.x)` oriented downward (`e_y.y >= 0`)
- `eye_origin = (p_left + p_right) / 2`
- `iris_center = 0.58 * landmark_center + 0.42 * mean(rim_landmarks)` (reduces single-landmark jitter)

Normalized offsets (screen-facing convention: `+u` right, `+v` down):

- `u_iris = -dot(iris_center - eye_origin, e_x) / eye_width`
- `v_corner = dot(iris_center - eye_origin, e_y) / eye_width` (robust against partial lid droop)
- `v_lid = dot(iris_center - lid_center, e_y) / max(lid_height, 0.14 * eye_width)`
- `u_head3d, v_head3d`: iris offset transformed by `R^T` (inverse face rotation matrix) into head-canonical 3D space when MediaPipe returns a facial transformation matrix.

## 3. Head Pose Sign Conventions

`tracking/head_pose.py` standardizes both MediaPipe matrix decomposition and the 6-point `cv2.solvePnP` fallback (`[1, 152, 33, 263, 61, 291]`) to screen-facing axes:

- `yaw_deg > 0`: user turns head toward their right (screen right edge)
- `pitch_deg > 0`: user tilts head up (top of screen)
- `roll_deg > 0`: clockwise tilt from user's view (right ear down)
- `center_x`: normalized `[0, 1]`, increasing toward screen right
- `center_y`: normalized `[0, 1]`, increasing downward
- `scale`: inter-ocular distance divided by frame width (proximity proxy)

## 4. Blink Detection, Occlusion & Binocular Fusion

- **Blink hysteresis:** separate close/open thresholds on both geometric EAR (`0.19 / 0.23`) and MediaPipe blink blendshapes (`0.55 / 0.35`).
- **Recovery cooldown:** `blink_recovery_ms` (default `90 ms`) suppresses eyelid-lift iris jump immediately after reopening.
- **Occlusion checks:** flags extreme eye width, implausible `iris_diameter / eye_width` (`< 0.16` or `> 0.62`), out-of-range iris offsets, low rim circularity (`< 0.42`), or high center-vs-rim disagreement (`> 0.35`).
- **Confidence-weighted fusion:** multiplies per-eye confidence by the squared width-foreshortening ratio `(w_eye / max(w_L, w_R))^2`, automatically favoring the cleaner front-facing eye during head turns. Extreme yaw/pitch further tapers overall confidence smoothly to `0`.

## 5. Gaze Feature Vector (`iris_landmark_v1`)

Ordered 11-element vector stored in `GazeFeatures.feature_vector`:

`(u_iris, v_corner, v_lid, u_head3d, v_head3d, yaw_rad, pitch_rad, roll_rad, head_cx, head_cy, head_scale)`

For pre-calibration preview only, `IrisLandmarkGazeBackend` applies optional first-order analytical head-pose compensation (`use_pose_compensation`).

## 6. Calibration Protocol & Outlier Pruning

- Grid sizes: `9` (`3×3`), `16` (`4×4`), `25` (`5×5`) in serpentine order (optional randomization), inset by `margin_ratio` (default `0.06`).
- Per target: `settle_duration_ms` (`480 ms`) saccade settle → `sample_duration_ms` (`950 ms`) collection up to `target_samples_per_target` (`28`).
- Sample rejection order: missing face/pose → blink → occluded → low confidence → invalid → excessive angular (`> 20 deg/s`) or translational (`> 0.20 /s`) head speed.
- Intra-target **MAD (Median Absolute Deviation)** pruning drops samples whose max robust z-score on `(u_iris, v_corner)` exceeds `mad_outlier_sigma` (`2.5`), never dropping below 55% of collected frames.
- One automatic retry is triggered if too few clean samples survive on a target.

## 7. Regression Model Comparison & Serialization

Random frame-level splits leak near-identical neighboring frames from the same target. Therefore `calibration/regression.py` evaluates **both**:

1. **Stratified held-out validation samples** (`25%` held out per target).
2. **Target-grouped cross-validation** (`LeaveOneGroupOut` for ≤ 16 targets, `GroupKFold` up to 8 splits for larger grids) to measure generalization to unseen screen locations.

Three candidates are compared in physical pixels:

| Model Key | Design Features | Estimator | Role |
| --- | --- | --- | --- |
| `polynomial_deg2` | Degree-2 expansion of `(u_iris, v_corner)` (5 terms) | OLS `LinearRegression` | Classic nonlinear eyeball-curvature baseline (well-posed even on 9 points) |
| `ridge_linear` | Gaze + head pose (all 11 features) | `Ridge` (CV-tuned `alpha`) | Robust linear head-pose-compensated mapping |
| `poly_ridge_pose` | Degree-2 `(u_iris, v_corner)` + pose (6 terms) + `(u·yaw, v·pitch)` interactions | `Ridge` (CV-tuned `alpha`) | Nonlinear gaze curvature + head-pose compensation with regularization |

Features with near-constant variance (`std < 1e-4`, e.g. head held completely still during calibration) are masked inactive so live head noise cannot amplify uninformative dimensions. Model selection minimizes `cv_mean_px + 0.15 * cv_p95_px` with a `-1.5 px` tie-breaker favoring regularized models; the winner is then refit on 100% of clean calibration samples and serialized to **plain JSON** (`data/profiles/<name>.json`).

## 8. One Euro Filter & Adaptive Stabilization

Implements Casiez, Roussel & Vogel (CHI 2012) isotropically in 2D using Euclidean speed `speed = hypot(vx_hat, vy_hat)`:

$$\tau = \frac{1}{2\pi f_c}, \quad \alpha = \frac{1}{1 + \tau / \Delta t} = \frac{2\pi f_c \Delta t}{2\pi f_c \Delta t + 1}, \quad f_c = f_{\min} + \beta \cdot \text{speed}$$

Wrapper features in `GazeStabilizer`:

- **Outlier rejection with confirmation:** rejects single-frame spikes above `outlier_velocity_px_per_s` (`7500 px/s`), while accepting sustained jumps confirmed across `outlier_confirm_frames` (`2`) consecutive samples inside `outlier_confirm_radius_px` (`220 px`).
- **Confidence-adaptive smoothing:** scales effective `min_cutoff` and `beta` downward when confidence drops.
- **Blink freeze:** holds the last valid output position at full opacity while blinking and clears derivative momentum on reopen.
- **Tracking-loss fade:** keeps full opacity for `lost_fade_delay_ms` (`150 ms`), then fades linearly over `lost_fade_duration_ms` (`350 ms`). Re-anchors cleanly if lost `> 300 ms`.
- **Boundary clamping:** clamps final output to `[0, physical_width - 1] × [0, physical_height - 1]`.
