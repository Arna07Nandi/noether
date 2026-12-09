# Phase 2 — Parametric Dimensional Generics Specification (Noether v0.3)

## 1. Design Goals
Enable reusable, domain-polymorphic engineering algorithms (integrators, filters, clamping, linear interpolation, kinematic utilities) without sacrificing static SI dimensional safety, nominal 3D coordinate-frame safety, or zero-cost C99 erasure.

## 2. Syntax
Functions declare compile-time dimensional and/or frame type parameters in `<...>`:
```noether
fn clamp_sym<D>(val: Quantity<D>, limit: Quantity<D>) -> Quantity<D> {
    return clamp(val, -limit, limit);
}

fn euler_step<D>(x: Quantity<D>, rate: Quantity<D/s>, dt: s) -> Quantity<D> {
    return x + rate * dt;
}

fn frame_midpoint<D, F>(a: Vec3<D, F>, b: Vec3<D, F>) -> Vec3<D, F> {
    return (a + b) * 0.5;
}
```

## 3. Formal Type-Inference & Unification Semantics
- Each generic parameter `P` is either a **Dimension Variable** (`DimVar("D")`) or a **Frame Variable** (`FrameVar("F")`), inferred automatically from its syntactic position (`Quantity<D/s>` vs `Vec3<D, F>`).
- **Dimensional Pattern Matching:** A parameter dimension expression has the form $D^{c} \cdot \Delta_{\text{const}}$ where $c \in \mathbb{Q} \setminus \{0\}$ and $\Delta_{\text{const}} \in \mathbb{Q}^8$. Given concrete argument dimension $\Delta_{\text{arg}}$, unification solves:
  $$D = (\Delta_{\text{arg}} / \Delta_{\text{const}})^{1/c}$$
- **Consistency Check:** If `D` is already bound to $\Delta_1$ and a subsequent argument implies $\Delta_2 \neq \Delta_1$, compilation fails with `GenericUnificationError`.
- **Frame Preservation:** Unifying `Vec3<D, F>` binds both `D` and `F`; mixing two frames at a single `F` parameter fails with `FrameMismatchError`.
- **No Escape Hatch:** Generic function bodies are type-checked **at every concrete monomorphized instantiation** (like C++ templates / Rust monomorphization, with clean Noether diagnostics) so no dimensional or frame violation can slip through.

## 4. Zero-Cost C99 Monomorphization
Every concrete call `euler_step(theta, omega, dt)` instantiates a unique mangled C99 function `static inline double nth_fn_euler_step__m0_kg0_s0_A0_K0_mol0_cd0_rad1(...)` with zero runtime dimensional tags.
