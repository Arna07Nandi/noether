# Phase 3 — Formal Verification Boundary Model (Noether v0.2)

Noether v0.2 enforces an explicit, machine-printed verification boundary (`noether verify <file.nth>`) separating four categories of claims so runtime assertions are **never** silently promoted into compile-time proofs:

| Category | Tag | Exact Scope in Noether v0.2 |
|---|---|---|
| **1. Proven Statically** | `[PASS]` | Rational SI dimensional consistency; compile-time metric/imperial scaling; nominal 3D coordinate-frame safety (`Vec3`, `Transform`, `apply`, `compose`); strict linear resource ownership (`conserved<Dim>` across scopes, branches, loops, and early returns); Port-Hamiltonian power-conjugacy (`effort * flow == W`); ODE derivative dimensions (`dim(der x) == dim(x)/s`); Hamiltonian dimension (`J`); symbolic Lie-derivative conservation identities (`R_sym == 0`); integrator structural compatibility (`symplectic` requires separable `(q, p)` structure). |
| **2. Monitored at Runtime** | `[MON]` | Dynamic `invariant` predicates at every discrete step; discrete-step numerical power-balance residuals against `tol`; SO(3) quaternion axis/norm non-zero checks; `split()` ratio bounds (`0.0 <= r <= 1.0`); `Result` `unwrap()` checks. |
| **3. Assumed** | `[ASM]` | IEEE-754 double-precision arithmetic (without `-ffast-math`); physical accuracy of `param` constants; explicit step-size `dt` inside stability region for `rk4`. |
| **4. Out of Scope** | `[N/A]` | Automatic Zeno-behavior detection in arbitrary nonlinear hybrid systems (undecidable); hardware WCET on speculative out-of-order CPUs; inter-sample continuous excursions strictly between discrete steps. |
