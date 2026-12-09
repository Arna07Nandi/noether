# Noether Package Management Strategy & Ecosystem Roadmap

## Package Management Strategy (`noether.toml` + `noether.lock`)
- **Manifest (`noether.toml`):** Declares package metadata, edition, target runtime (`native-c99` or `embedded-no-std`), and semantic-versioned dependencies.
- **Physical Interface Compatibility:** Package exports include full SI dimension signatures, nominal frame definitions, and verified Port-Hamiltonian port declarations—guaranteeing that incompatible physical interfaces fail at dependency resolution/compile time.
- **Deterministic Lockfile (`noether.lock`):** Content-addressed SHA-256 hashes for reproducible builds in safety-critical engineering pipelines.

## Feature Matrix & Roadmap
| Status | Features |
|---|---|
| **Implemented (v0.1)** | Lexer, Recursive-Descent Parser, AST, Module Resolver, 8-tuple SI Dimensional Algebra + Imperial/Metric Scaling, Static 3D Coordinate Frames & Transform Composition, Strict Linear Conservation Typing (`conserved<Dim>` + branch agreement), Port-Hamiltonian Power-Conjugate Ports (`effort * flow == W`), Hybrid Continuous (`der`) + Discrete (`tick every`) Systems, Hamiltonian Energy & Runtime Invariants, NIR Lowering, Reference Interpreter, Native C99 AOT Backend (`gcc -O2`), RK4 & 2nd-Order Störmer-Verlet Symplectic Integrators, `Result<T, E>`, CLI, VS Code Grammar, Test & Benchmark Suites. |
| **Incomplete / Planned (v0.2)** | Parametric dimensional polymorphism (`fn energy<D>(...)`), full 3D SO(3) quaternion/rotation-matrix transforms (beyond yaw+translation), adaptive stiff ODE solvers (BDF/Radau) with Zélus-style zero-crossing detection, Language Server Protocol (LSP) for VS Code/Neovim. |
| **Planned (v0.3–v1.0)** | Acausal Port-Hamiltonian component netlists with Pantelides DAE index reduction, `no_std` bare-metal ARM Cortex-M / RISC-V C99 target, Lingua Franca-inspired deterministic multi-rate reactors, neuro-symbolic physical safety shields for AI controllers, and `noether pkg` registry CLI. |
