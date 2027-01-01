# Noether: Physical-Contract Typing with Symbolic Conservation Verification and Zero-Cost Hybrid Lowering

*Technical Research Paper — Independent Programming Language Research Laboratory (v0.2, December 2026)*

## Abstract
Cyber-physical systems (CPS)—including robotic manipulators, electric powertrains, and power electronics—couple continuous physical dynamics with discrete real-time control. Today, engineers encode the same physical system across disconnected tools (Modelica, MATLAB/Simulink, ROS/C++, Python), suffering from unit mismatches, coordinate-frame conflation, silent energy/mass accounting leaks, physically inconsistent differential equations, and misapplied numerical integrators. We present **Noether (v0.2)**, a statically typed, ahead-of-time compiled CPS programming language built around **Physical-Contract Typing**. Noether unifies five decidable static checks: (1) exact rational SI dimensional algebra ($\mathbb{Q}^8$), (2) nominal 3D $SO(3)/SE(3)$ quaternion coordinate frames, (3) strict linear resource ownership (`conserved<Dim>`), (4) Port-Hamiltonian power-conjugate port typing, and (5) **symbolic Lie-derivative verification** of physical conservation contracts ($\mathcal{L}_f H = P_{\text{in}} - P_{\text{out}} - P_{\text{loss}}$) paired with structural integrator compatibility analysis. An explicit Verification Boundary Certificate (`noether verify`) separates compile-time proofs from emitted runtime monitors. On a 15-case adversarial suite, Noether achieves 100% static precision and recall (12/12 bugs caught, 0 false positives) versus 41.7% for a strongly-typed C++17 baseline and 0% for raw C++17 and Python, while lowering to native C99 with 20.7 KB binaries and measured runtime monitoring overhead of 19.93%.

## 1. The Problem
Software for physical machines treats physical quantities as ungrounded floating-point scalars. Even when dimensions or frames are checked via libraries, four deeper failures persist: (i) *linear ownership is not physical conservation*—a program can track ownership of energy tokens while its ODEs create phantom energy; (ii) *integrator misuse*—applying Störmer-Verlet symplectic splitting to velocity-damped systems silently destroys symplecticity; (iii) *verification opacity*—tools blur static guarantees with runtime assertions; and (iv) *multi-tool translation drift* between simulation and embedded control.

## 2. Existing Approaches & Research Gap
- **Dimensional Types:** F# Units of Measure (Kennedy, 2008) and Rust `uom` check SI units statically but omit 3D frames, linear conservation, and continuous ODEs.
- **Frame Checkers:** PhysFrame (Kate et al., ESEC/FSE 2021) statically checks ROS coordinate frames via external analysis but cannot verify physics, units, or conservation.
- **Hybrid & Reactive Languages:** Modelica models acausal DAEs without strict linear ownership or 3D frame types; Zélus (Bourke & Pouzet, 2013) unifies synchronous streams and ODEs without SI units, frames, or Port-Hamiltonian conservation; Lingua Franca (Lohstroh & Lee, 2020) coordinates logical/physical timelines without inspecting target code.
- **Port-Hamiltonian Theory:** van der Schaft & Jeltsema (2014) establish energy (effort × flow = power) as the universal cross-domain invariant, yet no compiled programming language enforces Port-Hamiltonian power balance statically across hybrid plant-and-controller code.

**Novel Contributions vs. Adapted Techniques:** Noether adapts Kennedy's dimensional erasure, Girard's linear logic, Kate et al.'s nominal frames, and Zélus's superdense hybrid separation. Its **distinctive v0.2 research contribution** is integrating *symbolic Lie-derivative conservation verification*, *strict linear ownership*, *structural integrator compatibility*, and an *explicit static-vs-runtime verification boundary* into one AOT-compiled C99 toolchain.

## 3. Core Abstraction & Formal Semantics
1. **Rational Dimensional Algebra:** $\text{Dim} \in \mathbb{Q}^8 = (m, kg, s, A, K, mol, cd, rad)$ with exact `Fraction` exponents and formal radian projection in rotational power (`N*m * rad/s -> W`).
2. **Nominal $SE(3)$ Frames:** `Vec3<D, F>` and unit-quaternion `Transform<A -> B>` enforcing frame equality in vector operations and chain soundness in `compose(B->C, A->B) -> A->C`.
3. **Strict Linear Ownership (`conserved<D>`):** Enforces exact single-use ($\text{use}=1$) across scopes, `if`/`else` branches, loops, and early `return`s (contrasting with Rust's drop-by-default affine types).
4. **Symbolic Lie-Derivative Physical Conservation (`balance`):** For a `hybrid` block with Hamiltonian $H(x)$ and dynamics $\dot{x} = f(x, u)$, the compiler computes $R_{\text{sym}} = \text{simplify}\big(\sum_i \frac{\partial H}{\partial x_i} f_i(x, u) - (P_{\text{in}} - P_{\text{out}} - P_{\text{loss}})\big)$:
   - $R_{\text{sym}} \equiv 0 \implies \text{PROVEN\_STATIC}$
   - $R_{\text{sym}} \neq 0 \implies \text{Compile-time } \texttt{ConservationContractError}$
   - Non-symbolic $\implies \text{RUNTIME\_MONITORED}$ (emits midpoint power-balance residual checks).
5. **Integrator Structural Compatibility:** Analyzes the ODE dependency graph; `"symplectic"` requires $2k$ separable $(q, p)$ states with zero velocity damping; `"implicit_midpoint"` provides an A-stable full-Jacobian Newton solver for stiff ODEs; `"rk4"` serves general non-stiff systems.

## 4. Compiler Implementation
Implemented in 12 modular passes (`lexer`, `parser`, `ast_nodes`, `modules`, `dimensions`, `conservation`, `numerics`, `verification`, `typechecker`, `ir`, `interpreter`, `codegen_c`, plus `lsp_server` for JSON-RPC 2.0 editor diagnostics/hover/definitions). After static verification, physical types erase to flat C99 `double`, `NthVec3`, `NthQuat`, and `NthTransform` structs compiled via `gcc -std=c99 -O2 -lm`.

## 5. Experimental Evaluation & Results
- **Adversarial Verification (15 cases):** Noether v0.2 achieves **1.00 precision, 1.00 recall (12/12 bugs, 0 FP)** vs. **41.7% (5/12)** for a fair strongly-typed C++17 baseline and **0%** for raw C++17 and Python.
- **Flagship Autonomous Manipulator (200k steps, 5 trials):** Noether compiles in `147.46 ms` (1.76× faster than C++17 templates at `259.43 ms`), runs in `19.87 ms` (monitor OFF) / `23.83 ms` (monitor ON, `+19.93%` overhead, `+56 B` binary size), matching C++17 (`1.237161 J`).
- **Numerical Validation:** Full-Jacobian `implicit_midpoint` achieves `0.0` energy drift (`2.000000 J`) on a 100s harmonic oscillator and stays completely A-stable (`0.0 J`) on a stiff RC circuit ($\tau=1\text{ ms}, \Delta t=10\text{ ms}$) where `rk4` explodes to `1.798e+96 J`.

## 6. Limitations & Future Work
Current limitations include absence of parametric dimensional generics, explicit ODEs only (Pantelides DAE index reduction planned for v0.3), fixed-step integrators (adaptive Dormand-Prince RK45 / Radau planned), single-threaded execution, and reliance on SymPy for symbolic simplification (future SMT/Z3 integration for nonlinear inequality invariants).
