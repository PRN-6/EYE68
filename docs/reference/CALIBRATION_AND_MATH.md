# Calibration, Gaze Geometry & Stabilization Math

Exact landmark indices, sign conventions, regression models, and filtering formulas used by EYE68.

## 1. Verified MediaPipe Eye & Iris Landmarks

Verified against `mediapipe.tasks.python.vision.FaceLandmarksConnections` on unflipped frames:

| Anatomical Eye | Frame Position (unflipped) | Corners (outer, inner) | Iris Center | Iris Rim | Vertical Lid Pairs (EAR) | Blendshape |
| --- | --- | --- | --- | --- | --- | --- |
| Subject **RIGHT** | Image-left | `33`, `133` | `468` | `[469, 470, 471, 472]` | `(159, 145), (158, 153), (160, 144)` | `eyeBlinkRight` |
| Subject **LEFT** | Image-right | `263`, `362` | `473` | `[474, 475, 476, 477]` | `(386, 374), (385, 380), (387, 373)` | `eyeBlinkLeft` |

## 2. Local Eye-Corner Orthonormal Basis

For roll-invariant iris coordinates in pixel space:

- `e_x = (p_right - p_left) / eye_width` (oriented smaller `x` → larger `x`)
- `e_y = (-e_x.y, e_x.x)` oriented downward (`e_y.y >= 0`)
- `eye_origin = (p_left + p_right) / 2`
- `iris_center = 0.58 * center_lm + 0.42 * mean(rim_lms)`

Screen-facing offsets (`+u` right, `+v` down):

- `u_iris = -dot(iris_center - eye_origin, e_x) / eye_width`
- `v_corner = dot(iris_center - eye_origin, e_y) / eye_width`
- `v_lid = dot(iris_center - lid_center, e_y) / max(lid_height, 0.14 * eye_width)`
- `u_head3d, v_head3d`: de-rotated into head-canonical 3D space via `R^T` when MediaPipe returns a 4×4 transformation matrix.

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
- **Confidence-weighted fusion:** weights each eye by `confidence * (w_eye / max(w_L, w_R))^2`, favoring the front-facing eye during head turns, and tapers smoothly to `0` at extreme yaw/pitch.

## 5. Gaze Feature Vector (`iris_landmark_v1`)

`(u_iris, v_corner, v_lid, u_head3d, v_head3d, yaw_rad, pitch_rad, roll_rad, head_cx, head_cy, head_scale)`

## 6. Calibration & Outlier Pruning

- Grids: `9` (`3×3`), `16` (`4×4`), `25` (`5×5`), serpentine order (optional randomization), `margin_ratio = 0.06`.
- Per target: `settle_duration_ms = 480 ms` → `sample_duration_ms = 950 ms`, up to `28` samples.
- Rejection order: missing face/pose → blink → occluded → low confidence → invalid → head angular (`> 20 deg/s`) or translational (`> 0.20 /s`) speed.
- **MAD pruning:** drops intra-target `(u_iris, v_corner)` outliers exceeding `mad_outlier_sigma = 2.5` (never dropping below 55% of frames), with one automatic target retry if too few clean samples survive.

## 7. Regression Comparison & JSON Serialization

Evaluates both **per-target stratified held-out validation** (`25%`) and **target-grouped CV** (`LeaveOneGroupOut` for ≤ 16 targets, `GroupKFold` up to 8 splits otherwise):

| Model Key | Features | Estimator |
| --- | --- | --- |
| `polynomial_deg2` | Degree-2 expansion of `(u_iris, v_corner)` | OLS `LinearRegression` |
| `ridge_linear` | All 11 gaze + head pose features | `Ridge` (CV-tuned `alpha`) |
| `poly_ridge_pose` | Degree-2 `(u_iris, v_corner)` + pose + `(u·yaw, v·pitch)` | `Ridge` (CV-tuned `alpha`) |

Near-constant features (`std < 1e-4`) are masked inactive. Model selection minimizes `cv_mean_px + 0.15 * cv_p95_px` (with `-1.5 px` regularization preference), refits on 100% of clean samples, and saves pure JSON (`no pickle`).

## 8. One Euro Filter & Fixation-Lock (`filters/one_euro.py`)

Isotropic 2D One Euro Filter (Casiez, Roussel & Vogel, CHI 2012) using Euclidean speed `hypot(vx_hat, vy_hat)`:

$$\tau = \frac{1}{2\pi f_c}, \quad \alpha = \frac{2\pi f_c \Delta t}{2\pi f_c \Delta t + 1}, \quad f_c = f_{\min} + \beta \cdot \text{speed}$$

Current tuned defaults (`FilterSettings`, physical-pixel space):

- `min_cutoff = 0.55 Hz`, `beta = 0.004`, `d_cutoff = 1.0 Hz`
- Outlier rejection: `outlier_velocity_px_per_s = 7500.0`, confirmed over `2` frames within `220 px`
- Confidence-adaptive smoothing strength: `0.65`
- Blink freeze: enabled; lost tracking fade: `150 ms` delay, `350 ms` linear fade (re-anchors if lost `> 300 ms`)

### Fixation-Lock State Machine

- **MOVING → LOCKED:** When filtered gaze stays within `fixation_settle_radius_px` (`42 px`) for `fixation_settle_ms` (`220 ms`), locks at the **median** settled coordinate (`0.00 px` shake).
- **Element Snap:** `snap_to_element(x, y)` locks dead-center onto a selected UI control (`is_element_locked = True`).
- **LOCKED → MOVING:** Unlocks only when `max(cand_dist, raw_dist * 0.85)` exceeds `fixation_lock_radius_px` (`95 px`; × `element_break_multiplier = 1.85` when element-locked) continuously for `fixation_break_ms` (`140 ms`; × `1.8` when element-locked).
