# Phase 5A — Rational SI Dimensional Type System (Noether v0.2)

## 1. Mathematical Model
Every `Quantity<Dim>` is indexed by an element of the rational vector space $\mathbb{Q}^8$ represented via exact `fractions.Fraction`:
$$\text{Dim} = (e_{\text{m}}, e_{\text{kg}}, e_{\text{s}}, e_{\text{A}}, e_{\text{K}}, e_{\text{mol}}, e_{\text{cd}}, e_{\text{rad}}) \in \mathbb{Q}^8$$
- Multiplication adds vectors; division subtracts; rational powers `m^(p/q)` scale by $p/q \in \mathbb{Q}$; `sqrt(x)` scales by $1/2$ (succeeding for any dimension, e.g., `sqrt(m) -> m^(1/2)` and `m^(1/2) * m^(1/2) == m`).
- Metric prefixes (`mm, cm, km, g, ms, us, kW, mA, mV, uF, mH`) and imperial units (`ft, in, lbf`) fold their exact SI conversion factor into compile-time constants during NIR lowering (zero runtime overhead).

## 2. Formal Radian Semantics & SI Compatibility
In strict BIPM SI, the radian is a derived dimensionless unit ($\text{m}/\text{m} = 1$). However, treating angles as naked scalars allows catastrophic bugs (adding degrees/radians to pure numbers, passing meters to `sin()`, or conflating angular velocity `rad/s` with frequency `Hz`).
Noether v0.2 therefore tracks `rad` as an **8th semantic dimension** with two explicit, well-defined projection rules:
1. **Trigonometric functions (`sin`, `cos`, `tan`):** Accept `Quantity<rad>` or dimensionless `f64`, rejecting length/time/force dimensions at compile time.
2. **Rotational Power Projection:** In power-conjugate ports (`port Rotational { effort: N*m, flow: rad/s }`) and rotational power products (`torque * omega`), a single factor of `rad` paired with `kg*m^2/s^3` projects to canonical Power `W` (`kg*m^2/s^3`), preserving full compatibility with SI electrical (`V*A = W`) and translational (`N*m/s = W`) power balances.
