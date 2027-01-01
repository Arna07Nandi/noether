# Noether v0.5: Index-1 DAE Structural Verification, Ideal-Real vs. IEEE-754 Floating-Point Gap Analysis, and Freestanding Bare-Metal Embedded HIL Compilation

*Technical Research Paper — Independent Programming Language Research Laboratory (v0.5, December 2026)*

## Abstract
Deploying verified cyber-physical models onto real engineering hardware exposes three remaining barriers beyond v0.4's compositional and hybrid-reset guarantees: (1) physical networks naturally form **Differential-Algebraic Equations (DAEs)** via Kirchhoff/kinematic constraints rather than pure explicit ODEs; (2) SMT proofs over ideal reals ($\mathbb{R}$) can diverge from **IEEE-754 finite-precision execution**; and (3) real-time microcontrollers require **freestanding `no_std` C99** without `stdio`, `malloc`, or `exit()`. We present **Noether v0.5**, implementing: (i) first-class `alg` variables and `eq` algebraic equations with symbolic Jacobian nonsingularity verification ($\det(\partial G / \partial z) \neq 0$, rejecting structurally singular / Index $\ge 2$ DAEs statically) and closed-form Index-1 algebraic elimination; (ii) an empirical multi-precision (`float32`, `float64`, `-ffast-math`, 80-bit `long double`) and **Z3 `QF_FP` (IEEE-754 binary64)** verification gap analyzer; and (iii) a `--target embedded` freestanding C99 Hardware-in-the-Loop (HIL) code generator verified with `gcc -std=c99 -O2 -Wall -Wextra -Werror -ffreestanding -c`. Across **47/47 passing tests**, Noether v0.5 resolves an Index-1 constrained RC network in `149.93 ms` to exact steady-state energy (`0.018000 J`), proves kinetic energy non-negativity directly in Z3 `QF_FP` (`723.86 ms`), quantifies the $9.07 \times 10^{-16}$ binary64 vs. $7.01 \times 10^{-7}$ binary32 drift against 80-bit extended precision, and compiles the compositional robot controller to a **3,824-byte freestanding `.o` object**.

## 1. Index-1 DAE Structural Verification & Lowering (`dae_solver.py`)
Electrical circuits (KCL/KVL node equations) and constrained mechanisms introduce algebraic variables $z$ governed by $0 = G(x, z, u)$ coupled to $\dot{x} = f(x, z, u)$. Noether v0.5 adds `alg` declarations and `eq lhs == rhs;` inside `hybrid` blocks:
- **Dimensional Soundness:** `lhs` and `rhs` must match in $\mathbb{Q}^8$ (`DimensionMismatchError` otherwise).
- **Structural Nonsingularity (Pantelides Index-1 Check):** The compiler checks squareness ($|z| = |G|$) and computes $\det(\partial G / \partial z)$ symbolically. If $\det(\partial G / \partial z) \equiv 0$, compilation fails with `DAESingularityError`.
- **Zero-Cost Closed-Form Elimination:** When `sp.solve` yields a unique closed-form expression $z = g_{\text{sol}}(x, u)$, Noether lowers $z$ directly into scalarized C99 RK4 substages with zero runtime linear-solver overhead. On `v05_dae_rc_divider.nth` (Kirchhoff node $v_{\text{node}}$ coupled to capacitor $v_{\text{cap}}$), analysis completes in `149.93 ms` and reproduces exact analytical steady-state energy (`0.018000 J`) identically in interpreter and native C99.

## 2. Ideal-Real vs. IEEE-754 Floating-Point Gap Analysis (`fp_analyzer.py`, `benchmarks/run_v05_benchmarks.py`)
All prior SMT proofs in Noether v0.3–v0.4 operated over ideal mathematical reals (`QF_NRA`). To quantify the gap to actual hardware execution, v0.5 conducts two reproducible experiments on Linux `x86_64`, `gcc 12.2.0`:

### A. Z3 `QF_FP` (IEEE-754 Binary64) Bit-Blasted Verification
| Physical Property | Ideal-Real (`QF_NRA`) | IEEE-754 Binary64 (`QF_FP`) | Latency |
|---|---|---|---|
| Kinetic Energy Non-Negativity ($0.5 m v^2 \ge 0$ for finite $m \ge 0, v$) | `PROVEN` | **`PROVEN (QF_FP)`** | `723.86 ms` |
| Exact `split()` Identity: $(e \cdot r) + (e \cdot (1 - r)) == e$ | `PROVEN` | **`UNKNOWN` (2000 ms timeout)** | `2070.22 ms` |

*Insight:* Bit-blasted `QF_FP` succeeds on sign/monotonicity invariants (`723.86 ms`) but times out on 64-bit algebraic identities—reinforcing why Noether's 4-valued discipline strictly preserves `UNKNOWN` and pairs ideal-real `QF_NRA` proofs with empirical precision sensitivity analysis.

### B. Multi-Precision Sensitivity on Electromechanical Manipulator (10,000 RK4 Steps)
| Precision / Compiler Flags | Final Hamiltonian $H$ (J) | Abs Error vs 80-bit Ref | Rel Error vs 80-bit Ref |
|---|---|---|---|
| `long double` (80-bit x87 reference, `-O2`) | `1.224167204353738` | `0.0` | `0.0` |
| `float64` (IEEE-754 binary64, `-O2`) | `1.224167204353739` | `1.11 × 10⁻¹⁵` | **`9.07 × 10⁻¹⁶`** |
| `float64` (`-O2 -ffast-math`) | `1.224167204353739` | `1.11 × 10⁻¹⁵` | `9.07 × 10⁻¹⁶` |
| `float32` (IEEE-754 binary32, `-O2`) | `1.224168062210083` | `8.58 × 10⁻⁷` | **`7.01 × 10⁻⁷`** |

Switching from binary64 to binary32 increases numerical energy drift by ~9 orders of magnitude ($7.01 \times 10^{-7}$ vs $9.07 \times 10^{-16}$), justifying Noether's default `double` erasure for verified control loops.

## 3. Bare-Metal Freestanding Embedded C99 HIL Target (`--target embedded`)
`noether build --target embedded` emits pure freestanding C99 (`<stdint.h>`, `<stdbool.h>`, `<math.h>` only—zero `<stdio.h>`, zero `malloc`, zero `exit()`) with explicit `nth_hil_<H>_init(&ctx)` and `nth_hil_<H>_step(&ctx, dt) -> NthHilStatus` (`OK`, `INVARIANT_ERR`, `BALANCE_ERR`).
- Compiled `v04_compositional_robot.nth` (`CoupledRobotDrive`, including monomorphized `clamp_sym<D>` generics) into **`108` lines** of freestanding C99.
- Passed **`gcc -std=c99 -O2 -Wall -Wextra -Werror -ffreestanding -c`** with zero warnings, producing a **`3,824-byte`** `.o` object file, and executed cleanly inside a closed-loop HIL test harness (`test_06`).

## 4. Cumulative Verification Progress (v0.1 → v0.5)
Across 5 iterative releases (v0.1: 14 tests → v0.2: 25 tests → v0.3: 33 tests → v0.4: 41 tests → **v0.5: 47/47 passing tests**), Noether now unifies rational SI dimensions, $SO(3)/SE(3)$ frames, strict linear ownership, parametric generics, symbolic Lie-derivative conservation, Index-1 DAE verification, compositional Port-Hamiltonian + Z3 Assume-Guarantee checking, continuous zero-crossing bisection, Z3 reset-conservation proofs, `QF_FP` gap auditing, SROA native C99 (0.98× C++17 parity), and freestanding bare-metal embedded HIL compilation.

## 5. Honest Remaining Limitations
Higher-index DAE differentiation (Pantelides index reduction for Index $\ge 2$ mechanical constraints), generic structs/containers, adaptive stiff solvers (Radau/BDF), hardware-specific microcontroller deployment tests (STM32/RP2040), and automated floating-point roundoff bound synthesis (FPTaylor/Gappa) remain open directions for v0.6+.
