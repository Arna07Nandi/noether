# Noether Programming Language — Complete Technical Specification (v0.1)

*Phase 6 Deliverable — Complete 21-Point Technical Foundation*

---

## 1. Language Name & Identity
- **Name:** **Noether** (file extension `.nth`, CLI `noether`)
- **Etymology:** Named after Emmy Noether (1882–1935), whose theorem links continuous mathematical symmetries to physical conservation laws.
- **Tagline:** *Programs that obey the laws of physics—at compile time.*

## 2. Core Philosophy
1. **Physical Invariants Belong in the Type System:** Units, coordinate reference frames, energy/mass/charge conservation, and power-conjugate port coupling must be checked by the compiler, not discovered on a test bench or in flight.
2. **Zero-Cost Physical Erasure:** Dimensional exponents, coordinate frames, and linear conservation tokens are erased after static verification; native compiled code operates on unboxed IEEE-754 `double` and flat C99 structs with zero runtime overhead.
3. **One Language for Plant and Controller:** Continuous-time differential equations (`der`) and discrete-time real-time control loops (`tick`) share the same types, frames, and compiler IR—eliminating the Modelica/MATLAB/C++ translation tax.
4. **Honest Boundaries:** Every feature must have a direct technical justification; no feature bloat.

## 3. Target Developers
Robotics engineers, embedded control & power-electronics engineers, aerospace/autonomous systems developers, digital-twin architects, and computational physicists/ME/EE researchers.

## 4. Primary Use Cases
- Closed-loop electromechanical & robotic simulation + native C99 controller deployment
- Multi-domain energy systems (EV powertrains, DC/BLDC motor drives, thermal/battery management)
- 3D rigid-body kinematics and sensor-frame fusion with compile-time frame safety
- Conservation-audited physical accounting (energy, charge, mass budgets)

## 5. Syntax Overview
Clean, expression-oriented C/Rust-family syntax with first-class physical notation:
- Dimensional literals: `9.81 [m/s^2]`, `12.0 [V]`, `50 [ms]`, `45 [deg]`
- Frame declarations & vectors: `frame World;`, `vec3(1.0, 0.0, 0.0) [m @ World]`
- Linear conserved resources: `let e: conserved<J> = source(100.0 [J]);`
- Power-conjugate ports: `port Electrical { effort: V, flow: A }`
- Hybrid systems: `hybrid MotorArm { state theta: rad = 0.0 [rad]; der theta = omega; tick every 10 [ms] { ... } }`

## 6. Formal Grammar (EBNF)
```ebnf
program        ::= top_item* EOF
top_item       ::= import_decl | frame_decl | port_decl | struct_decl
                 | fn_decl | hybrid_decl | stmt

import_decl    ::= "import" IDENT ("::" IDENT)* ";"
frame_decl     ::= "frame" IDENT ";"
port_decl      ::= "port" IDENT "{" "effort" ":" dim_expr "," "flow" ":" dim_expr ","? "}"
struct_decl    ::= "struct" IDENT "{" (IDENT ":" type_expr ("," IDENT ":" type_expr)* ","?)? "}"
fn_decl        ::= "fn" IDENT "(" param_list? ")" ("->" type_expr)? block
param_list     ::= param ("," param)* ","?
param          ::= IDENT ":" type_expr

hybrid_decl    ::= "hybrid" IDENT "{" hybrid_member* "}"
hybrid_member  ::= "param" IDENT ":" type_expr "=" expr ";"
                 | "state" IDENT ":" type_expr "=" expr ";"
                 | "input" IDENT ":" type_expr "=" expr ";"
                 | "der" IDENT "=" expr ";"
                 | "energy" "=" expr ";"
                 | "tick" "every" expr block
                 | "invariant" expr ";"

type_expr      ::= "f64" | "i64" | "bool" | "str" | "void"
                 | "Quantity" "<" dim_expr ">"
                 | "Vec3" "<" dim_expr "," IDENT ">"
                 | "Transform" "<" IDENT "->" IDENT ">"
                 | "conserved" "<" dim_expr ">"
                 | "Result" "<" type_expr "," type_expr ">"
                 | "[" type_expr "]"
                 | IDENT

dim_expr       ::= dim_term (("*" | "/") dim_term)*
dim_term       ::= dim_atom ("^" "-"? INT)?
dim_atom       ::= IDENT | "1" | "(" dim_expr ")"

stmt           ::= let_stmt | assign_stmt | if_stmt | while_stmt | for_stmt
                 | return_stmt | expr_stmt
let_stmt       ::= "let" "mut"? (IDENT | "(" IDENT "," IDENT ")") (":" type_expr)? "=" expr ";"
assign_stmt    ::= lvalue "=" expr ";"
if_stmt        ::= "if" expr block ("else" (if_stmt | block))?
while_stmt     ::= "while" expr block
for_stmt       ::= "for" IDENT "in" expr ".." expr block
return_stmt    ::= "return" expr? ";"
expr_stmt      ::= expr ";"
block          ::= "{" stmt* "}"

expr           ::= logic_or
logic_or       ::= logic_and ("||" logic_and)*
logic_and      ::= equality ("&&" equality)*
equality       ::= comparison (("==" | "!=") comparison)*
comparison     ::= additive (("<" | "<=" | ">" | ">=") additive)*
additive       ::= multiplicative (("+" | "-") multiplicative)*
multiplicative ::= unary (("*" | "/" | "%") unary)*
unary          ::= ("-" | "!") unary | postfix
postfix        ::= primary ( "(" arg_list? ")" | "." IDENT | "[" expr "]" | unit_annot )*
unit_annot     ::= "[" dim_expr ("@" IDENT)? "]"
primary        ::= FLOAT | INT | STRING | "true" | "false" | IDENT
                 | "(" expr ")" | "[" arg_list? "]" | struct_lit
```

## 7. Type System
Noether's static type system combines five decidable, zero-cost layers:
1. **Core Scalar & Composite Types:** `f64`, `i64`, `bool`, `str`, `void`, `struct`, `[T]`, `Result<T, E>`.
2. **SI Dimensional Algebra (`Quantity<Dim>`):** Every physical quantity carries an 8-tuple integer exponent vector `(m, kg, s, A, K, mol, cd, rad)`. Derived SI units (`N`, `J`, `W`, `V`, `Ohm`, `C`, `Hz`, `Pa`, `F`, `H`) and metric prefixes (`ms`, `cm`, `mm`, `km`, `kW`, `mA`, `deg`) desugar at compile time to canonical SI base exponents + exact scale factors.
3. **Nominal 3D Coordinate Frames (`Vec3<Dim, Frame>`, `Transform<From -> To>`):** Frames are nominal type tags. Vector addition/subtraction/dot/cross require identical frames; `apply(tf: Transform<A -> B>, v: Vec3<D, A>) -> Vec3<D, B>` and `compose(Transform<B -> C>, Transform<A -> B>) -> Transform<A -> C>` enforce kinematic chain soundness statically.
4. **Substructural Linear Conservation Types (`conserved<Dim>`):** Linear usage tracking enforces **use-count == 1** on every control-flow path. Duplication (use > 1) and silent dropping (use == 0) are compile-time errors. Branch merge requires identical consumption states across `if`/`else`.
5. **Power-Conjugate Port Typing (`port`):** Every `port P { effort: E, flow: F }` is statically verified to satisfy `dim(E) * dim(F) == W` (treating `rad` as dimensionless angle in rotational power `N*m * rad/s == W`).

## 8. Memory Model
- Value semantics by default for scalars, `Quantity<Dim>`, `Vec3`, `Transform`, `conserved<Dim>`, and `struct`.
- Zero heap allocation in `hybrid` continuous-discrete execution loops (fixed stack structs in generated C99).
- Deterministic linear ownership for `conserved<Dim>` tokens (zero GC).

## 9. Execution Semantics
- **Strict Call-by-Value** for general-purpose functions.
- **Hybrid Superdense-Time Semantics** for `hybrid` systems: continuous ODE states evolve over $[t_k, t_k + h]$ via selectable 4th-order Runge-Kutta (`rk4`) or energy-preserving Semi-Implicit Symplectic Euler (`symplectic`), aligned precisely to discrete `tick every dt` sample instants so no discrete mutation occurs mid-integration step (following Zélus's clean separation, Bourke & Pouzet 2013).

## 10. Concurrency Model
- v0.1: Deterministic single-threaded synchronous hybrid scheduling (eliminating ROS-style pub-sub data races by construction).
- Planned v0.2+: Reactor-style multi-rate deterministic concurrency inspired by Lingua Franca, where each reactor owns its local `frame` and exchanges typed `conserved` or `Quantity` messages over timed channels.

## 11. Error Handling
- Explicit `Result<T, E>` algebraic values (`Ok(val)`, `Err(msg)`, `is_ok(r)`, `unwrap(r)`, `unwrap_or(r, default)`).
- No unchecked exceptions; runtime invariant violations inside `hybrid` `invariant` clauses halt cleanly with structured physical diagnostic reports.

## 12. Module System
- File-based modules (`import physics;`, `import math::trig;`) resolved relative to project root and `stdlib/`.
- Exports functions, structs, frames, ports, and hybrid systems with full cross-module type/dimension/frame checking.

## 13. Standard Library
- `stdlib/physics.nth`: SI constants (`G_ACCEL`, `C_LIGHT`, `K_BOLTZMANN`), kinetic/potential energy helpers, Ohm's law, rotational power, thermal dissipation.
- `stdlib/frames.nth`: Standard frames (`World`, `Body`, `Sensor`), 3D transform constructors & composition helpers.
- `stdlib/control.nth`: Clamped PID controller, energy-bounded torque limiter, low-pass filter.
- Built-in intrinsics: `print`, `sin`, `cos`, `tan`, `sqrt`, `abs`, `min`, `max`, `clamp`, `vec3`, `transform`, `apply`, `compose`, `dot`, `norm`, `source`, `split`, `merge`, `measure`, `dissipate`, `simulate`, `Ok`, `Err`, `is_ok`, `unwrap`, `unwrap_or`.

## 14. Compiler Architecture
Multi-stage pipeline:
`Source (.nth)` → **Lexer** → **Recursive-Descent Parser** → **AST** → **Module Resolver** → **Physical-Contract Type & Linear Conservation Checker** → **Noether Typed SSA/Hybrid IR (`NIR`)** →
- **Backend A (AOT Native):** C99 Code Generator → `gcc -O2 -lm` → standalone native binary
- **Backend B (Reference Execution):** Direct Hybrid Tree/IR Evaluator & Debugger

## 15. Intermediate Representation (`NIR`)
`NIR` (Noether Intermediate Representation) is a typed, physics-erased IR that preserves:
- Flattened scalar/vector operations (all unit scaling folded into compile-time constants)
- Explicit `CONSERVED_AUDIT` hooks (optional debug mode) / complete erasure (release mode)
- Explicit `HYBRID_SYSTEM` blocks containing state layout, RHS derivative DAG, discrete `tick` body, Hamiltonian energy expression, and `invariant` predicates—enabling clean lowering to C99 (or future LLVM/embedded ARM).

## 16. Runtime Architecture
- **Compiled Native Mode:** Thin header-only C99 runtime (~120 LOC embedded in generated `.c`) providing `NthVec3`, `NthTransform`, `NthResult`, RK4/Symplectic hybrid integrator loop, and zero-overhead execution.
- **Interpreter Mode:** Direct Python reference runtime for rapid iteration, unit inspection, and IR debugging.

## 17. Foreign-Function Interface (FFI)
- Because Noether compiles directly to clean C99 with flat `double` and `struct { double x, y, z; }` ABI, interoperability with C/C++/embedded HALs (STM32, ESP32, ROS 2 C++) is direct and zero-marshaling.

## 18. Debugging Model
- Rich source-span compiler diagnostics with line/column pointers, expected vs. actual SI dimension formulas (e.g., `kg*m/s^2 [N]` vs `kg*m^2/s^2 [J]`), frame mismatch hints, and linear conservation tracebacks showing where a `conserved` value was created or already consumed.
- `noether ir <file>` dumps human-readable NIR for compiler inspection.

## 19. Testing Framework
- Built-in `noether test` runner + structured test suite supporting both positive execution tests and negative compile-fail tests (verifying that unit, frame, conservation, port-conjugacy, and derivative-dimension bugs are rejected at compile time).

## 20. Package Manager
- Manifest format `noether.toml` (name, version, edition, dependencies, stdlib path) with deterministic lockfile strategy (`noether.lock`) and local/git registry layout documented in `docs/package_management.md`.

## 21. Documentation System
- Markdown-first docs + `///` doc-comment extraction design, interactive tutorials, full stdlib reference, and static HTML language portal (`website/index.html`).
