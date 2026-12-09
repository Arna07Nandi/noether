# Noether v0.8: L-Stable Radau IIA Stiff Integration, Armijo Damped Newton DAE Lowering, Compile-Time Fixed-Size Physical Arrays, and Tunable Baumgarte Stabilization

**Research Lab Report — Noether Cyber-Physical Systems Programming Language (`v0.8`)**  
**Artifact Suite:** `noether-v0.8` (63/63 automated tests passing; reproducible benchmark suite `benchmarks/run_v08_benchmarks.py`)  
**Environment:** `Linux-6.12.105+-x86_64-with-glibc2.36`, `Python 3.11.2`, `gcc (Debian 12.2.0-14+deb12u1) 12.2.0`, `SymPy 1.13.3`, `Z3 5.5.0`

## Abstract

Noether v0.7 resolved nonlinear transcendental Index-1 DAEs via runtime Newton-Raphson lowering, stabilized Pantelides Index-3 manifolds with Baumgarte damping, added cubic Hermite dense-output zero-crossing bisection inside adaptive `rk45`, and lowered homogeneous physical lists to stack-bounded C99 structs. Four engineering limitations remained at the boundary of stiff and resource-constrained cyber-physical systems: (1) A-stable `implicit_midpoint` has $R(-\infty) = -1$ and therefore suffers persistent sign-alternating parasitic ringing on ultra-stiff modes ($\lambda \Delta t \ll -1$); (2) undamped Newton-Raphson inside `INDEX1_NEWTON` can overshoot or overflow on strongly exponential algebraic loops such as Shockley diode circuits started far from the root; (3) the Baumgarte damping gain $\alpha$ was hard-coded at $5.0\text{ s}^{-1}$ with no per-`hybrid` tuning or explicit-step stability warning; and (4) 64-element stack lists (`NthList_f64`, 520 B) wasted stack memory for small fixed-length physical vectors and lacked static length and bounds checking.

Noether v0.8 addresses all four limitations across the parser, static type/verification layer, Python reference interpreter, and native SROA C99 backend while maintaining 100% backward compatibility across all 57 prior tests (63/63 total passing):

1. **L-Stable 2-Stage 3rd-Order Radau IIA Integrator (`"radau"`):** Lowers to a coupled $2n \times 2n$ full-Jacobian Newton solver (stiffly accurate: $y_{n+1} = Y_2$, $R(-\infty) = 0$) with stage-level algebraic DAE evaluation. On an ultra-stiff RC circuit ($\lambda \Delta t = -100$, $E_0 = 0.005\text{ J}$, exact $E(0.1\text{ s}) = 0\text{ J}$), explicit `rk4` blows up to $5.63 \times 10^{129}\text{ J}$ and A-stable `implicit_midpoint` retains **`44.92%`** (`0.002246 J`) parasitic ringing, whereas L-stable `radau` damps cleanly to **`0.000000 J`** (`0.0%` parasitic energy) at **0 B** binary overhead (`16,016 B`, `0.50 ± 0.12 ms`). On moderate decay ($\tau = 0.1\text{ s}, \Delta t = 0.02\text{ s}$), 3rd-order `radau` reduces energy error by **$31.1\times$** compared to 2nd-order `implicit_midpoint` (`3.92e-5 J` vs. `1.22e-3 J`).
2. **Armijo Damped Backtracking Newton-Raphson (`INDEX1_NEWTON`) & `exp()` Builtin:** Adds monotonic residual backtracking (up to 10 step halvings with `isfinite()` overflow guards) and dimensionless `exp()` across the type checker, SymPy symbolic engine, interpreter, and C99 backend. On a strongly nonlinear Shockley exponential diode DAE ($v_d + 0.001(e^{v_d / 0.5} - 1) = 5.0\text{ V}$) initialized far from the root at $v_0 = 8.0\text{ V}$, both `rk4` (`0.55 ± 0.08 ms`) and `radau` (`0.59 ± 0.03 ms`) converge to the exact analytical energy (`0.006452 J`, error `1.69e-7 J`, print-precision limit).
3. **Compile-Time Fixed-Size Physical Arrays (`[T; N]`):** Statically enforces exact literal length (`ArrayLengthError`) and constant index bounds (`IndexBoundsError`) at compile time and lowers to on-demand exact-capacity C99 structs (`NthArr_f64_N` / `NthArr_i64_N`), shrinking a 3-element physical gain array from `520 B` to **`32 B`** (**$16.25\times$** stack memory reduction, `0 B` binary overhead).
4. **Per-`hybrid` Tunable `baumgarte = <alpha>;` & Explicit Stability Advisory:** Exposes per-system Baumgarte tuning and emits a compiler warning whenever $\alpha \Delta t > 0.5$ on explicit integrators (`rk4`, `rk45`). A 100-second Index-3 `CartesianPendulum` sweep across $\alpha \in \{0, 2, 5, 10\}$ empirically demonstrates why tuning matters: $\alpha = 2.0\text{ s}^{-1}$ hits the optimal sweet spot (`0.000000 m^2` drift, `1.60e-5 J` energy error — **$3{,}028\times$** lower than unstabilized $\alpha = 0$), whereas over-stiffening to $\alpha = 10.0\text{ s}^{-1}$ increases explicit truncation error to `2.33e-4 J`.

## 1. Technical Design & Compiler Implementation

### 1.1 L-Stable 2-Stage 3rd-Order Radau IIA (`"radau"`)

A-stable symmetric methods such as `implicit_midpoint` ($R(z) = \frac{1 + z/2}{1 - z/2}$) preserve energy on conservative Hamiltonian systems, but satisfy $\lim_{\text{Re}(z) \to -\infty} |R(z)| = 1$: an ultra-stiff dissipative mode with $\lambda \Delta t = -100$ decays by only $|R(-100)| = 49/51 \approx 0.9608$ per step while flipping sign every step.

Noether v0.8 adds the 2-stage, 3rd-order **Radau IIA** implicit Runge-Kutta method (Hairer & Wanner, *Solving ODEs II*) with Butcher tableau:
$$c = \begin{pmatrix} \frac{1}{3} \\ 1 \end{pmatrix}, \qquad A = \begin{pmatrix} \frac{5}{12} & -\frac{1}{12} \\ \frac{3}{4} & \frac{1}{4} \end{pmatrix}, \qquad b^T = \begin{pmatrix} \frac{3}{4} & \frac{1}{4} \end{pmatrix}$$
Its stability function $R(z) = \frac{1 + \frac{1}{3}z}{1 - \frac{2}{3}z + \frac{1}{6}z^2}$ satisfies $\lim_{\text{Re}(z) \to -\infty} R(z) = 0$ (**L-stability**), and because $b^T = e_2^T A$ (**stiff accuracy**), the next step state is directly $y_{n+1} = Y_2$.

Both `src/noether/interpreter.py` and `src/noether/codegen_c.py` (`nth_sim_<H>_radau`) solve the coupled $2n$-dimensional stage residual $R(Y_1, Y_2) = 0$:
$$R_1 = Y_1 - y_0 - \Delta t\!\left(\tfrac{5}{12} f(t + \tfrac{1}{3}\Delta t, Y_1) - \tfrac{1}{12} f(t + \Delta t, Y_2)\right)$$
$$R_2 = Y_2 - y_0 - \Delta t\!\left(\tfrac{3}{4} f(t + \tfrac{1}{3}\Delta t, Y_1) + \tfrac{1}{4} f(t + \Delta t, Y_2)\right)$$
via 15-iteration full-Jacobian Newton-Raphson with finite-difference Jacobian ($\epsilon = 10^{-7}$), partial-pivoting Gaussian elimination, and stage-level algebraic DAE solves (`update_algs` / `emit_solve_algs`). `numerics.py` certifies L-stability in `noether verify`.

### 1.2 Armijo Damped Backtracking Newton & `exp()` Builtin

In `src/noether/interpreter.py` and `src/noether/codegen_c.py`, `INDEX1_NEWTON` now wraps each Newton update $\Delta z$ in an Armijo backtracking loop (up to 10 halvings $\gamma \in \{1, 2^{-1}, \dots, 2^{-9}\}$, 40 outer iterations) that verifies `isfinite()` on trial residuals and accepts the step only when $\|G(z - \gamma \Delta z)\|_\infty < \|G(z)\|_\infty$ (or $< 10^{-12}$). Adding the dimensionless `exp()` builtin across `typechecker.py`, `conservation.py`, `dae_solver.py`, `interpreter.py`, and `codegen_c.py` enables direct modeling of exponential semiconductor and thermal-chemical physics (e.g., Shockley diodes) without leaving Noether's dimensional type system.

### 1.3 Compile-Time Fixed-Size Physical Arrays (`[T; N]`)

- **Syntax & Type Checking (`parser.py`, `typechecker.py`):** `[T; N]` parses positive integer length $N$ into `ListType(elem, fixed_len=N)`. Assigning a literal of mismatched length raises `ArrayLengthError`, and indexing with an out-of-bounds constant integer (`a[3]` on `[m; 3]`) raises `IndexBoundsError` at compile time.
- **Exact-Capacity Zero-Heap C99 Lowering (`ir.py`, `codegen_c.py`):** Fixed-size arrays erase to `arr:<elem>:<N>` and emit on-demand exact-size value structs `typedef struct { double data[N]; int64_t len; } NthArr_f64_N;` (or `int64_t`), eliminating the 64-element padding of `NthList_f64` (`32 B` vs. `520 B` for $N = 3$).

### 1.4 Per-`hybrid` Tunable `baumgarte = <alpha>;` & Stability Advisory

`HybridDecl` now accepts an optional contextual `baumgarte = <float>;` clause (default `5.0`) forwarded directly to `analyze_hybrid_dae(..., baumgarte_alpha=h.baumgarte_alpha)`. When a stabilized DAE is simulated with an explicit integrator (`rk4` or `rk45`) and $\alpha \Delta t > 0.5$, `typechecker.py` appends a stability advisory to `VerificationReport.warnings` recommending a smaller $\Delta t$, smaller $\alpha$, or L-stable `"radau"`.

## 2. Experimental Methodology & Reproducible Benchmarks

All experiments were executed via `python3 benchmarks/run_v08_benchmarks.py` (raw JSON persisted in `benchmarks/results_v08.json`) on `Linux-6.12.105+-x86_64-with-glibc2.36` with `gcc 12.2.0 -std=c99 -O2 -lm`, reporting median and sample standard deviation over 7 repeated native runs after warmup.

### 2.1 Benchmark 1: L-Stable `radau` vs. A-Stable `implicit_midpoint` vs. Explicit `rk4`

**Part A — Ultra-Stiff RC Mode:** $R = 1\,\Omega$, $C = 10^{-4}\text{ F}$ ($\tau = 10^{-4}\text{ s}$), $v_c(0) = 10\text{ V}$ ($E_0 = 0.005\text{ J}$), $T = 0.1\text{ s}$, $\Delta t = 0.01\text{ s}$ ($\lambda \Delta t = -100$, exact $E(0.1\text{ s}) = 0\text{ J}$).

| Integrator | Final Energy (J) | Parasitic Energy Retained (%) | Runtime (ms, 7 trials) | Binary Size (B) |
| :--- | :---: | :---: | :---: | :---: |
| **`radau` (v0.8, L-stable $O(h^3)$)** | `0.000000` | `0.00%` | `0.50 ± 0.12` | `16,016` |
| **`implicit_midpoint` (A-stable $O(h^2)$)** | `0.002246` | `44.92%` | `0.42 ± 0.02` | `16,016` |
| **`rk4` (Explicit $O(h^4)$)** | `5.63e+129` | `1.13e+134%` (blowup) | `0.46 ± 0.03` | `16,016` |

**Part B — Order-of-Accuracy Comparison:** Moderate RC decay ($\tau = 0.1\text{ s}$, $T = 0.2\text{ s}$, $\Delta t = 0.02\text{ s}$, exact $E = 5e^{-4} = 0.091578194\text{ J}$).

| Integrator | Final Energy (J) | Abs Error $\|E - E_{\text{exact}}\|$ (J) | Accuracy Gain | Runtime (ms) |
| :--- | :---: | :---: | :---: | :---: |
| **`radau` ($O(h^3)$)** | `0.091539` | `3.92e-5` | **`31.1×`** | `0.44` |
| **`implicit_midpoint` ($O(h^2)$)** | `0.090358` | `1.22e-3` | `1.0×` | `0.43` |

### 2.2 Benchmark 2: Shockley Exponential Diode DAE (`INDEX1_NEWTON` with Armijo Backtracking)

**System:** $v_d + 0.001(e^{v_d / 0.5} - 1) = 5.0\text{ V}$, initialized far from the true root ($v_d^* = 3.616534656\text{ V}$) at $v_0 = 8.0\text{ V}$ (where $e^{16} \approx 8.89 \times 10^6$), coupled to $R = 100\,\Omega, C = 1\text{ mF}$ over $T = 0.5\text{ s}$, $\Delta t = 0.5\text{ ms}$ (1,000 steps; exact $E(0.5\text{ s}) = 0.006451831\text{ J}$).

| Integrator | DAE Status | Measured Energy (J) | Abs Error (J) | Runtime (ms, 7 trials) | Binary Size (B) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`rk4` + Damped Newton** | `INDEX1_NEWTON` | `0.006452` | `1.69e-7` | `0.55 ± 0.08` | `16,064` |
| **`radau` + Damped Newton** | `INDEX1_NEWTON` | `0.006452` | `1.69e-7` | `0.59 ± 0.03` | `20,160` |

### 2.3 Benchmark 3: Tunable Baumgarte $\alpha$ Sweep (100 s) & Fixed-Size Array Stack Footprint

**Baumgarte Sensitivity Sweep** (`CartesianPendulum`, $T = 100.0\text{ s}$, $\Delta t = 0.01\text{ s}$, 10,000 `rk4` steps, exact $E_0 = 9.81\text{ J}$):

| `baumgarte` $\alpha$ ($\text{s}^{-1}$) | Final Manifold Drift $\|x^2 + y^2 - L^2\|$ ($\text{m}^2$) | Final Energy (J) | Energy Error $\|E - 9.81\|$ (J) | Runtime (ms) |
| :---: | :---: | :---: | :---: | :---: |
| `0.0` (unstabilized) | `7.196e-3` | `9.858448` | `4.845e-2` | `1.09` |
| `2.0` (optimal for $\Delta t = 10\text{ ms}$) | `0.000000` (`< 5e-7`) | `9.810016` | **`1.600e-5`** (`3,028×` better) | `1.26` |
| `5.0` (default) | `0.000000` (`< 5e-7`) | `9.810018` | `1.800e-5` | `1.37` |
| `10.0` (over-stiffened for explicit `rk4`) | `1.000e-6` | `9.810233` | `2.330e-4` | `1.30` |

**Stack Footprint (`[N/m; 3]` vs. `[N/m]`):** Exact-capacity `NthArr_f64_3` occupies **`32 B`** on the stack versus **`520 B`** for 64-element `NthList_f64` (**$16.25\times$** stack reduction) with **0 B** binary-size overhead (`16,016 B` vs. `16,016 B`).

## 3. Verification Suite & Regression Integrity

The full regression suite (`python3 -m unittest discover -s tests -p "test_*.py" -v`) passes **63/63 tests in 8.42 s** across all 8 release test modules (`test_noether.py` 14, `test_v02_adversarial.py` 11, `test_v03_features.py` 8, `test_v04_compositional_and_resets.py` 8, `test_v05_dae_fp_hil.py` 6, `test_v06_pantelides_structs_rk45.py` 5, `test_v07_newton_dae_baumgarte_rk45_lists.py` 5, `test_v08_radau_arrays_baumgarte_damped_newton.py` 6).

## 4. Honest Limitations & Future Work (Toward v0.9)

1. **Dense $O((2n)^3)$ Linear Algebra in `radau`:** The coupled $2n \times 2n$ finite-difference Newton solver is fast for compact CPS models ($n \le 12$), but larger multi-body or PDE-discretized systems would benefit from symbolic analytical Jacobians (already available via SymPy) and sparse LU factorization.
2. **Adaptive Step-Size Control in `radau`:** Currently `"radau"` uses a fixed user-supplied $\Delta t$; adding an embedded 2nd-order error estimator for adaptive stiff integration (Radau IIA(3,2)) and continuous zero-crossing bisection inside `"radau"` is a natural v0.9 step.
3. **Runtime Bounds Checking for Dynamic Indices:** Static `IndexBoundsError` catches out-of-bounds constant indices (`a[3]`) at compile time, while runtime variable indices (`a[i]`) currently rely on loop bounds rather than optional checked indexing or Z3 loop-bound proofs.
