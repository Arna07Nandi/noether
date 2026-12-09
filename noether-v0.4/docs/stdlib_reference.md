# Noether Standard Library & Intrinsics Reference (v0.1)

## Built-in Intrinsics
| Function | Signature | Semantics |
|---|---|---|
| `source(q)` | `Quantity<D> -> conserved<D>` | Injects a physical quantity across system boundary as a linear conserved resource. |
| `split(c, r)` | `(conserved<D>, f64) -> (conserved<D>, conserved<D>)` | Consumes `c`, splits conservatively into `(r*c, (1-r)*c)` for `r in [0, 1]`. |
| `merge(c1, c2)` | `(conserved<D>, conserved<D>) -> conserved<D>` | Consumes `c1` and `c2` of identical dimension and returns their sum. |
| `dissipate(c)` | `conserved<D> -> void` | Explicitly consumes `c` into thermal/entropy dissipation sink. |
| `measure(c)` | `conserved<D> -> Quantity<D>` | Borrows `c` read-only without consuming it. |
| `vec3(x, y, z)` | `(f64, f64, f64) -> Vec3<Dim, Frame>` | Constructs 3D vector (annotated via `[dim @ Frame]`). |
| `transform(F1, F2, tx, ty, tz, yaw)` | `(Frame, Frame, m, m, m, rad) -> Transform<F1 -> F2>` | Rigid 3D transform from frame `F1` to `F2`. |
| `apply(tf, v)` | `(Transform<A -> B>, Vec3<D, A>) -> Vec3<D, B>` | Statically transforms vector `v` from frame `A` to `B`. |
| `compose(tf_bc, tf_ab)` | `(Transform<B -> C>, Transform<A -> B>) -> Transform<A -> C>` | Statically composes rigid kinematic chain. |
| `dot(u, v)` / `norm(v)` | Same-frame `Vec3` inner product / Euclidean magnitude | Frame mismatch rejected at compile time. |
| `simulate(H, dur, dt, method)` | `(Hybrid, s, s, str) -> f64` | Executes hybrid system via `"rk4"` or `"symplectic"` (Störmer-Verlet). |
| `Ok(v)` / `Err(e)` / `is_ok` / `unwrap` / `unwrap_or` | `Result<T, E>` | Explicit algebraic error handling. |

## Standard Library Modules (`stdlib/`)
- **`physics.nth`**: Declares Port-Hamiltonian ports (`Electrical`, `Mechanical`, `Rotational`, `Hydraulic`) and helpers `kinetic_energy`, `rotational_kinetic_energy`, `potential_energy`, `ohms_law_voltage`, `electrical_power`, `mechanical_power`.
- **`frames.nth`**: Declares canonical frames (`World`, `Base`, `EndEffector`, `Sensor`) and `planar_link_transform_base_to_world`.
- **`control.nth`**: Provides `pd_torque` (dimensionally typed clamped PD feedback controller) and `safe_divide_voltage` (`Result<V, str>`).
