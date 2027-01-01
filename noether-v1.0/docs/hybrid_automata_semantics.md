# Phase 5 — Advanced Hybrid System Semantics: Guarded Event Transitions (Noether v0.3)

## 1. Selected Mathematically Defensible Subset
Rather than adding an unverified full hybrid-automaton statechart engine, Noether v0.3 introduces **Guarded Reset Transitions (`on <guard> { <reset_stmts> }`)** inside `hybrid` blocks:
```noether
on abs(i_arm) > 25.0 [A] {
    v_bus = 0.0 [V];
}
```
or mechanical impact with restitution:
```noether
on x <= 0.0 [m] && v < 0.0 [m/s] {
    x = 0.0 [m];
    v = -0.8 * v;
}
```

## 2. Formal Semantics & Verification Boundaries
- **Static Checking:** Every guard `<guard>` must type-check to `bool` (with full SI dimensional checking); every reset assignment inside `{ ... }` must preserve the declared SI dimension of the target `state` or `input`.
- **Execution Semantics:** Evaluated deterministically at each discrete step boundary (between continuous integration steps), preventing mid-stage RK4/Implicit-Midpoint discontinuities.
- **Explicit Limitations (Honest Boundaries):**
  - Discrete step-boundary guard detection has $O(\Delta t)$ event-localization accuracy (exact bisection zero-crossing root-finding is planned for v0.4).
  - Automatic Zeno-behavior detection (e.g., bouncing ball with infinite bounces in finite time) is mathematically undecidable in general and remains explicitly listed under `[OUT OF SCOPE]` in `noether verify`.
  - When an `on` transition fires and resets a `state` (discontinuous jump in $H$), runtime power-balance residual monitoring is skipped on that discrete reset step and resumed on smooth continuous steps.
