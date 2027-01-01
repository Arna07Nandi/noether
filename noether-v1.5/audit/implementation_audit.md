# Phase 1 — Noether v0.1 Implementation Audit

*Audited Commit/Baseline:* `pl-lab/noether` (v0.1.0, 3,254 LOC Python compiler/runtime + C99 AOT backend)
*Date:* 2026-12-07

## Capability Classification Matrix

| Capability | Source Files | Classification | Honest Technical Notes |
|---|---|---|---|
| **Lexer & Source Spans** | `lexer.py` (195 LOC), `diagnostics.py` (47 LOC) | **Verified implementation** | Accurate line/col spans, scientific notation, comments, string escapes. |
| **Recursive-Descent Parser** | `parser.py` (520 LOC), `ast_nodes.py` (257 LOC) | **Verified implementation** | Full EBNF coverage; `[dim @ Frame]` disambiguated cleanly from array indexing. |
| **8-Tuple SI Dimensional Algebra** | `dimensions.py` (160 LOC), `typechecker.py` | **Verified implementation** | Integer exponents `(m, kg, s, A, K, mol, cd, rad)` + metric/imperial scaling folded at compile time. |
| **Rational Dimensional Exponents** | — | **Planned** | v0.1 uses `Tuple[int, ...]`; `sqrt` rejects odd exponents; no arbitrary rational powers. |
| **Nominal 3D Coordinate Frames** | `typechecker.py`, `codegen_c.py` | **Partially implemented** | Nominal frame typing (`Vec3<Dim, Frame>`, `Transform<From -> To>`) is verified, **but** `transform(...)` only supports planar Z-axis `yaw` + 3D translation—NOT full 3D SO(3) quaternions! |
| **Linear Resource Ownership (`conserved<Dim>`)** | `typechecker.py` | **Verified implementation** | Strict `use == 1` across scopes, loops, and `if`/`else` branch agreement. |
| **Physical Conservation Law Verification** | — | **Incorrect or unsupported (v0.1)** | **CRITICAL GAP:** Linear ownership proves token accounting, NOT that ODEs obey $\dot{H} = P_{\text{in}} - P_{\text{out}} - P_{\text{loss}}$! |
| **Port-Hamiltonian Power Ports** | `typechecker.py` | **Partially implemented** | Checks `effort * flow == W` at `port` declaration, but ports are not structurally wired into `hybrid` energy-balance equations. |
| **Hybrid Continuous (`der`) + Discrete (`tick`)** | `typechecker.py`, `interpreter.py`, `codegen_c.py` | **Verified implementation** | Checks `dim(der x) == dim(x)/s`, `dim(energy) == J`, `dim(period) == s`; runs RK4 and Störmer-Verlet in interpreter and C99. |
| **Integrator Structural Compatibility** | — | **Incorrect or unsupported (v0.1)** | `"symplectic"` blindly splits `states[:half]` / `states[half:]` without verifying separable Hamiltonian structure or absence of velocity damping! |
| **Formal Static vs. Runtime Verification Boundary** | — | **Documentation only** | No compiler certificate separating statically proven properties from runtime-monitored checks. |
| **Native C99 AOT Backend** | `codegen_c.py` (447 LOC) | **Verified implementation** | Emits clean C99, compiles via `gcc -O2 -lm`, matches interpreter bit-for-bit on all 14 tests and 10 examples. |
| **List/Array Lowering in C99** | `codegen_c.py` | **Partially implemented** | Lists work in interpreter and typechecker, but `ListLit`/`IndexExpr` are not yet lowered in C99 backend. |
| **Editor Support & LSP** | `editors/vscode-noether/` | **Partially implemented** | TextMate grammar exists; no Language Server Protocol (LSP) yet. |
| **Package Manager (`noether.toml`)** | `docs/package_management_and_roadmap.md` | **Documentation only** | Specification written; CLI registry not implemented. |
