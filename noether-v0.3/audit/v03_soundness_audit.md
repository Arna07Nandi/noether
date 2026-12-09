# Phase 1 — Noether v0.2 Reproducibility & Soundness Audit

*Audited Baseline:* `pl-lab/noether-v0.2` (25/25 tests reproduced on 2026-12-07, Linux x86_64, GCC 12.2.0, Python 3.11.2, Z3 5.5.0 installed).

## 1. Independent Verification of v0.2 Claims

| v0.2 Claim | Independent Audit Verdict | Soundness Findings & Gaps |
|---|---|---|
| 1. Exact symbolic Lie-derivative verification | **Sound for closed-form algebraic/trig ODEs** | `conservation.py` uses `sympy.diff` + `sp.simplify`/`sp.trigsimp` over free real symbols $(x, u)$. **Gap:** Only handles *equality* identities ($R_{\text{sym}} = 0$); cannot verify *inequality* invariants (e.g., passivity $\mathcal{L}_f H \le 0$ or state positivity $H(x) \ge 0$ or safe operating bounds). |
| 2. Conservation contract rejection | **Verified** | Correctly rejects flipped damping signs and missing back-EMF statically. |
| 3. Integrator compatibility checking | **Sound conservative syntactic check** | `numerics.py` checks `free_vars(der q) ∩ Q == ∅` and `free_vars(der p) ∩ P == ∅`. Conservative (may reject algebraic cancellations like `v - v`, which is safe—zero false negatives). |
| 4. A-stability of `implicit_midpoint` | **Sound for linear/dissipative ODEs; caveat for strongly nonlinear stiffness** | Full-Jacobian finite-difference Newton (`1e-7` step, max 15 iters) converges in 1 iter for linear stiff systems (`StiffRC`), but nonlinear convergence is not guaranteed globally if `dt` is huge (Newton may stall; residual check should guard convergence). |
| 5. Zero energy drift on oscillator (`2.000000 J`) | **Verified (mathematical property of implicit midpoint on quadratic Hamiltonians)** | Implicit midpoint is a 1-stage Gauss-Legendre Runge-Kutta method, which preserves *all quadratic invariants* exactly (up to IEEE-754 rounding). Note: for *non-quadratic* Hamiltonians (e.g., nonlinear pendulum), implicit midpoint preserves a shadow Hamiltonian with $O(h^2)$ bounded oscillation, NOT exact zero drift. |
| 6. Four-tier verification certificates | **Verified** | `noether verify` cleanly separates `[PASS]`, `[MON]`, `[ASM]`, `[N/A]`. v0.3 will subdivide `[PASS]` into `[STATIC-SYMBOLIC]` vs `[STATIC-SMT]` so solver-backed proofs are never conflated with algebraic identities. |
| 7. C99 performance & 6.3 ms gap vs C++17 | **Root-caused via C99 inspection** | Inspecting emitted C99 revealed 4 concrete bottlenecks: (a) 128-byte whole-struct copies (`tmp = st`, `st_before = st`, `bm = st`) per step; (b) non-inlined pointer-based `nth_rhs_*`; (c) runtime `if (use_symp) ... else if (use_imp) ...` inside the hot loop; (d) `param` constants stored in mutable struct instead of hoisted `const double` scalars. |
