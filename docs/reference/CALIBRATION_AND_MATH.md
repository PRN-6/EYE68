# Calibration, Gaze Geometry & Stabilization Math

Exact landmark indices, sub-pixel refinement, hybrid neural gaze features, regression models, drift correction, and Jump-and-Park stabilization formulas.

## 1. Verified MediaPipe Eye & Iris Landmarks

Verified against `mediapipe.tasks.python.vision.FaceLandmarksConnections` on unflipped frames:

| Anatomical Eye | Frame Position (unflipped) | Corners (outer, inner) | Iris Center | Iris Rim | Vertical Lid Pairs (EAR) | Blendshapes |
| --- | --- | --- | --- | --- | --- | --- |
| Subject **RIGHT** | Image-left | `33`, `133` | `468` | `[469, 470, 471, 472]` | `(159, 145), (158, 153), (160, 144)` | `eyeBlinkRight`, `eyeLook*Right` |
| Subject **LEFT** | Image-right | `263`, `362` | `473` | `[474, 475, 476, 477]` | `(386, 374), (385, 380), (387, 373)` | `eyeBlinkLeft`, `eyeLook*Left` |

## 2. Local Eye-Corner Basis & Sub-Pixel Pupil Refinement

For roll-invariant iris coordinates in pixel space:

- `e_x = (p_right - p_left) / eye_width` (oriented smaller `x` → larger `x`)
- `e_y = (-e_x.y, e_x.x)` oriented downward (`e_y.y >= 0`)
- `eye_origin = (p_left + p_right) / 2`
- `iris_center = 0.58 * center_lm + 0.42 * mean(rim_lms)`
- When `use_subpixel_pupil_refinement=True` and the eye is open, `_refine_iris_center_subpixel()` runs a bounded **Timm & Barth** gradient-dot-product refinement on the full-resolution eye ROI. A correction requires opposing gradient support and an interior score peak.

Screen-facing offsets (`+u` right, `+v` down):

- `u_iris = -dot(iris_center - eye_origin, e_x) / eye_width`
- `v_corner = dot(iris_center - eye_origin, e_y) / eye_width`
- `v_lid = dot(iris_center - lid_center, e_y) / max(lid_height, 0.14 * eye_width)`
- `u_head3d, v_head3d`: de-rotated into head-canonical 3D space via `R^T` when MediaPipe returns a 4×4 transformation matrix.
- `bs_look_x`, `bs_look_y`, `bs_look_up`, `bs_look_down`: fused MediaPipe CNN `eyeLook*` blendshapes (zero extra model cost).

## 3. Head Pose Sign Conventions

Both MediaPipe matrix decomposition and the 6-point `cv2.solvePnP` fallback (`[1, 152, 33, 263, 61, 291]`) output:

- `yaw_deg > 0`: head turned toward user's right (screen right)
- `pitch_deg > 0`: head tilted up (top of screen)
- `roll_deg > 0`: clockwise tilt from user's view (right ear down)
- `center_x ∈ [0, 1]` (+ right), `center_y ∈ [0, 1]` (+ down), `scale = IOD / frame_width`

## 4. Blink Detection, Occlusion & Binocular Fusion

- **Blink hysteresis:** EAR close/open `0.19 / 0.23` and blendshape close/open `0.55 / 0.35`.
- **Recovery cooldown:** `blink_recovery_ms = 90 ms` rejects post-blink eyelid-lift transients.
- **Occlusion checks:** eye width bounds, `iris_diameter / eye_width ∈ [0.16, 0.62]`, iris offset range, rim circularity `≥ 0.42`, center-vs-rim agreement `≤ 0.35`.
- **Confidence-weighted fusion:** weights each eye by `confidence * (w_eye / max(w_L, w_R))^2`, assigning zero weight to an occluded eye. Large binocular disagreement and extreme head poses reduce tracking confidence.

## 5. Gaze Backends & Feature Vectors (`tracking/gaze_estimator.py`)

`TrackingSettings.gaze_backend = "auto"` selects `mobileone_hybrid_v1` whenever `models/mobileone_s0_gaze.onnx` and `onnxruntime` are available, else falls back cleanly to `iris_landmark_v1`:

| Backend | Vector Dim | Ordered Features |
| --- | ---: | --- |
| `iris_landmark_v1` | `15` | `u_iris, v_corner, v_lid, u_head3d, v_head3d, bs_look_x, bs_look_y, bs_look_up, bs_look_down, yaw_rad, pitch_rad, roll_rad, head_cx, head_cy, head_scale` |
| `mobileone_hybrid_v1` | `19` | `nn_gx, nn_gy, nn_yaw, nn_pitch` + all 15 features above |

`MobileOneGazeHybridBackend` crops a padded, mirrored face ROI (`_crop_face_for_nn`), runs **MobileOne-S0 Gaze360 ONNX** on `CPUExecutionProvider`, and decodes Gaze360 angle bins via softmax expectation (`_decode_gaze360_bins`).

## 6. Calibration, Heatmap & 4-Point Drift Fix

- Default grid: **`16` (`4×4`)** (supports `4` drift fix, `9`, `16`, `25`), serpentine order (optional randomization), `margin_ratio = 0.06`.
- Per target: `settle_duration_ms = 480 ms` → `sample_duration_ms = 950 ms`, up to `28` samples.
- The guide warns and skips samples when head drift is `> head_drift_warn_deg` (`7.0°`).
- Rejection order: missing face/pose → blink → occluded → low confidence → invalid → head angular (`> 20 deg/s`) or translational (`> 0.20 /s`) speed.
- **MAD pruning:** checks both `(u_iris, v_corner)` and, when available, `(nn_gx, nn_gy)` for outliers exceeding `mad_outlier_sigma = 2.5` (keeping ≥ 55%), with one automatic target retry.
- **Error heatmap:** `CalibrationResultDialog` displays per-target pixel error spatially so weak corners stand out immediately.
- **Quick Drift Fix (`DriftCalibrationSession`):** 4-point re-anchoring session applying `FittedGazeModel.apply_drift_correction()` over pre-drift predictions and reporting before/after pixel error.

## 7. Regression Model Comparison & JSON Serialization

Evaluates both **per-target stratified held-out validation** (`25%`) and **target-grouped CV** (`LeaveOneGroupOut` for ≤ 16 targets, `GroupKFold` up to 8 splits otherwise):

| Model Key | Display Name | Estimator |
| --- | --- | --- |
| `polynomial_deg2` | Polynomial (deg 2, core) | OLS via `numpy.linalg.lstsq` |
| `ridge_gaze_only` | Ridge (eyes/NN, no pose) | `Ridge` (CV-tuned `alpha`) |
| `ridge_linear` | Ridge (linear + pose) | `Ridge` (CV-tuned `alpha`) |
| `poly_ridge_pose` | Ridge (poly deg 2 + pose) | `Ridge` (CV-tuned `alpha`) |
| `iris_hybrid_ridge` | Iris curve + neural | Quadratic iris features with linear neural, eyelid, blendshape and pose terms, hybrid backend only |
| `rbf_kernel_ridge` | RBF KernelRidge (nonlinear) | `KernelRidge(kernel="rbf")` (CV-tuned `alpha`, `gamma`, centered targets) |

Near-constant features (`std < 1e-4`) are masked inactive. The winner refits on 100% of clean samples and serializes strictly to **plain JSON** (no `pickle`), including RBF `dual_coef_` and `x_fit`.

## 8. One Euro Filter & Zero-Shake Jump-and-Park (`filters/one_euro.py`)

Isotropic 2D One Euro Filter (Casiez, Roussel & Vogel, CHI 2012) using Euclidean speed `hypot(vx_hat, vy_hat)`:

$$\tau = \frac{1}{2\pi f_c}, \quad \alpha = \frac{2\pi f_c \Delta t}{2\pi f_c \Delta t + 1}, \quad f_c = f_{\min} + \beta \cdot \text{speed}$$

Key `FilterSettings` defaults (physical pixels):

- `min_cutoff = 0.55 Hz`, `beta = 0.004`, `d_cutoff = 1.0 Hz`
- Outlier rejection: `7500 px/s`, confirmed over `2` frames within `220 px`
- Confidence-adaptive smoothing strength: `0.65`
- Blink freeze: enabled; lost fade: `150 ms` delay, `350 ms` fade; continuous mode re-anchors after a loss longer than 550 ms
- **Jump-and-Park Fixation-Lock:**
  - `fixation_median_window = 7` frames (rolling median rejects single-frame spikes)
  - `fixation_lock_radius_px = 120.0` (× `element_break_multiplier = 1.85` when element-locked)
  - `fixation_break_ms = 200.0`, `fixation_settle_radius_px = 55.0`, `fixation_settle_ms = 220.0`
  - Deterministic **cubic ease-out glide**: `fixation_glide_ms = 160.0` advanced at 60 FPS UI rate
  - Ring & element locking: `hold_ring_anchor()`, `release_ring_hold()`, `snap_to_element()`, `release_element_lock()`
  - Gating options: `open_hand_move_enabled = True` (default), `blink_to_move_enabled = False` (optional)

Free gaze and active open-hand steering use the last three observations to reduce the velocity coefficient near a fixation. A confirmed jump clears that history. The overlay uses a 78 ms cubic Hermite segment for continuous motion, preserving velocity on retarget and limiting the tangent to avoid overshoot. Grid and element jumps start with a smoothstep curve from rest. Blink and fixation jumps already interpolate in the stabilizer.
