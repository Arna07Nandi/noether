# Noether Current Limitations & Honest Boundaries (v0.1)

In keeping with strict engineering honesty, here are the known limitations of Noether v0.1:

1. **Rational/Fractional Dimensional Exponents:** v0.1 tracks integer exponents for the 8 SI base dimensions (`m, kg, s, A, K, mol, cd, rad`). `sqrt(x)` requires all exponents to be even (e.g., `m^2/s^2 -> m/s`); arbitrary rational powers like `m^(1/3)` are not yet supported.
2. **Acausal Algebraic Loop Solving (DAE Index Reduction):** v0.1 supports explicit ODEs (`der x = f(x, u)`) and statically checked Port-Hamiltonian power-conjugate ports, but does **not** yet implement full Pantelides DAE index reduction or symbolic Tarjan BLT sorting for arbitrary implicit algebraic loops (planned for v0.3).
3. **Linear Conservation Scope:** Linear conservation tracking verifies single-function control flow (including `if`/`else` branch agreement and function handoff), `split`, `merge`, and `dissipate`. Storing `conserved<Dim>` inside heap-allocated dynamic arrays (`[conserved<J>]`) or mutating linear fields inside structs is intentionally disallowed in v0.1 to preserve decidability.
4. **Fixed-Step Hybrid Integrators:** The v0.1 runtime provides deterministic fixed-step **RK4** and **Symplectic Semi-Implicit Euler** integrators. Adaptive stiff solvers (e.g., BDF / Radau / CVODE) and automatic zero-crossing root finding are planned for v0.2.
5. **No Generics / Parametric Polymorphism Yet:** User-defined functions take concrete types (e.g., `Quantity<m/s>`, `Vec3<m, World>`). Polymorphic dimensional functions (`fn kinetic<D>(...)`) are on the v0.2 roadmap.
6. **Single-Threaded Execution:** v0.1 executes deterministically on a single thread; distributed multi-rate reactors (Lingua Franca style) are planned for v0.4.
