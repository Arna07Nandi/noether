# Phase 1 — Open Research Gaps Driving Noether v0.2

1. **Bridging Linear Type Theory and Physical Conservation Laws:**
   Linear types guarantee *syntactic resource accounting* (no cloning/dropping of tokens), whereas physical conservation requires *semantic balance laws* ($\frac{dH}{dt} = \sum_i \frac{\partial H}{\partial x_i} f_i(x, u) = P_{\text{in}} - P_{\text{out}} - P_{\text{loss}}$). Combining **symbolic Lie-derivative verification** at compile time with **automated numerical residual monitoring** at runtime bridges this gap cleanly and honestly.
2. **Decidable Static vs. Dynamic Verification Boundary:**
   Real cyber-physical systems contain both algebraically closed-form physics (provable statically via symbolic simplification) and discontinuous/external/lookup-table dynamics (only monitorable at runtime). The compiler must explicitly classify every contract rather than blurring the boundary.
3. **Structure-Aware Numerical Integration Typing:**
   Pairing ODE AST structure analysis (separability, dissipation, stiffness indicators) with integrator selection prevents silent misuse of symplectic integrators and introduces A-stable implicit integration (`implicit_midpoint`) for stiff electromechanical/thermal dynamics.
4. **Full 3D SO(3) Nominal Frame Safety:**
   Extending nominal frame types to unit quaternions ($q \in S^3 \subset \mathbb{H}$, $\|q\|=1$) eliminates gimbal lock while preserving compile-time frame-chain safety.
5. **Fair Empirical Test of "New Language vs. Strong Host-Language Extension":**
   Testing Noether v0.2 head-to-head against a genuinely strong template-typed C++17 implementation (`Qty<M,L,T>` + phantom-tagged `Vec3<Frame>` + move-only energy wrapper) will empirically reveal exactly which guarantees require a custom compiler and which do not.
