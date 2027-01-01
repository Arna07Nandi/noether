# Phase 1 — Compiler Weaknesses Identified in v0.1

1. **Weakness W1 (Semantic — Highest Priority): Ownership ≠ Conservation.**
   A `hybrid` system can declare `energy = ...` and violate conservation of energy (e.g., flipped damping sign `+ b * omega` injecting phantom power, or missing back-EMF `Ke * omega`) while passing all v0.1 type checks.
2. **Weakness W2 (Numerical): Unchecked Integrator Applicability.**
   `simulate(Sys, T, dt, "symplectic")` assumes `states[:half]` are positions and `states[half:]` are momenta of a separable conservative Hamiltonian. Applying it to a 3-state system (`i_arm, theta, omega`) or a velocity-damped system silently breaks symplecticity and 2nd-order accuracy. Furthermore, v0.1 has no A-stable implicit integrator for stiff electrical/thermal ODEs (e.g., $L/R \approx 10^{-5}\text{ s}$).
3. **Weakness W3 (Verification Opacity):**
   v0.1 mixes compile-time checks (types/units/frames/linearity) and runtime checks (`invariant` assertions, `split` ratio bounds) without emitting an explicit **Verification Boundary Certificate** telling engineers what was proven statically vs. monitored dynamically.
4. **Weakness W4 (Spatial):**
   `Transform` only supports Z-axis yaw (`cos(yaw), sin(yaw)`), lacking 3D SO(3) rotations (pitch/roll/arbitrary axis-angle quaternions, quaternion normalization, and 3D rotation composition).
5. **Weakness W5 (Dimensional):**
   Exponents are `int`-only (cannot represent fractional powers like `m^(1/2)` in Reynolds/Froude/hydraulic correlations), and `rad` special-casing in `typechecker.py` (`prod.without_rad() == DIM_W`) is ad-hoc rather than formally specified.
6. **Weakness W6 (Linearity Edge Case):**
   Early `return` inside an `if` branch in a function holding an outer `conserved<Dim>` variable is not checked for early-exit leaks! (In v0.1, `check_stmt(ReturnStmt)` does not verify that all live outer `conserved` variables were consumed before returning!)
7. **Weakness W7 (Tooling):**
   No Language Server Protocol (LSP) server to surface Noether's dimensional/frame/conservation diagnostics and hover types interactively in editors.
