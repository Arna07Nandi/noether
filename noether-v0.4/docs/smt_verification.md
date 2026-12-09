# Phase 4 — SMT-Assisted Physical Invariant Verification (Noether v0.3)

## 1. Architecture & Solver Integration
Noether v0.3 integrates **Z3 5.5.0** (`QF_NRA` — quantifier-free nonlinear real arithmetic over `z3.Real`, with strict timeout `2000 ms`) to verify algebraic and differential **inequality invariants** that exact symbolic simplification alone cannot decide.

## 2. Strict Four-Valued Proof Result System
Every SMT verification query returns one of four mutually exclusive statuses:
- **`PROVEN`:** Z3 returned `unsat` for the negated verification condition $\exists x.\; \neg\Phi(x)$ within timeout.
- **`DISPROVEN`:** Z3 returned `sat` with a concrete counterexample model $x^*$ violating $\Phi(x^*)$.
- **`UNKNOWN`:** Z3 timed out or returned `unknown` (incomplete theory). **NEVER promoted to `PROVEN`** — falls back automatically to runtime monitoring.
- **`UNSUPPORTED`:** Expression contains transcendental functions (`sin`, `cos`, `tan`) or opaque calls outside Z3's decidable `QF_NRA` polynomial theory — falls back automatically to runtime monitoring.

## 3. Supported Verification Conditions Inside `hybrid` Blocks
1. **Global Algebraic State Invariants (`prove <cond>;`):** Checks $\forall x.\; \text{cond}(x)$ (e.g., `prove energy >= 0.0 [J];` proves Hamiltonian non-negativity for all real states!).
2. **Differential Passivity / Barrier Invariants (`prove der(energy) <= 0.0 [W];` or `prove <B(x) >= 0>`):**
   - For `prove passive;` (or `prove der(energy) <= 0.0 [W];`): computes exact symbolic Lie derivative $\mathcal{L}_f H(x)$ and asks Z3 whether $\exists x.\; \mathcal{L}_f H(x) > 0$ (under autonomous/zero-input conditions). If `unsat`, **passivity ($\dot{H} \le 0$ globally)** is **PROVEN**!
   - For a polynomial barrier $B(x) \ge 0$: checks (a) initiation $B(x_0) \ge 0$ and (b) differential barrier condition $\forall x.\; (B(x) = 0 \implies \mathcal{L}_f B(x) \ge 0)$!

## 4. Soundness Boundaries
- Proofs hold over ideal mathematical reals $\mathbb{R}$ (not IEEE-754 rounding).
- Transcendental dynamics (`sin(theta)`) yield `UNSUPPORTED` and automatically emit runtime monitoring rather than unsound approximations.
