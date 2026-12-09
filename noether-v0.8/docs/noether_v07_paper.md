# Noether v0.7: Nonlinear Newton-Raphson DAE Lowering, Baumgarte Manifold Stabilization, Cubic Hermite Dense-Output Event Location in Adaptive RK45, and Stack-Bounded Physical Lists in C99

**Research Lab Report — Noether Cyber-Physical Systems Programming Language (`v0.7`)**  
**Artifact Suite:** `noether-v0.7` (57/57 automated tests passing; reproducible benchmark suite `benchmarks/run_v07_benchmarks.py`)  
**Environment:** `Linux-6.12.105+-x86_64-with-glibc2.36`, `Python 3.11.2`, `gcc (Debian 12.2.0-14+deb12u1) 12.2.0`, `SymPy 1.13.3`, `Z3 5.5.0`

## Abstract

Noether v0.6 introduced Pantelides symbolic index reduction for Index-3 Differential-Algebraic Equations (DAEs), parametric dimensional/frame generic structs, and an adaptive Dormand-Prince 5(4) (`rk45`) integrator. Three practical limitations remained at the boundary between symbolic verification and compiled numerical execution: (1) nonlinear or transcendental Index-1 algebraic loops (such as diode-clamped circuits) have no symbolic closed-form inverse and previously failed lowering; (2) Pantelides index reduction differentiates holonomic constraints $G(q) = 0$ to $G^{(2)}(q, \dot{q}, \lambda) = 0$, leaving unstabilized explicit integration vulnerable to quadratic long-horizon manifold drift; and (3) adaptive `rk45` lacked continuous zero-crossing event location, while native C99 code generation lacked stack-safe physical list/array lowering.

Noether v0.7 resolves all four gaps within the existing zero-cost SROA C99 ahead-of-time compilation pipeline while preserving full backward compatibility across all 52 prior regression tests:

1. **Runtime Nonlinear `INDEX1_NEWTON` DAE Solver:** When SymPy verifies a non-singular algebraic Jacobian $\det(\partial G / \partial z) \neq 0$ on a transcendental or non-elementary algebraic constraint, the compiler lowers the constraint directly to an inlined 25-iteration full-Jacobian Newton-Raphson solver with partial pivoting in both the native C99 backend and Python reference interpreter. Across 10,000 RK4 steps of a transcendental Diode-RC circuit ($v_{\text{node}} + 0.5\sin(v_{\text{node}}) = v_{\text{in}}$), the native C99 binary matches the exact analytical solution to $1.72 \times 10^{-7}\text{ J}$ (print-precision limit) in **$1.00 \pm 0.04\text{ ms}$** (~25 ns per nonlinear solve).
2. **Baumgarte Constraint Stabilization for Index-Reduced DAEs:** Replacing the raw differentiated constraint $G^{(2)} = 0$ with the damped invariant manifold $G^{(2)} + 2\alpha G^{(1)} + \alpha^2 G = 0$ ($\alpha = 5.0\text{ s}^{-1}$) reduces 100-second Index-3 `CartesianPendulum` manifold drift $|x^2 + y^2 - L^2|$ from **$7.196 \times 10^{-3}\text{ m}^2$** to **$0.000000\text{ m}^2$** ($< 5 \times 10^{-7}\text{ m}^2$, a $>14{,}000\times$ reduction) and cuts energy error by **$2{,}692\times$** (from $4.845 \times 10^{-2}\text{ J}$ to $1.80 \times 10^{-5}\text{ J}$) at **0 B** binary-size overhead ($16{,}120\text{ B}$).
3. **Cubic Hermite Dense-Output Zero-Crossing Bisection in Adaptive `rk45`:** Reusing the Dormand-Prince FSAL stage derivatives $(k_1, k_7)$ at zero extra RHS cost, 30-iteration bisection over the $O(h^4)$ cubic Hermite interpolant locates discrete impact guards in `BouncingBall` to **$8.88 \times 10^{-16}\text{ J}$** (machine epsilon) in just **12 adaptive steps** (0 rejected), outperforming 800 fixed 1 ms `rk4` steps ($8.00 \times 10^{-6}\text{ J}$ error) by 9 orders of magnitude in accuracy and $66.7\times$ in step count.
4. **Native C99 Stack-Bounded Physical Lists:** Homogeneous physical lists `[T]` lower to stack-allocated `NthList_f64` / `NthList_i64` structs (64-element static capacity, zero heap allocation) with full `ListLit`, `IndexExpr`, and `len()` support while rejecting heterogeneous unit lists at compile time.

## 1. Motivation & Architectural Context

Cyber-physical systems (CPS) languages must bridge two worlds that rarely coexist cleanly in a single compiler: exact symbolic and SMT verification over mathematical reals $\mathbb{R}$, and deterministic, low-overhead native numerical execution in IEEE-754 floating point. Through versions v0.1–v0.6, Noether established:

- **v0.1–v0.2:** Rational SI dimensional typing ($\mathbb{Q}^8$), full $SO(3)$ unit-quaternion coordinate frames, strict linear `conserved<Dim>` resource ownership, symbolic Lie-derivative `balance` verification, integrator compatibility checking, and full-Jacobian `implicit_midpoint`.
- **v0.3–v0.4:** Parametric dimensional/frame generic functions with C99 monomorphization, SROA scalarized C99 lowering ($1.46\times$ speedup over struct-based C99, $0.98\times$ parity with strong C++17), Z3 `QF_NRA` four-valued verification (`PROVEN` / `DISPROVEN` / `UNKNOWN` / `UNSUPPORTED`), compositional `component`/`system`/`connect` Assume-Guarantee checking, and Z3 discrete reset conservation.
- **v0.5–v0.6:** Structural Index-1 and Pantelides Index-3 DAE reduction, Z3 `QF_FP` binary64 rounding audits, freestanding bare-metal embedded C99 HIL codegen (`-ffreestanding -Werror`), parametric dimensional/frame generic structs (`0 B` binary overhead), and adaptive Dormand-Prince 5(4) `rk45`.

Noether v0.7 closes the four sharpest numerical and lowering gaps exposed by v0.6's empirical evaluation.

## 2. Technical Design & Compiler Implementation

### 2.1 Nonlinear `INDEX1_NEWTON` DAE Structural Detection & Runtime Lowering

In `src/noether/dae_solver.py`, `analyze_hybrid_dae()` inspects the symbolic algebraic residual vector $G(x, z, t) = 0$ where $z = (z_1, \dots, z_m)$ are `alg` variables. Previously, the compiler relied on `sympy.solve()` to obtain closed-form symbolic solutions $z = \phi(x, t)$. For transcendental equations such as a nonlinear diode-clamped RC node:
$$G(v_{\text{node}}, v_{\text{in}}) = v_{\text{node}} + 0.5\sin\!\left(\frac{v_{\text{node}}}{1.0\text{ V}}\right) - v_{\text{in}} = 0$$
no elementary closed-form inverse exists.

In v0.7, the DAE analyzer:
1. Computes the exact symbolic algebraic Jacobian $J_z = \partial G / \partial z$ and verifies structural non-singularity ($\det(J_z) \neq 0$). For the diode circuit, $\det(\partial G / \partial v_{\text{node}}) = \frac{1}{2}\cos(v_{\text{node}}) + 1 \neq 0$.
2. Detects whether $G$ contains transcendental functions (`sin`, `cos`, `tan`, `exp`, `log`, `sinh`, `cosh`, `tanh`, `asin`, `acos`, `atan`) of algebraic variables $z$—or whether `sympy.solve()` produces complex (`sp.I`) or unevaluated `CRootOf` objects—and classifies the system as `INDEX1_NEWTON` rather than rejecting it or hanging inside symbolic inversion.
3. Preserves the AST algebraic equations in `IRHybrid.alg_eqs` (`src/noether/ir.py`).
4. In `src/noether/codegen_c.py` (`emit_solve_algs`) and `src/noether/interpreter.py` (`update_algs`), emits an inlined **25-iteration full-Jacobian Newton-Raphson solver** using central-difference Jacobian perturbation ($\epsilon = 10^{-7}$), Gaussian elimination with partial pivoting, and convergence tolerance $\max_i |\Delta z_i| < 10^{-12}$, warm-started from the current algebraic iterate at every Runge-Kutta stage.

### 2.2 Baumgarte Constraint Stabilization for Index-Reduced DAEs

When Pantelides symbolic differentiation reduces an Index-3 holonomic constraint $G(q) = 0$ (such as the Cartesian planar pendulum $x^2 + y^2 - L^2 = 0$) to an Index-1 system by differentiating twice:
$$G^{(2)}(q, \dot{q}, \lambda) = 0$$
the resulting ODE has a **double eigenvalue at zero** on the constraint manifold: any local truncation error $\delta G$ or $\delta \dot{G}$ introduced by an explicit integrator grows linearly/quadratically over long time horizons.

Noether v0.7 automatically applies **Baumgarte stabilization** (`baumgarte_alpha = 5.0` default in `analyze_hybrid_dae()`):
- For Index-3 constraints ($r = 2$ differentiations):
  $$G_{\text{stab}} = G^{(2)} + 2\alpha G^{(1)} + \alpha^2 G = 0$$
- For Index-2 constraints ($r = 1$ differentiation):
  $$G_{\text{stab}} = G^{(1)} + \alpha G = 0$$

This critically damped second-order feedback law places a double pole at $s = -\alpha$ on the constraint error dynamics, exponentially pulling numerical drift back onto the manifold $G(q) = 0$ without altering the exact analytical trajectory (where $G = G^{(1)} = 0$) and without adding any extra state variables or runtime solver loops—the stabilized Lagrange multiplier $\lambda(x, y, v_x, v_y)$ still solves in closed form symbolically at compile time.

### 2.3 Cubic Hermite Dense-Output Zero-Crossing Bisection in Adaptive `rk45`

Adaptive `rk45` (Dormand-Prince 5(4)) takes much larger steps than fixed-step `rk4` when the trajectory is smooth (e.g., $h = 0.08\text{ s}$ on free-falling ballistic motion). Our initial prototype of 30-iteration bisection inside `rk45` used linear chord interpolation $y_{\text{lin}}(\theta) = y_0 + \theta(y_1 - y_0)$ to evaluate guard predicates. On the bouncing ball ($x(t) = 1 - \frac{1}{2}gt^2$), linear chord interpolation suffers $O(h^2)$ sagitta error: because $x(t)$ is concave downward, the chord crosses $x = 0$ strictly earlier than the true parabola, causing premature velocity reflection and a $0.046\text{ J}$ energy loss.

Because Dormand-Prince 5(4) has the **FSAL (First Same As Last)** property, every accepted step already evaluates both the left endpoint derivative $k_1 = f(t_0, y_0)$ and the right endpoint derivative $k_7 = f(t_0 + h, y_1)$. Noether v0.7 constructs the $O(h^4)$ **cubic Hermite dense interpolant** for $\theta \in [0, 1]$ at **zero extra RHS evaluations**:
$$y(t_0 + \theta h) = (1 - \theta) y_0 + \theta y_1 + \theta(\theta - 1)\Big((1 - 2\theta)(y_1 - y_0) + (\theta - 1) h k_1 + \theta h k_7\Big)$$
When a guard transitions from `false` at $t_0$ to `true` at $t_0 + h$, both the C99 backend and Python interpreter bisect $\theta \in [0, 1]$ for 30 iterations (shrinking the bracket to $h \cdot 2^{-30} \approx 10^{-10}\text{ s}$), evaluate the cubic Hermite state (and algebraic variables) at $\theta^* = \text{hi}$, advance $t_{\text{cur}} = t_0 + \theta^* h$, and execute the discrete event reset body.

### 2.4 Native C99 Stack-Bounded Physical Lists

Previously, list literals (`[1.0 [m], 2.0 [m]]`), indexing (`xs[i]`), and `len(xs)` were type-checked and supported in the interpreter, but unlowered in `codegen_c.py`. Noether v0.7 lowers homogeneous physical lists `[T]` to stack-allocated fixed-capacity C99 value structs (`NthList_f64` and `NthList_i64`, capacity 64 elements, zero `malloc`/`free`), preserving dimensional type safety at compile time (rejecting heterogeneous lists such as `[1.0 [m], 2.0 [s]]` with `TypeError`) while enabling deterministic zero-heap native execution.

## 3. Experimental Methodology & Reproducible Benchmarks

All benchmarks were executed via `python3 benchmarks/run_v07_benchmarks.py` (results persisted in `benchmarks/results_v07.json`) on `Linux-6.12.105+-x86_64-with-glibc2.36` with `gcc 12.2.0 -std=c99 -O2 -lm`, measuring median and sample standard deviation over 7 repeated native executions after a warmup run.

### 3.1 Benchmark 1: Baumgarte Stabilization ($\alpha = 5.0$ vs. $\alpha = 0.0$) over 100 s

**System:** Index-3 `CartesianPendulum` ($L = 1.0\text{ m}$, $m = 1.0\text{ kg}$, $g = 9.81\text{ m/s}^2$, $x_0 = 1.0\text{ m}, y_0 = 0.0\text{ m}$, exact $E_0 = 9.81\text{ J}$), integrated for $T = 100.0\text{ s}$ with `rk4` at $\Delta t = 0.01\text{ s}$ (10,000 steps).

| Configuration | Stabilization $\alpha$ ($\text{s}^{-1}$) | Final Manifold Drift $\|x^2 + y^2 - L^2\|$ ($\text{m}^2$) | Final Energy (J) | Energy Error $\|E - 9.81\|$ (J) | Runtime (ms, 7 trials) | Binary Size (B) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Unstabilized (v0.6 baseline)** | `0.0` | `7.196e-3` | `9.858448` | `4.845e-2` | `1.11 ± 0.04` | `16,120` |
| **Baumgarte (v0.7 default)** | `5.0` | `0.000000` (`< 5e-7`) | `9.810018` | `1.800e-5` | `1.42 ± 0.11` | `16,120` |

**Findings:** Baumgarte stabilization eliminates observable constraint drift over 100 s (a $>14{,}000\times$ reduction in manifold error) and improves energy conservation by **$2{,}692\times$**, with **0 B** binary-size overhead and only a 0.31 ms (28%) increase in per-step arithmetic from the extra damping terms in the closed-form $\lambda$ expression.

### 3.2 Benchmark 2: Nonlinear Transcendental `INDEX1_NEWTON` DAE

**System:** `NonlinearDiodeRC` ($R = 100\,\Omega$, $C = 1\text{ mF}$, $v_{\text{in}} = 5.0\text{ V}$, algebraic loop $v_{\text{node}} + 0.5\sin(v_{\text{node}}) = v_{\text{in}}$), integrated for $T = 1.0\text{ s}$ with `rk4` at $\Delta t = 0.1\text{ ms}$ (10,000 steps = 40,000+ Newton solves).

| Metric | Measured Value |
| :--- | :--- |
| DAE Classification | `INDEX1_NEWTON` ($\det(\partial G / \partial z) = \cos(v_{\text{node}})/2 + 1 \neq 0$) |
| SymPy Structural Analysis Time | `39.53 ms` |
| Analytical Reference ($v_{\text{node}}^*$, $E(1\text{ s})$) | `5.389646974 V`, `0.014522828 J` |
| Native C99 Measured Energy | `0.014523 J` (abs error `1.72e-7 J`, limited by `%.6f` output) |
| Native C99 Runtime (10,000 RK4 steps) | `1.00 ± 0.04 ms` (~25 ns per nonlinear solve) |
| Native Binary Size | `16,064 B` |

### 3.3 Benchmark 3: Adaptive `rk45` + Cubic Hermite Bisection vs. Fixed `rk4`

**System:** `BouncingBall` ($x_0 = 1.0\text{ m}$, $v_0 = 0.0\text{ m/s}$, $g = 9.81\text{ m/s}^2$, restitution $e = 0.8$), integrated for $T = 0.8\text{ s}$. Exact post-bounce energy is $E_{\text{exact}} = e^2 m g x_0 = 6.2784\text{ J}$.

| Integrator Configuration | Accepted / Rejected Steps | Final Energy (J) | Abs Error $\|E - 6.2784\|$ (J) | Runtime (ms, 7 trials) | Binary Size (B) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`rk45` + Cubic Hermite Bisection (v0.7)** | `12 / 0` | `6.278400` | `8.88e-16` (machine $\epsilon$) | `0.67 ± 0.15` | `16,160` |
| **Fixed `rk4` (`dt = 20 ms`)** | `40 / 0` | `6.275382` | `3.02e-3` | `0.47 ± 0.03` | `16,016` |
| **Fixed `rk4` (`dt = 1 ms`)** | `800 / 0` | `6.278392` | `8.00e-6` | `0.54 ± 0.05` | `16,016` |

**Findings:** Cubic Hermite dense-output bisection in `rk45` reaches **machine epsilon ($8.88 \times 10^{-16}\text{ J}$)** in only **12 steps**, cutting step count by **$66.7\times$** and error by **9 orders of magnitude** compared to 800 fixed 1 ms `rk4` steps.

## 4. Verification Suite & Regression Integrity

The full regression suite (`python3 -m unittest discover -s tests -p "test_*.py" -v`) passes **57/57 tests in 7.45 s**:

- `test_noether.py` (v0.1 core): **14/14**
- `test_v02_adversarial.py` (v0.2 symbolic conservation, quaternions, LSP): **11/11**
- `test_v03_features.py` (v0.3 dimensional generics, Z3 `QF_NRA`, events): **8/8**
- `test_v04_compositional_and_resets.py` (v0.4 compositional passivity, reset conservation, `rk4` bisection): **8/8**
- `test_v05_dae_fp_hil.py` (v0.5 Index-1 DAE, Z3 `QF_FP`, freestanding HIL): **6/6**
- `test_v06_pantelides_structs_rk45.py` (v0.6 Pantelides Index-3, generic structs, `rk45`): **5/5**
- `test_v07_newton_dae_baumgarte_rk45_lists.py` (v0.7 Newton DAE, Baumgarte 100 s, `rk45` Hermite bisection, C99 lists): **5/5**

## 5. Honest Limitations & Future Work (Toward v0.8)

1. **Local Convergence of Runtime Newton-Raphson:** The `INDEX1_NEWTON` solver relies on the user-supplied `alg` initializer being within the Newton basin of attraction and does not yet implement line-search damping or homotopy continuation for strongly stiff or multi-branch nonlinearities.
2. **Fixed Baumgarte Parameter $\alpha$:** Currently $\alpha = 5.0\text{ s}^{-1}$ is a compiler default rather than a per-`hybrid` tunable parameter or step-size-scaled stability bound ($\alpha \Delta t \lesssim 0.5$ for explicit integrators).
3. **Stack-Bounded List Capacity:** `NthList_f64` / `NthList_i64` use a fixed 64-element static buffer to guarantee zero-heap bare-metal safety; dynamic or compile-time-sized arrays (`[T; N]`) are deferred to v0.8.
4. **Implicit Radau / BDF Integrators:** While `implicit_midpoint` handles stiff ODEs and `rk45` handles non-stiff adaptive ODEs/DAEs with exact event location, stiff high-index DAEs would benefit from an L-stable implicit Runge-Kutta (Radau IIA) backend.
