# Noether v1.0: Physical-Contract Typing with Zero-Cost Hybrid C99 Lowering — CSE Analytical Jacobians, Verified Physical Standard Libraries, and Unified CPS Toolchain

**Research Lab Capstone Paper — Noether Cyber-Physical Systems Programming Language (`v1.0.0`)**  
**Artifact Suite:** `noether-v1.0` (73/73 automated tests passing; 473/473 cumulative tests across v0.1–v1.0; reproducible benchmark suite `benchmarks/run_v10_benchmarks.py`)  
**Environment:** `Linux-6.12.105+-x86_64-with-glibc2.36`, `Python 3.11.2`, `gcc (Debian 12.2.0-14+deb12u1) 12.2.0`, `SymPy 1.13.3`, `Z3 5.5.0`

## Abstract

Noether (`v1.0.0`) is a statically-typed, ahead-of-time compiled programming language for cyber-physical systems (CPS) built around **Physical-Contract Typing with Zero-Cost Hybrid Lowering**. Across ten iterative research releases (`v0.1` through `v1.0`), Noether integrates rational SI dimensional algebra ($\mathbb{Q}^8$), nominal 3D $SO(3)$ unit-quaternion coordinate frames, strict linear `conserved<Dim>` resource ownership, symbolic Lie-derivative conservation proofs, Z3 `QF_NRA` and `QF_FP` formal verification, compositional Port-Hamiltonian Assume-Guarantee checking, Pantelides Index-3 to Index-1 DAE reduction with tunable Baumgarte stabilization, Armijo damped Newton lowering for transcendental algebraic loops, six numerical integrators (`rk4`, `rk45`, `symplectic`, `implicit_midpoint`, `radau`, `radau_adaptive`) with dense-output zero-crossing bisection, and freestanding bare-metal embedded C99 HIL compilation.

Noether v1.0 consolidates this architecture into a complete, turnkey engineering toolchain with three capstone additions and a full 10-version audit:

1. **SymPy Common Subexpression Elimination (CSE) for Analytical Jacobians (`jacobian.py`, `codegen_c.py`):** Extracts shared algebraic subexpressions (`sp.cse`) across all $n^2$ entries of the compile-time analytical Jacobian $J = \partial f / \partial y$ before C99 emission. On a 5,000-step 4-state nonlinear Index-3 `CartesianPendulum`, 19 CSE temporaries shrink emitted Jacobian C99 code by **`2.23×`** (`1,278` → `572` characters), delivering **`1.34×`** native speedup on `radau` (`5.48 ± 0.04 ms` vs. `7.35 ± 0.28 ms` FD, with a **56 B smaller binary** `28,568 B` vs. `28,624 B`) and **`1.18×`** speedup on `implicit_midpoint` (`1.95 ± 0.12 ms` vs. `2.30 ± 0.08 ms`).
2. **Verified Standard Physical Libraries (`std::mechanics`, `std::circuits`, `std::control`):** Ships dimensionally-checked classical mechanics, electrical circuit, and parametric-generic control modules resolved automatically from `stdlib/std/`. Across 100,000 loop iterations invoking `std::mechanics::kinetic_energy` and monomorphized `std::control::euler_step<m>`, native C99 incurs **0 B binary overhead** (`16,008 B` vs. `16,008 B` hand-inlined) and matches hand-inlined speed (`0.54 ms` vs. `0.58 ms`).
3. **Unified CLI Toolchain (`noether version`, `noether test`, `noether bench`) & Complete 10-Version Audit:** Every `.py` file across all 10 versioned directories (`v0.1`–`v1.0`, **298 `.py` files**) byte-compiles with **0 syntax errors**, and **473/473** cumulative automated tests pass across every release (`73/73` in `v1.0`).

## 1. The v0.1 → v1.0 Architectural Evolution

| Release | Core Research & Compiler Milestone | Tests |
| :---: | :--- | :---: |
| **`v0.1`** | 8-tuple SI dimensions, nominal 3D frames, linear `conserved<Dim>`, Port-Hamiltonian ports, hybrid `der`/`tick`, C99 AOT + interpreter | `14` |
| **`v0.2`** | Rational SI dims ($\mathbb{Q}^8$), $SO(3)$ quaternions, symbolic Lie-derivative `balance` proofs, integrator checks, `implicit_midpoint`, JSON-RPC 2.0 LSP | `25` |
| **`v0.3`** | Parametric dimensional/frame generic functions + monomorphization, SROA C99 backend (`1.46×` speedup, `0.98×` C++17 parity), Z3 `QF_NRA` 4-valued verifier, guarded `on` events | `33` |
| **`v0.4`** | Compositional `component`/`system`/`connect` passivity + Z3 Assume-Guarantee entailment, Z3 discrete reset conservation, `rk4` 30-iter zero-crossing bisection, x86_64 asm audit | `41` |
| **`v0.5`** | Index-1 DAE structural verification (`alg`, `eq`), Z3 `QF_FP` binary64 rounding audit, freestanding bare-metal embedded HIL C99 (`-ffreestanding -Werror`, `3,824 B`) | `47` |
| **`v0.6`** | Pantelides symbolic Index-3 → Index-1 DAE reduction, parametric dimensional/frame generic structs (`0 B` overhead), adaptive Dormand-Prince 5(4) `rk45` | `52` |
| **`v0.7`** | Nonlinear transcendental `INDEX1_NEWTON` runtime solver, Baumgarte stabilization (`>14,000×` drift drop over 100 s), `rk45` cubic Hermite event bisection (`8.88e-16 J` error), C99 stack lists | `57` |
| **`v0.8`** | L-stable 2-stage 3rd-order Radau IIA (`"radau"`), Armijo damped backtracking Newton + `exp()`, fixed-size physical arrays `[T; N]` (`16.25×` stack reduction), tunable `baumgarte = <alpha>;` | `63` |
| **`v0.9`** | Compile-time symbolic analytical Jacobians (`_FastC99Printer`), adaptive L-stable `"radau_adaptive"` (`5.1×` fewer steps than `rk45`), Radau degree-2 collocation event bisection | `68` |
| **`v1.0`** | SymPy CSE analytical Jacobians (`2.23×` smaller Jacobian C99), verified `std::mechanics` / `std::circuits` / `std::control` (`0 B` overhead), unified CLI (`test`/`bench`/`version`) | `73` |

## 2. Reproducible v1.0 Benchmarks (`benchmarks/results_v10.json`)

Executed via `./bin/noether bench` (`gcc 12.2.0 -std=c99 -O2 -lm`, 7 trials after warmup):

### 2.1 Benchmark 1: SymPy CSE Analytical Jacobian vs. Finite-Difference (Index-3 `CartesianPendulum`, 5,000 Steps)

| Integrator | CSE Temps | Raw → CSE Jac Chars | Code Reduction | CSE Runtime (ms) | FD Runtime (ms) | Speedup | Binary (CSE / FD, B) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`radau`** | `19` | `1,278` → `572` | **`2.23×`** | `5.48 ± 0.04` | `7.35 ± 0.28` | **`1.34×`** | `28,568` / `28,624` |
| **`implicit_midpoint`** | `19` | `1,278` → `572` | **`2.23×`** | `1.95 ± 0.12` | `2.30 ± 0.08` | **`1.18×`** | `32,664` / `28,624` |

### 2.2 Benchmark 2: Zero-Cost Standard Library Abstraction (`std::mechanics` + `std::control`, 100,000 Iterations)

| Configuration | Output (`J`, `m`) | Runtime (ms, 7 trials) | Binary Size (B) | Overhead |
| :--- | :---: | :---: | :---: | :---: |
| **Imported `std::mechanics` + `std::control`** | `200000.000000 200.000000` | `0.54` | `16,008` | **`0 B`** |
| **Hand-Inlined Equivalent** | `200000.000000 200.000000` | `0.58` | `16,008` | baseline |

## 3. Conclusion

Noether v1.0 demonstrates that physical laws—SI dimensional consistency, 3D frame integrity, linear conservation, Lie-derivative energy balance, SMT passivity/invariance, and DAE constraint manifolds—can be promoted from external documentation and runtime assertions into first-class compiler semantics while compiling down to deterministic, zero-heap, C99-speed native machine code.
