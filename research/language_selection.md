# Phase 5 — Weighted Candidate Selection & Winner Justification

## 1. Weighted Scoring Matrix (Scale: 1–10 per criterion)

| Criterion | Weight | Cand. 1: Conservation & Frame-Typed CPS PL | Cand. 2: CPU–FPGA Co-Design PL | Cand. 3: Fault-Tolerant Choreographic PL | Cand. 4: Uncertainty-First Real-Time PL | Cand. 5: Static WCET Real-Time PL |
|---|---|---|---|---|---|---|
| **Importance of the problem** | 20% | **9.5** (1.90) | 8.5 (1.70) | 9.0 (1.80) | 7.5 (1.50) | 8.5 (1.70) |
| **Genuine technical differentiation** | 20% | **9.5** (1.90) | 9.0 (1.80) | 7.5 (1.50) | 7.0 (1.40) | 8.0 (1.60) |
| **Existing solution gap** | 15% | **9.5** (1.425) | 8.5 (1.275) | 7.0 (1.05) | 6.5 (0.975) | 7.5 (1.125) |
| **Feasibility of implementation** | 15% | **9.0** (1.35) | 4.5 (0.675) | 7.5 (1.125) | 8.5 (1.275) | 5.0 (0.75) |
| **Potential developer adoption** | 10% | **8.5** (0.85) | 6.0 (0.60) | 7.5 (0.75) | 7.0 (0.70) | 6.5 (0.65) |
| **Performance & reliability potential** | 10% | **9.5** (0.95) | 9.0 (0.90) | 8.0 (0.80) | 7.5 (0.75) | 8.5 (0.85) |
| **Long-term ecosystem potential** | 10% | **9.5** (0.95) | 7.5 (0.75) | 8.0 (0.80) | 6.5 (0.65) | 7.0 (0.70) |
| **WEIGHTED TOTAL (out of 10.0)** | **100%** | **9.33** | **7.70** | **7.83** | **7.25** | **7.38** |

---

## 2. Selected Winner: Candidate 1 — **VERGE** (or **KINETA** / **NOETHER**)

### Language Name: **Noether** (file extension `.nth`)
Named after **Emmy Noether** (1882–1935), whose theorem proved that every continuous symmetry of a physical system corresponds to a **conservation law**—the deepest bridge between abstract algebra (types/symmetries) and physical reality (energy, momentum, charge, frames).

### Primary Purpose (One Clear Mission)
**Noether is a statically-typed, compiled cyber-physical systems programming language that enforces physical laws—SI dimensional consistency, 3D coordinate-frame safety, linear conservation of physical quantities, and Port-Hamiltonian power-conjugate coupling—at compile time across unified continuous-time physics and discrete real-time control, compiling to zero-overhead native C99.**

### Why Noether Deserves a New Language (Not a Framework or Library)
1. **Substructural Linear Conservation Typing:** Libraries in C++, Python, or Rust cannot forbid silently dropping or duplicating a `conserved` physical quantity (`conserved Energy<J>`, `conserved Charge<C>`, `conserved Mass<kg>`) at compile time without a dedicated linear-usage type checker in the compiler front-end (Rust is *affine*, meaning silent `drop` is always permitted—the exact opposite of physical conservation!).
2. **Unified Dimensional + Frame Algebra:** Compile-time rational-exponent SI dimensional unification (`m^1 * kg^1 * s^-2 == N`) combined with nominal 3D coordinate frames (`Vec3<m, World>` vs `Vec3<m, EndEffector>`) produces crisp, domain-meaningful compiler errors and erases completely to raw `double` / `struct { double x, y, z; }` in generated C99—impossible in Python (`Pint` is 50–100× slower) and notoriously hostile in C++ (`Boost.Units`).
3. **Power-Conjugate Port-Hamiltonian Composition:** Checking at compile time that every physical port pair `(effort, flow)` multiplies to `Power` (`W = kg*m^2/s^3`) and that interconnected components obey Kirchhoff/Newton power balance across electrical, mechanical, hydraulic, and thermal domains requires first-class `port`, `component`, and `connect` semantics in the language grammar and IR.
4. **First-Class Hybrid Continuous-Discrete Execution:** Uniting continuous differential equations (`der x = ...`) with discrete periodic real-time controllers (`tick every 10 ms`) inside one type-checked AST and lowering them to a deterministic, zero-allocation native C99 simulation/control loop (with selectable RK4 or energy-preserving Symplectic Velocity-Verlet integration) eliminates the Modelica/MATLAB/C++ translation tax.

### Expansion Trajectory (Without Losing Focus)
- **Core v1:** Robotics, electromechanical actuators, power electronics, thermal/mechanical plants, embedded control, digital twins.
- **Adjacent expansion:** Neuro-symbolic safety shields (wrapping learned policies in Noether physical envelopes), multi-robot federated frames (Lingua Franca-style distributed clocks), and bare-metal microcontroller C99/ARM codegen.
