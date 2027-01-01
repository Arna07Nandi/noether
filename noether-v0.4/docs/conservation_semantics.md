# Phase 2 — Formal Conservation Semantics (Noether v0.2)

## 1. Fundamental Distinction: Linear Ownership vs. Physical Conservation
Noether v0.1 conflated linear token ownership with physical conservation. **Noether v0.2 strictly separates them:**

### A. Linear Resource Ownership (`conserved<Dim>`)
- **Rule:** Every binding `x: conserved<D>` satisfies exact linear usage ($\text{count}(x) = 1$) along every control-flow path (including `if`/`else` branches and early `return` statements — fixing v0.1 weakness W6).
- **What it proves:** Discrete accounting tokens (battery energy packets, charge parcels, mass batches) cannot be silently dropped or cloned.
- **What it does NOT prove:** It cannot detect if an ODE inside a `hybrid` system violates the First Law of Thermodynamics (e.g., flipped damping sign `+ b * omega` injecting phantom power).

### B. Physical Conservation Contracts (`balance`)
Inside a `hybrid` system with state vector $x \in \mathbb{R}^n$, continuous dynamics $\dot{x} = f(x, u)$, and storage/Hamiltonian function $H(x)$ (checked to have dimension `J`):
```noether
balance power {
    in:   P_in(x, u),
    out:  P_out(x, u),
    loss: P_loss(x, u),
    tol:  epsilon_W
}
```
- **Continuous-Time Balance Law:**
  $$\frac{dH}{dt} = \mathcal{L}_f H(x, u) = \sum_{i=1}^{n} \frac{\partial H}{\partial x_i} f_i(x, u) = P_{\text{in}}(x, u) - P_{\text{out}}(x, u) - P_{\text{loss}}(x, u)$$

## 2. Three-Valued Compiler Verification Semantics
1. **`PROVEN_STATIC`:** The compiler symbolically computes $R_{\text{sym}} = \text{simplify}(\mathcal{L}_f H - (P_{\text{in}} - P_{\text{out}} - P_{\text{loss}}))$ over free real symbols $(x, u)$. If $R_{\text{sym}} \equiv 0$, the continuous physical law is **algebraically proven at compile time** for all states and inputs.
2. **`DISPROVEN_STATIC`:** If $R_{\text{sym}}$ simplifies to a provably non-zero expression (e.g., `2*b*w**2` for flipped damping or `0.2*i*w` for missing back-EMF), compilation **halts with `ConservationContractError`**.
3. **`RUNTIME_MONITORED`:** If any expression invokes opaque functions or external dynamics, the compiler explicitly classifies the contract as runtime-monitored and emits step-by-step discrete midpoint residual checking:
   $$\left|\frac{H(t_{k+1}) - H(t_k)}{\Delta t} - \big(P_{\text{in}}(\bar{x}_k) - P_{\text{out}}(\bar{x}_k) - P_{\text{loss}}(\bar{x}_k)\big)\right| \le \text{tol}$$
   Note: Even when `PROVEN_STATIC` holds for the continuous ODE, Noether optionally monitors the discrete numerical residual to catch step-size discretization errors (verified in `test_10_runtime_conservation_violation_triggers_on_coarse_dt`). Numerical simulation is **never** presented as a mathematical proof.
