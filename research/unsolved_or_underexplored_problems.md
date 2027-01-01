# Phase 2 — Taxonomy of Unsolved, Underexplored, Fragmented, and Solved Problems

*Strict epistemic discipline: distinguishing proven unsolved problems from partially solved, fragmented, merely inconvenient, or already solved problems.*

## 1. Proven Unsolved / Fundamentally Open Problems
1. **Tight, Compositional WCET Analysis on Speculative Out-of-Order Hardware:** Computing exact Worst-Case Execution Time on modern cache/branch-predicted CPUs without architectural changes (PRET/Patmos) remains fundamentally intractable (Wilhelm et al.; Schoeberl, 2009).
2. **Automatic Zeno-Behavior Detection in Arbitrary Hybrid Systems:** Deciding at compile time whether a general nonlinear hybrid ODE system exhibits Zeno behavior (infinitely many discrete transitions in finite time) is undecidable (Bourke & Pouzet, 2018).
3. **General-Purpose Automated Formal Verification Without Human Proof Burden:** Fully automatic verification of arbitrary Turing-complete programs is undecidable (Rice's theorem); progress requires *decidable domain-specific type systems*.

## 2. Underexplored / Severely Fragmented Problems (High-Leverage PL Opportunities!)
1. **Unified Physical-Contract Programming (SI Dimensions + 3D Coordinate Frames + Linear Energy/Mass Conservation + Power-Conjugate Ports + Hybrid Discrete-Continuous Control):**
   - *Classification:* **Fragmented & Underexplored**. Individual pieces exist in isolation (F# has units; PhysFrame checks ROS frames externally; Modelica has acausal connectors without linear conservation or general software; Zélus has synchronous ODEs without units/frames/ports; Rust has linear/affine memory without physical conservation). **No language unifies them into one coherent, zero-cost compiled type system and hybrid runtime.**
2. **Unified CPU–FPGA–DMA Hardware-Software Co-Design with Shared Timeline & Memory Types:**
   - *Classification:* **Fragmented & Underexplored**. Filament (2023) solves RTL pipeline timing, while Rust solves host memory safety; bridging both across a single compiler IR with shared coherence/timing contracts remains open.
3. **Fault-Tolerant Choreographic Distributed Programming Under Network Partitions:**
   - *Classification:* **Partially Solved / Underexplored**. Choreographies (Montesi, 2013) guarantee deadlock freedom in reliable networks, and Hydro (2023) optimizes monotonic dataflow, but general partition-tolerant choreographies with consensus/timeout semantics remain early-stage.
4. **Compile-Time Error-Budget & Measurement-Uncertainty Propagation in Real-Time Control:**
   - *Classification:* **Underexplored**. `Uncertain<T>` (2014) uses runtime Monte Carlo sampling; static/affine-arithmetic uncertainty budgets compiled to hard real-time embedded code remain largely unexplored.
5. **Layout-Polymorphic Systems Programming (SOA/AOS Decoupling):**
   - *Classification:* **Partially Solved** (Jai, Zig comptime, Taichi, Halide), still lacking clean mainstream type-system support.

## 3. Partially Solved Problems
- **Memory safety without GC:** Largely solved by Rust's affine ownership + borrow checker (remaining edge cases: self-referential graphs, cyclic structures, ergonomics).
- **Tensor shape safety + differentiable array programming:** Substantially solved in research by Dex (2021) and partially in JAX/Mojo.
- **Deterministic discrete-event concurrency with logical/physical time:** Substantially solved by Lingua Franca (2020–2025).
- **Composable control-flow effects:** Substantially solved by Koka's compiled algebraic effects (2016–2017).

## 4. Merely Inconvenient / Already Solved Problems (REJECTED as PL Premise)
- "C++ has ugly syntax" → Merely inconvenient; does not justify a new language.
- "Python is slow for loops" → Already solved by Cython, Numba, Julia, Mojo, Rust/PyO3.
- "JSON/REST API boilerplate" → Already solved by OpenAPI/tRPC/Protobuf/GraphQL.
- "Basic dimensional unit conversion" → Already solved in isolation by F# Units of Measure and `uom`/`Unitful.jl` (only becomes a true PL breakthrough when unified with **frames, linear conservation, power-conjugate ports, and hybrid continuous-discrete execution**).
