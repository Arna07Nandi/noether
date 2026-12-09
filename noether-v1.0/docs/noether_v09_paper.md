# Noether v0.9: Compile-Time Symbolic Analytical Jacobians, Adaptive L-Stable Radau IIA(3,2), Collocation Event Bisection, and Full v0.1–v0.9 Codebase Audit

**Research Lab Report — Noether Cyber-Physical Systems Programming Language (`v0.9`)**  
**Artifact Suite:** `noether-v0.9` (68/68 automated tests passing; 400/400 cumulative tests across v0.1–v0.9; reproducible benchmark suite `benchmarks/run_v09_benchmarks.py`)  
**Environment:** `Linux-6.12.105+-x86_64-with-glibc2.36`, `Python 3.11.2`, `gcc (Debian 12.2.0-14+deb12u1) 12.2.0`, `SymPy 1.13.3`, `Z3 5.5.0`

## Abstract

Noether v0.8 introduced an L-stable 2-stage 3rd-order Radau IIA integrator (`"radau"`), Armijo damped backtracking Newton for `INDEX1_NEWTON` DAEs, compile-time fixed-size physical arrays (`[T; N]`), and per-`hybrid` tunable Baumgarte stabilization. Three limitations remained in implicit stiff simulation: (1) both `implicit_midpoint` and `radau` assembled Newton Jacobians via $O(n)$ / $O(2n)$ finite-difference RHS perturbations; (2) `"radau"` operated only at a fixed user-supplied step size $\Delta t$; and (3) neither fixed nor adaptive Radau supported continuous zero-crossing event localization.

Noether v0.9 resolves all three limitations and completes a full cross-version codebase audit across all 9 compiler releases (`v0.1`–`v0.9`, 257 `.py` files, 400/400 cumulative tests passing):

1. **Compile-Time Symbolic Analytical Jacobians (`src/noether/jacobian.py`):** Synthesizes exact partial derivatives $J_{ij} = \partial f_i / \partial y_j$ via SymPy (including chain-rule substitution of closed-form index-reduced DAE multipliers) and lowers small integer powers ($u^2, u^3, u^4$) to inline C99 multiplications via `_FastC99Printer`, eliminating `libm` `pow()` calls and finite-difference perturbations. On a 5,000-step 4-state nonlinear Index-3 `CartesianPendulum`, analytical Jacobians accelerate native C99 **`radau` by `1.36×`** (`5.44 ± 0.59 ms` vs. `7.38 ± 0.10 ms`) and **`implicit_midpoint` by `1.19×`** (`1.96 ± 0.04 ms` vs. `2.33 ± 0.04 ms`) with bit-exact identical energy. Systems with implicit `INDEX1_NEWTON` loops fall back cleanly to finite differences.
2. **Adaptive L-Stable Stiff Integrator (`"radau_adaptive"`):** Combines 2-stage 3rd-order Radau IIA with an $O(h^3)$ embedded error estimate $d = h(-\frac{1}{2}f_0 + \frac{3}{4}f_1 - \frac{1}{4}f_2)$ filtered through one L-damped linear solve $(I - h J^{(2)}) e = d$. On a stiff two-timescale RC circuit ($\tau_1 = 10^{-4}\text{ s}, \tau_2 = 1.0\text{ s}, T = 1.0\text{ s}$), `radau_adaptive` finishes in **603 accepted / 3 rejected steps** (`0.59 ± 0.02 ms`, `16,232 B`), cutting accepted steps by **`5.1×`**, rejected steps by **`46.7×`**, and runtime by **`1.58×`** compared to explicit `rk45` (3,078 accepted / 140 rejected, `0.94 ± 0.03 ms`, `20,328 B`).
3. **Exact Degree-2 Radau Collocation Zero-Crossing Bisection:** Evaluates the continuous Radau IIA collocation polynomial through $(0, y_0), (\frac{1}{3}, Y_1), (1, Y_2)$ during 30-iteration event bisection at zero extra RHS cost. On `BouncingBall` ($T = 0.8\text{ s}$, exact $E = 6.2784\text{ J}$), `radau_adaptive` achieves **`0.0` displayed error** (`6.278400 J`) in just **8 accepted steps** (0 rejected, `0.51 ± 0.02 ms`).
4. **Full v0.1–v0.9 Codebase Audit (`audit/full_codebase_audit_v0.1_to_v0.9.md`):** Verified 0 syntax errors across 257 `.py` files and **400/400** passing tests across all 9 versions, while uncovering and fixing a latent `implicit_midpoint` DAE algebraic-update omission and `libm` `pow()` bottleneck.

## 1. Technical Design & Compiler Architecture

### 1.1 Compile-Time Analytical Jacobian Synthesis (`jacobian.py`)

For every `hybrid` declaration without an implicit `INDEX1_NEWTON` loop, `synthesize_analytical_jacobian()` converts each state derivative $f_i(t, y, z)$ into a SymPy expression, substitutes any closed-form DAE solutions $z = \phi(t, y)$ so chain-rule terms $\frac{\partial f_i}{\partial z}\frac{\partial \phi}{\partial y_j}$ are captured exactly, and differentiates symbolically to obtain $J_{ij} = \partial f_i / \partial y_j$.

To avoid the severe inner-loop overhead of `libm`'s `pow(x, 2)` emitted by default `sp.ccode()`, `_FastC99Printer(C99CodePrinter)` expands integer exponents 2, 3, and 4 directly to inline multiplications (`((x)*(x))`, etc.). In `codegen_c.py`, `implicit_midpoint` assembles $A_{ij} = \delta_{ij} - \frac{1}{2} h J_{ij}(t_{\text{mid}}, y_{\text{mid}})$ directly, and 2-stage Radau IIA assembles the coupled $2n \times 2n$ block Jacobian:
$$A = \begin{pmatrix} I - \frac{5}{12} h J^{(1)} & +\frac{1}{12} h J^{(2)} \\ -\frac{3}{4} h J^{(1)} & I - \frac{1}{4} h J^{(2)} \end{pmatrix}$$
with zero perturbed RHS evaluations.

### 1.2 Adaptive L-Stable Radau IIA(3,2) (`"radau_adaptive"`)

To adapt step size safely across stiff multi-timescale transients without exploding as $z = \lambda h \to -\infty$, `"radau_adaptive"` compares the 3rd-order Radau IIA update against the 2nd-order trapezoidal quadrature over $(f_0, f_1, f_2)$:
$$d = h\!\left(-\frac{1}{2} f_0 + \frac{3}{4} f_1 - \frac{1}{4} f_2\right)$$
and applies one L-damped linear filter using the stage-2 Jacobian $J^{(2)}$:
$$(I - h J^{(2)}) \, e = d$$
On the linear test equation $y' = \lambda y$, $e = \frac{-\frac{1}{12} z^3}{(1 - z)(1 - \frac{2}{3}z + \frac{1}{6}z^2)} y_0$, which is $O(h^3)$ as $z \to 0$ (matching the embedded order of Radau IIA(3,2)) and strictly bounded as $z \to -\infty$.

### 1.3 Degree-2 Lagrange Collocation Zero-Crossing Bisection

For both `"radau"` and `"radau_adaptive"`, the continuous stage interpolant through $(t_0, y_0)$, $(t_0 + \frac{1}{3}h, Y_1)$, and $(t_0 + h, Y_2)$:
$$y(t_0 + \theta h) = (1 - 3\theta)(1 - \theta) y_0 + \frac{9}{2}\theta(1 - \theta) Y_1 + \frac{1}{2}\theta(3\theta - 1) Y_2$$
provides $O(h^3)$ dense output at zero extra RHS evaluations, allowing 30-iteration bisection to pinpoint impact guards to $h \cdot 2^{-30}$ precision.

## 2. Experimental Methodology & Reproducible Benchmarks

All benchmarks were executed via `python3 benchmarks/run_v09_benchmarks.py` (`benchmarks/results_v09.json`) on `Linux-6.12.105+-x86_64-with-glibc2.36` with `gcc 12.2.0 -std=c99 -O2 -lm` (7 repeated native trials after warmup).

### 2.1 Benchmark 1: Analytical vs. Finite-Difference Jacobians (4-State Index-3 `CartesianPendulum`, 5,000 Steps)

| Integrator | Jacobian | Synthesis Time (ms) | Analytical Runtime (ms) | FD Runtime (ms) | Speedup | Final Energy (An / FD, J) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`radau`** | `4x4` (10 nnz) | `473.31` | `5.44 ± 0.59` | `7.38 ± 0.10` | **`1.36×`** | `9.803048` / `9.803048` |
| **`implicit_midpoint`** | `4x4` (10 nnz) | `380.21` | `1.96 ± 0.04` | `2.33 ± 0.04` | **`1.19×`** | `9.577493` / `9.577493` |

### 2.2 Benchmark 2: Adaptive Stiff `radau_adaptive` vs. Explicit `rk45` (Two-Timescale RC, $\tau_1 = 10^{-4}\text{ s}, \tau_2 = 1.0\text{ s}$)

| Integrator | Accepted Steps | Rejected Steps | Runtime (ms, 7 trials) | Binary Size (B) |
| :--- | :---: | :---: | :---: | :---: |
| **`radau_adaptive` (v0.9)** | **`603`** | **`3`** | **`0.59 ± 0.02`** | **`16,232`** |
| **`rk45` (Explicit)** | `3,078` | `140` | `0.94 ± 0.03` | `20,328` |
| **`radau` (Fixed 1 ms)** | `1,000` | `0` | `0.77 ± 0.17` | `20,328` |

### 2.3 Benchmark 3: Degree-2 Collocation Zero-Crossing Bisection (`BouncingBall`, Exact $E = 6.2784\text{ J}$)

| Integrator | Accepted / Rejected Steps | Final Energy (J) | Abs Error (J) | Runtime (ms, 7 trials) |
| :--- | :---: | :---: | :---: | :---: |
| **`radau_adaptive` (v0.9)** | **`8 / 0`** | `6.278400` | `0.0` (`< 5e-7`) | `0.51 ± 0.02` |
| **`radau` (Fixed 20 ms)** | `40 / 0` | `6.278400` | `0.0` (`< 5e-7`) | `0.52 ± 0.03` |

## 3. Full v0.1–v0.9 Codebase Audit Summary

Every prior release directory was preserved untouched and independently audited (`audit/full_codebase_audit_v0.1_to_v0.9.md`): **257 `.py` files** byte-compiled with **0 syntax errors**, **400/400 cumulative unit tests** passed across `noether/` (`14`), `noether-v0.2/` (`25`), `noether-v0.3/` (`33`), `noether-v0.4/` (`41`), `noether-v0.5/` (`47`), `noether-v0.6/` (`52`), `noether-v0.7/` (`57`), `noether-v0.8/` (`63`), and `noether-v0.9/` (`68`), and all 8 persisted benchmark JSON files validated cleanly.

## 4. Honest Limitations & Roadmap Toward v1.0

1. **Common Subexpression Elimination (CSE) in Analytical Jacobians:** While `_FastC99Printer` removed `libm` `pow()` calls, large rational derivatives from index-reduced DAEs still repeat subexpressions across matrix entries; applying `sympy.cse()` before C99 emission would further reduce both compile-time code size and runtime FLOPs.
2. **Sparse LU for Large State Vectors:** Dense Gaussian elimination ($O((2n)^3)$) is optimal for $n \le 12$ CPS subsystems, whereas multi-body robots or PDE meshes ($n > 20$) require sparse LU.
3. **Standard Library & Package Ecosystem:** Toward a v1.0 release, bundling verified standard physical libraries (`std.mechanics`, `std.circuits`, `std.control`, `std.frames`) and a unified CLI test/benchmark runner will consolidate v0.1–v0.9 into a turnkey CPS engineering toolchain.
