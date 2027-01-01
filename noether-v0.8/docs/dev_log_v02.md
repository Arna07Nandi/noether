# Noether v0.2 Development Log

## Entry 001 — 2026-12-07 — Phase 1 Audit Completed
- Copied `pl-lab/noether` (v0.1, preserved untouched) to `pl-lab/noether-v0.2`.
- Reproduced all 14 v0.1 tests (`0.381s`, OK) and audited every file (3,254 LOC).
- Produced all 5 audit reports in `audit/`: identified 7 concrete weaknesses (W1: Ownership ≠ Conservation; W2: Unchecked integrator compatibility + no stiff solver; W3: Missing formal static/runtime verification boundary; W4: Yaw-only 2D transforms; W5: Integer-only exponents & ad-hoc rad rules; W6: Early-return linear leak hole; W7: Missing LSP).

## Plan for Compiler Evolution (Phases 2–5)
1. **Dimensions (`dimensions.py`):** Upgrade exponents from `int` to `fractions.Fraction` for exact rational dimensional algebra; clean formal `rad` semantics.
2. **Spatial SO(3) (`typechecker.py`, `interpreter.py`, `codegen_c.py`):** Add `Quat` type (`quat_axis_angle`, `quat_normalize`, `quat_mul`) and full 3D rigid-body `transform3d(From, To, tx, ty, tz, q)` with Rodrigues/Hamilton rotation $v' = q v q^{-1} + t$ and full 3D `compose`! Keep planar `transform(...)` backward-compatible with v0.1.
3. **Physical Conservation Contracts (`ast_nodes.py`, `parser.py`, `conservation.py`, `typechecker.py`):**
   - Add `balance <name> { in: <expr>, out: <expr>, loss: <expr>, tol: <expr> }` inside `hybrid` blocks!
   - Implement `conservation.py`: exact symbolic Lie-derivative verifier using `sympy` to compute $\mathcal{L}_f H = \sum_i \frac{\partial H}{\partial x_i} \cdot \text{der}(x_i)$ and compare algebraically against `in - out - loss`:
     - If identically `0` -> `[PROVEN STATICALLY]`!
     - If provably non-zero (e.g., wrong damping sign, missing back-EMF, phantom energy gain) -> **Compile-time `ConservationContractError`** showing the exact symbolic power residual!
     - If not statically decidable (e.g., calls opaque user function) -> `[MONITORED AT RUNTIME]` with automatic C99/interpreter step-by-step power-balance residual monitoring (`|(H(t+dt)-H(t))/dt - (in - out - loss)| <= tol`)!
   - Also fix W6 (early `return` linear conservation leak check!).
4. **Integrator Safety (`numerics.py`, `typechecker.py`, `interpreter.py`, `codegen_c.py`):**
   - Structural analyzer inspecting `der` dependency graph:
     - `"symplectic"` (Störmer-Verlet): statically verifies even state count, separable $(q, p)$ structure (`der q` independent of `q`, `der p` independent of `p`), and zero velocity-dependent damping. Rejects provably incompatible systems with `IntegratorCompatibilityError`!
     - `"implicit_midpoint"`: A-stable 2nd-order implicit midpoint method ($y_{n+1} = y_n + h f(\frac{y_n + y_{n+1}}{2})$ via fixed-point / Newton iteration) for **stiff ODEs**!
     - `"rk4"`: classic 4th-order Runge-Kutta for general smooth non-stiff systems.
5. **Verification Boundary Certificate (`cli.py` `noether verify`):**
   - Outputs structured `[PROVEN STATICALLY]`, `[MONITORED AT RUNTIME]`, `[ASSUMED]`, `[OUT OF SCOPE]` certificate for any `.nth` program.
