# Noether v0.6: Pantelides Index-3 DAE Reduction, Generic Physical Data Structures, and Adaptive Dormand-Prince Integration

*Technical Research Paper — Independent Programming Language Research Laboratory (v0.6, December 2026)*

## Abstract
Mechanical multibody systems—such as constrained linkages, robotic manipulators in Cartesian coordinates, and rigid-rod pendulums—naturally yield **high-index Differential-Algebraic Equations (DAEs, Index $\ge 2$)** when holonomic geometric constraints ($x^2 + y^2 = L^2$) are written directly alongside Newton-Euler dynamics. In v0.5, Noether verified only Index-1 DAEs and lacked generic data structures and adaptive step-size control. We present **Noether v0.6**, introducing three foundational capabilities: (1) **Pantelides-style symbolic index reduction** (`dae_solver.py`) that iteratively differentiates algebraic-free constraints along the ODE vector field until the constraint Jacobian becomes nonsingular ($\det(\partial G^{(k)} / \partial z) \neq 0$, reducing Index-3 Cartesian pendulums to closed-form Index-1 systems); (2) **parametric dimensional and frame generic structs** (`struct Phase1D<D>`, `struct VecBox<D, F>`) monomorphized to flat C99 structs with **0 bytes of binary overhead** (`16,032 B` vs `16,032 B`); and (3) an **adaptive 5(4) Dormand-Prince RK45 integrator** (`"rk45"`) in both the reference interpreter and scalarized C99 backend. Across **52/52 passing tests** (14 v0.1 + 11 v0.2 + 8 v0.3 + 8 v0.4 + 6 v0.5 + 5 v0.6) and a 10-second Index-3 Cartesian pendulum benchmark, Noether v0.6 reduces the Index-3 constraint automatically, runs `rk45` in **`0.58 ± 0.18 ms`** (260 accepted steps vs. 10,000 fixed 1 ms RK4 steps at `1.20 ± 0.14 ms`), and preserves energy to **`2.50 × 10⁻⁵ J`** (`9.809975 J` vs. exact `9.81 J`).

## 1. Pantelides Symbolic Index-Reduction for Constrained Mechanics (`dae_solver.py`)
In Cartesian coordinates, a planar rigid pendulum of length $L$ is governed by:
$$\dot{x} = v_x,\quad \dot{y} = v_y,\quad \dot{v}_x = -\lambda x,\quad \dot{v}_y = -\lambda y - g,\quad G(x, y) = x^2 + y^2 - L^2 = 0$$
Here $\partial G / \partial \lambda \equiv 0$, so naive Index-1 solvers fail. Noether v0.6 applies iterative Lie differentiation along the ODE vector field:
1. **Index 1 → 2:** $G^{(1)} = 2 x v_x + 2 y v_y = 0$ ($\partial G^{(1)} / \partial \lambda \equiv 0$).
2. **Index 2 → 3:** $G^{(2)} = 2(v_x^2 + v_y^2) + 2 x(-\lambda x) + 2 y(-\lambda y - g) = 0$.
Now $\det(\partial G^{(2)} / \partial \lambda) = -2x^2 - 2y^2 \neq 0$, yielding the closed-form tension multiplier $\lambda = \frac{v_x^2 + v_y^2 - g y}{x^2 + y^2}$ lowered directly into scalarized C99 RK4/RK45 substages. Genuinely decoupled or unreduced singular DAEs still fail statically with `DAESingularityError`.

## 2. Parametric Generic Structs (`typechecker.py`, `ir.py`, `codegen_c.py`)
Extending v0.3's generic functions, v0.6 supports `struct Name<D, F> { ... }` with bidirectional field unification:
- `Phase1D { pos: 1.0 [m], vel: 2.5 [m/s] }` infers `D = m` and monomorphizes `Phase1D__D_1d1_...`.
- Conflicting dimensions (`pos: [m], vel: [rad/s]`) fail with `GenericUnificationError`; mismatched frames (`Vec3<m, Sensor>` into `VecBox<m, World>`) fail with `TypeError`.
- **Measured Binary Overhead:** Compiling identical programs with `struct Phase1D<D>` vs. hand-written `struct Phase1D_m` produced **exact 16,032-byte binaries** in both cases (**0 bytes overhead**).

## 3. Adaptive Dormand-Prince RK45 Benchmark (`benchmarks/run_v06_benchmarks.py`)
Executed on Linux `x86_64`, `gcc 12.2.0 -std=c99 -O2 -lm` (7 trials, 10.0 s Index-3 `CartesianPendulum`, $E_0 = 9.81\text{ J}$):

| Integrator Configuration | Median Time | Std Dev ($\sigma$) | Binary Size | Steps Taken | Final Energy (J) | Abs Error (J) |
|---|---|---|---|---|---|---|
| **Noether v0.6 `rk45` (Adaptive)** | **0.58 ms** | 0.18 ms | 20,456 B | **260 acc / 35 rej** | `9.809975` | **`2.50 × 10⁻⁵`** |
| **Noether v0.6 `rk4` (Fixed 1 ms)** | 1.20 ms | 0.14 ms | 16,256 B | 10,000 fixed | `9.810000` | `0.00` |
| **Noether v0.6 `rk4` (Fixed 10 ms)** | 0.62 ms | 0.17 ms | 16,264 B | 1,000 fixed | `9.810474` | `4.74 × 10⁻⁴` |

Adaptive `rk45` runs **2.07× faster** than 1 ms fixed RK4 while delivering **19× lower energy error** than 10 ms fixed RK4.

## 4. Honest Limitations
Index-3 differentiation without Baumgarte stabilization or manifold projection can accumulate $O(\text{tol})$ position drift over very long horizons (monitored via `invariant abs(x*x + y*y - L*L) < 0.01 [m^2]`); adaptive `rk45` is explicit (not suited for stiff systems, where `implicit_midpoint` should be used); and `rk45` currently aligns to `tick` boundaries rather than `on` zero-crossing events.
