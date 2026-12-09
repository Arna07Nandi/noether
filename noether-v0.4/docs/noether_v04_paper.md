# Noether v0.4: Compositional Physical Contracts, Continuous Zero-Crossing Localization, and SMT-Verified Discrete Reset Conservation

*Technical Research Paper — Independent Programming Language Research Laboratory (v0.4, December 2026)*

## Abstract
While single-plant cyber-physical verification catches errors inside isolated differential equations, industrial robotic and electromechanical systems are assembled from independently developed subsystems (batteries, motors, gearboxes, mechanical loads) interacting across continuous flows and discrete protection events. We present **Noether v0.4**, which elevates Physical-Contract Typing from single-component verification to **compositional system verification** and **hybrid jump soundness**. Noether v0.4 introduces: (1) `component` and `system` declarations with Port-Hamiltonian Dirac effort-flow compatibility checks, compositional passivity certification, and **Z3 5.5.0 Assume-Guarantee SMT entailment** across connected ports; (2) **explicit domain assumptions (`assume`)** logged with solver provenance; (3) **30-iteration continuous zero-crossing bisection localization** ($\sim 10^{-9}\Delta t$) in both the reference interpreter and scalarized C99 backend; and (4) **Z3 discrete reset energy-conservation and hybrid inductive invariance proofs** across `on` transitions. Additionally, we report a source-level x86_64 assembly audit (`gcc -std=c99 -O2 -S`) correcting imprecise register-residency claims from v0.3. Across **41/41 passing tests** and a 4-subsystem compositional robot flagship (`AutonomousRobotDrive`), Noether v0.4 statically rejects incompatible port domains, Assume-Guarantee violations, super-elastic energy-creating resets, and invariant-breaking jumps before execution.

## 1. Motivation & Reviewer Challenges Addressed
Following an independent critique of v0.3, v0.4 addresses five core soundness gaps:
1. **SMT Domain Assumptions:** Passivity ($\mathcal{L}_f H \le 0$) and barrier proofs require explicit admissible state/parameter domains (`assume R > 0.0 [Ohm];`, `assume x >= 0.0 [m];`).
2. **Compositional Guarantees:** Connecting independently verified components must check effort-flow compatibility, compositional passivity, and Assume-Guarantee entailment statically.
3. **Continuous Event Crossing:** Discrete step-boundary guard checks miss events or overshoot impacts by $O(\Delta t)$.
4. **Conservation Across Discrete Resets:** Impulsive transitions (collisions, breakers) must verify $H(\text{reset}(x)) \le H(x)$ unless explicitly marked `injects_energy`.
5. **Assembly-Level Honesty:** Claims about register allocation must be verified against generated x86_64 assembly.

## 2. Formal Semantics & Compiler Implementation
- **Compositional Verification (`composition.py`):**
  - *Port Compatibility:* Every `connect a.p1 <-> b.p2` verifies identical effort & flow SI dimensions (`CompositionPortError` on mismatch).
  - *Compositional Passivity:* By the Port-Hamiltonian Dirac interconnection theorem (van der Schaft & Jeltsema, 2014), if all parts declare `guarantee passive;`, the composed `system` is certified passive (`[PASS-SYM]`); any non-passive part blocks certification with a warning.
  - *Z3 Assume-Guarantee Entailment:* Checks $\text{unsat}(\bigwedge G_{\text{src}} \land \neg A_{\text{dst}})$ over shared interface variables; `sat` raises `AssumeGuaranteeError` with a concrete Z3 counterexample before execution.
- **Discrete Reset Verification (`smt_verifier.py`):**
  - Verifies $\forall x.\; (\text{Assumptions}(x) \land \text{guard}(x) \implies H(\text{reset}(x)) \le H(x))$ (`ResetConservationError` on energy creation unless `injects_energy` is declared).
  - Extends Differential Barrier Certificates to **Hybrid Inductive Invariance** by checking $B(x) \ge 0 \land \text{guard}(x) \implies B(\text{reset}(x)) \ge 0$.
- **Continuous Zero-Crossing Localization (`interpreter.py`, `codegen_c.py`):**
  - Detects guard sign-changes across $[t_k, t_{k+1}]$, runs 30-iteration bisection to localize $t^*$, integrates smoothly to $t^*$, applies the reset at $t^*$, and finishes $(1 - \alpha^*)\Delta t$.

## 3. Experimental Results & Assembly Audit
- **Test Suite:** **41/41 tests passing** (14 v0.1 + 11 v0.2 + 8 v0.3 + 8 v0.4) in `1.99 s`.
- **Compositional Robot Flagship (`examples/v04_compositional_robot.nth`):** Connects 4 components (`BatteryPack` ↔ `DCServoMotor` ↔ `PlanetaryGearbox` ↔ `RoboticArmLoad`), proving 3 port interfaces, compositional passivity, **6 Z3 5.5.0 Assume-Guarantee contracts**, coupled `balance power` with `-1.5 N*m` disturbance torque, Z3 reset conservation on the over-current breaker (`3.42 ms`), and executes natively to `1.275467 J`.
- **Real Bug Caught by Z3 Reset Verifier:** On v0.3's `BouncingBall`, Z3 immediately found counterexample `[v = -1, x = -2]` (`dH_jump = -9*v^2/50 - 981*x/100 > 0`), proving that teleporting sub-floor `x = -2` up to `x = 0` creates gravitational energy unless `assume x >= 0.0 [m];` is explicitly stated.
- **Continuous Zero-Crossing Accuracy:** At coarse `dt = 0.02 s`, 30-iteration bisection achieves `6.2784 J` (matching analytical $0.64 \times 9.81\text{ J}$ to 2+ decimal places).
- **x86_64 Assembly Audit (`gcc -std=c99 -O2 -S`):** Confirmed `nth_sim_ManipulatorV03_rk4` is fully inlined into `main` with `.rodata` constant folding, while `main` contains **448 `xmm` instructions** and **215 `(%rsp)` stack spills** required across external `libm` `sin`/`cos` calls.

## 4. Limitations
Assume-Guarantee checks currently cover static algebraic interface inequalities (not dynamic input-to-state stability gains); algebraic DAE loops and IEEE-754 floating-point gap proofs are addressed in v0.5.
