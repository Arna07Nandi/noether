# Phase 5B — Full 3D SO(3) / SE(3) Spatial Semantics (Noether v0.2)

## 1. Nominal Coordinate Frame Safety
Coordinate frames are declared nominally (`frame World; frame Base; frame Link1; frame EndEffector;`). Two vectors `Vec3<D, F1>` and `Vec3<D, F2>` with $F_1 \neq F_2$ cannot be added, subtracted, compared, or dotted without an explicit typed rigid-body transform `Transform<F1 -> F2>`.

## 2. Full 3D SO(3) Unit Quaternion Representation
Upgrading v0.1's planar yaw-only transforms, Noether v0.2 represents every `Transform<A -> B>` as an element of $SE(3) = \mathbb{R}^3 \rtimes SO(3)$ using a **unit quaternion** $q = (w, x, y, z) \in S^3 \subset \mathbb{H}$ ($\|q\| = 1$) plus translation $t \in \mathbb{R}^3$:
- **Axis-Angle Construction:** `quat_axis_angle(ax, ay, az, angle_rad)` normalizes the axis (rejecting zero-norm axes at runtime) and constructs $q = (\cos(\theta/2), \hat{a}\sin(\theta/2))$.
- **Singularity-Free Rotation (`apply`):** Uses the exact Hamilton sandwich formula $v' = v + 2 q_v \times (q_v \times v + w v) + t$, avoiding Euler gimbal lock completely.
- **SE(3) Composition (`compose`):** Given $T_{B\to C} = (t_{bc}, q_{bc})$ and $T_{A\to B} = (t_{ab}, q_{ab})$, statically checks $B = B$ and computes:
  $$T_{A\to C} = \big(R(q_{bc}) t_{ab} + t_{bc},\; \text{normalize}(q_{bc} \otimes q_{ab})\big)$$
- **Backward Compatibility:** Planar `transform(F1, F2, tx, ty, tz, yaw)` desugars cleanly to a Z-axis unit quaternion $(\cos(\text{yaw}/2), 0, 0, \sin(\text{yaw}/2))$.
