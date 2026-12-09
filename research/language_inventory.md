# Phase 1A — Exhaustive Programming Language Ecosystem Inventory

*Prepared by: PL Research, Compiler Architecture, Systems, EE/ME, and Verification Lab*
*Date: 2026-12-07*

This inventory analyzes the 18 major categories of programming languages, focusing on **fundamental design decisions, underlying abstractions, and unresolved limitations** rather than surface syntax.

---

## 1. General-Purpose Languages
**Representatives:** C, C++, Java, C#, Python, Go, Swift, Kotlin, Zig
- **Core Design Decisions:** Trade-offs along the control-vs-safety-vs-ergonomics triangle. C exposes a flat byte-addressed machine model (PDP-11 abstraction); Java/C# standardize managed runtimes (JVM/CLR) with tracing GC and JIT compilation; Go simplifies concurrency via M:N goroutines and CSP channels at the expense of type-system expressiveness; Python prioritizes dynamic late binding and C-ABI glue.
- **Type & Memory Models:** Range from weak/manual (C) to nominal OOP with GC (Java/C#) to gradual/dynamic (Python).
- **Fundamental Limitations:** Numbers are naked scalars (`double`/`float`) stripped of physical meaning (units, coordinate frames, conservation laws, uncertainty). Time is an impure OS syscall (`clock_gettime`), not a semantic primitive. Continuous physics and hardware timing cannot be expressed natively.

## 2. Systems Programming Languages
**Representatives:** C, C++, Rust, Zig, Ada/SPARK, Cyclone
- **Core Design Decisions:** Zero-cost abstractions, deterministic resource management, direct hardware/memory access, no mandatory tracing GC. Rust's landmark breakthrough is **affine ownership & borrow checking** (derived from Cyclone and linear logic), eliminating data races and memory-safety bugs at compile time without GC. Ada/SPARK adds range-constrained scalar types, Ravenscar real-time profiles, and SMT-backed contracts.
- **Compiler & Runtime:** Ahead-of-time (AOT) native compilation via LLVM/GCC/Cranelift; minimal or zero runtime (`no_std`).
- **Fundamental Limitations:** Rust verifies *memory* linearity/ownership, but does not extend linear/conservation reasoning to physical quantities (energy, mass, charge), worst-case execution time (WCET), or hybrid discrete-continuous dynamics. Even SPARK lacks native dimensional/frame algebra and acausal multi-physics composition.

## 3. Functional Languages
**Representatives:** Haskell, OCaml, F#, Scala, Clojure, Elixir, Koka, Idris 2, Lean 4
- **Core Design Decisions:** Immutability by default, algebraic data types (ADTs), Hindley-Milner / dependent type inference, referential transparency.
  - **F#** (Kennedy, 2008) embeds **compile-time Units of Measure** directly into the ML type system with zero runtime overhead.
  - **Koka** (Leijen, MSR 2016–2017) pioneers compiled **algebraic effects and handlers** with extensible effect rows.
  - **Idris 2** implements **Quantitative Type Theory (QTT)**, unifying dependent types with linear/usage multiplicities (`0`, `1`, `ω`).
  - **Lean 4** unifies a functional programming language with an interactive theorem prover (Calculus of Inductive Constructions).
- **Fundamental Limitations:** Units of measure in F# do not track 3D coordinate frames, affine vs. vector semantics, or power-conjugate port conservation. Pure functional languages struggle with deterministic hard-real-time bounds (GC pauses in Haskell/OCaml/F#), low-level register/DMA control, and acausal differential-algebraic equation (DAE) systems.

## 4. Object-Oriented Languages
**Representatives:** Smalltalk, Simula, Java, C++, C#, Ruby, Eiffel
- **Core Design Decisions:** Encapsulation of mutable state with dynamic dispatch (message passing / vtables), inheritance hierarchies, and (in Eiffel) Design by Contract.
- **Fundamental Limitations:** Shared mutable object graphs impede static reasoning about concurrency, aliasing, and physical conservation. Inheritance conflates subtyping with code reuse and fits physical laws poorly (physical systems compose via *energy-conserving ports*, not subclassing).

## 5. Logic Programming Languages
**Representatives:** Prolog, Datalog, Mercury, MiniKanren, Soufflé, Answer Set Programming (Clingo)
- **Core Design Decisions:** Declarative Horn clauses, unification, backtracking search (SLD resolution) or bottom-up fixpoint evaluation (Datalog/Soufflé).
- **Fundamental Limitations:** Unsuitable for continuous numerical integration, hard real-time control, or imperative hardware I/O. Performance depends heavily on clause ordering and indexing; termination is undecidable in general Prolog.

## 6. Scripting Languages
**Representatives:** Python, JavaScript/TypeScript, Lua, Bash, Perl, Ruby
- **Core Design Decisions:** Rapid prototyping, dynamic typing (or structural gradual typing in TypeScript), high-level FFI/glue orchestration.
- **Fundamental Limitations:** High runtime overhead (interpreted/JIT), unpredictable latency, lack of static physical/timing guarantees. In engineering, Python acts as "duct tape" between C++ solvers, CAD kernels, and hardware SDKs, forcing engineers to duplicate models across incompatible tools.

## 7. Concurrent and Distributed Programming Languages
**Representatives:** Erlang/Elixir, Go, Pony, Akka, Lingua Franca, Dedalus, Bloom, Hydro, Choral, Pony
- **Core Design Decisions:**
  - **Actor model** (Erlang/Pony): isolated state + async message passing; Pony adds reference capabilities (`iso`, `val`, `ref`) for data-race freedom.
  - **Reactor model** (Lingua Franca — Lohstroh, Lee et al., 2020–2025): deterministic concurrency across *logical* and *physical* timelines with explicit deadlines.
  - **CALM / Monotonic dataflow** (Dedalus, Bloom, Hydro — Hellerstein et al., UC Berkeley): compiler-driven distributed placement and consistency analysis.
  - **Choreographic programming** (Montesi, 2013; Choral): global protocol written once, projected to deadlock-free endpoints.
- **Fundamental Limitations:** Lingua Franca is a *polyglot coordination shell* that does not analyze the target C/C++/Python code inside reactions; it lacks native types for physical units, frames, or continuous dynamics. Choreographic languages remain weak under Byzantine/network-partition faults and real-time physical deadlines.

## 8. Scientific Computing Languages
**Representatives:** Fortran, Julia, MATLAB, Octave, Chapel, Taichi, Dex
- **Core Design Decisions:** Multidimensional arrays as first-class citizens, BLAS/LAPACK/LLVM numerical optimization, multiple dispatch (Julia), typed index sets + parallelism-preserving autodiff (Dex — Paszke et al., 2021), sparse spatial data structures (Taichi).
- **Fundamental Limitations:** Julia's JIT compilation causes latency/jitter unsuitable for hard real-time embedded targets without heavy restrictions. Scientific languages treat physical laws as unconstrained floating-point arrays; nothing stops an engineer from violating energy conservation, mixing coordinate frames, or silently dropping a term in a balance equation.

## 9. Mathematical and Statistical Languages
**Representatives:** R, Mathematica/Wolfram, Maple, Stan, Pyro, Gen, Turing.jl
- **Core Design Decisions:** Symbolic term rewriting (Mathematica), vectorized data frames (R), and Probabilistic Programming Languages (PPLs: Stan/Gen) with HMC/NUTS/VI inference engines.
- **Fundamental Limitations:** Decoupled from real-time execution and embedded deployment. PPLs focus on offline Bayesian inference rather than deterministic bounded-latency control loops or compile-time physical safety.

## 10. Hardware Description Languages (HDLs)
**Representatives:** Verilog, SystemVerilog, VHDL, Chisel, Clash, SpinalHDL, Bluespec, Filament, Calyx, Spade
- **Core Design Decisions:** Structural/behavioral RTL synthesis, event-driven simulation vs. synthesizable subset, guarded atomic actions (Bluespec), Scala/Haskell metaprogramming (Chisel/Clash), and **timeline types** for statically scheduled pipelines (Filament — Nigam & Sampson, PLDI 2023).
- **Fundamental Limitations:** Severe semantic chasm between HDL (cycle-accurate RTL) and host/embedded software (C/Rust). Timing, bus protocols, and memory-coherence contracts across the CPU–FPGA boundary are specified informally in PDFs rather than checked by a unified compiler.

## 11. Embedded Systems Languages
**Representatives:** C, C++, Rust (`no_std`), Ada/SPARK, Embedded C, NesC, mbeddr, Lustre/SCADE, Esterel
- **Core Design Decisions:** Static memory allocation, deterministic execution, interrupt/register access, synchronous reactive dataflow (Lustre/SCADE compiles to bounded-time, bounded-space C for avionics DO-178C certification).
- **Fundamental Limitations:** C/C++ dominate despite pervasive memory and timing bugs. Lustre/SCADE excels at discrete synchronous avionics logic, but cannot natively model acausal multi-physics plants or 3D spatial frames without external Simulink/Modelica glue.

## 12. Robotics Programming Languages
**Representatives:** ROS 2 (C++/Python framework, not a language), URDF/SDF (XML), MoveIt, Drake (C++), BehaviorTree.CPP, PhysFrame (static analyzer)
- **Core Design Decisions:** Publish-subscribe asynchronous middleware (DDS in ROS 2), XML kinematic trees, runtime frame lookup (`tf2`).
- **Fundamental Limitations:** Robotics *has no true unified programming language*. A single robot requires URDF/XML for geometry, C++/Python for nodes, `tf2` strings for frames, Gazebo/MuJoCo for physics, and MATLAB/Simulink for control synthesis—causing catastrophic model drift, nondeterministic pub-sub races (documented by Lohstroh et al., 2021), and runtime frame/unit mismatches (documented by PhysFrame, ESEC/FSE 2021).

## 13. AI and Machine Learning Languages
**Representatives:** Python/PyTorch, JAX, Triton, Mojo, Halide, TVM, Enzyme
- **Core Design Decisions:** Tensor graph capture/tracing, automatic differentiation (reverse/forward mode), GPU kernel scheduling (Triton, Halide's algorithm-vs-schedule separation).
- **Fundamental Limitations:** Dynamic shape/layout errors often surface late at runtime; learned policies lack formal physical safety shields (energy/stability/constraint bounds) at the language level.

## 14. Database and Query Languages
**Representatives:** SQL, Datalog, GraphQL, Cypher, PRQL, Malloy
- **Core Design Decisions:** Relational algebra, declarative set operations, cost-based query optimization, ACID transactions.
- **Fundamental Limitations:** Impedance mismatch with host imperative languages; poor support for continuous time-series physics or streaming cyber-physical invariants.

## 15. Domain-Specific Languages (DSLs)
**Representatives:** Modelica, Simulink, Zélus, Halide, GLSL/WGSL, OpenSCAD, Shader languages, Rego, P4
- **Core Design Decisions:** Narrow domain semantics enabling domain-specific compiler optimizations or equation solving (e.g., Modelica's Pantelides index reduction + Tarjan BLT sorting for DAEs; Zélus's synchronous + ODE clock calculus).
- **Fundamental Limitations:** Siloed ecosystems. Modelica cannot write real-time firmware; OpenSCAD cannot express dynamics or control; P4 only targets packet pipelines. Engineers must manually translate design intent across 3–6 DSLs.

## 16. Visual Programming Languages
**Representatives:** LabVIEW, Simulink/Stateflow, Scratch, Unreal Blueprints, Grasshopper (Rhino)
- **Core Design Decisions:** Dataflow / block-diagram graphs aimed at non-CS domain engineers.
- **Fundamental Limitations:** Poor version control (binary/XML diffs), weak abstraction/modularity at scale, hidden scheduling/zero-crossing ambiguities (documented by Bourke & Pouzet, CDC 2010 / HSCC 2013), and vendor lock-in.

## 17. Experimental and Research Languages
**Representatives:** Zélus, Filament, Dex, Koka, Granule (graded modal types), Vale (generational references), Austral (linear types), Effekt, Modelyze, Uncertain<T>
- **Core Design Decisions:** Isolating one deep formal abstraction (graded linear types, timeline types, algebraic effects, uncertain distributions, synchronous hybrid ODEs) to prove soundness.
- **Fundamental Limitations:** Most research languages stay single-purpose prototypes or omit real-world compilation/interoperability, leaving *cross-cutting* engineering invariants (e.g., dimensions + frames + energy conservation + hybrid real-time execution) ununified.

## 18. Historical Languages That Introduced Foundational Abstractions
- **Fortran (1957):** Optimizing compilation of algebraic formulas.
- **Lisp (1958):** First-class functions, homoiconicity, garbage collection.
- **ALGOL 60 (1960):** Lexical scoping, BNF grammar, structured control flow.
- **Simula 67 (1967):** Classes, objects, coroutines, discrete-event simulation.
- **ML (1973):** Hindley-Milner type inference, algebraic data types, parametric polymorphism.
- **Smalltalk (1972):** Pure message-passing OOP, live IDE.
- **CSP / Occam (1978–1983):** Communicating sequential processes.
- **Esterel / Lustre (1984–1987):** Synchronous hypothesis & deterministic reactive dataflow.
- **Erlang (1986):** Supervision trees, fault-tolerant isolated actors.
- **Cyclone / Rust (2002–2015):** Region-based & affine ownership memory safety without GC.
- **Modelica (1997):** Object-oriented acausal equation-based multi-physics modeling.

---

## Cross-Cutting Architectural Synthesis
Across 70 years of PL history, **abstraction breakthroughs happen when an implicit, bug-prone invariant moves from comments/external tools into the type system and compiler IR**:
- Memory layout & lifetimes → **Rust's borrow checker**
- Control flow & side effects → **Koka's algebraic effects**
- Hardware cycle pipelines → **Filament's timeline types**
- Logical/physical event ordering → **Lingua Franca's reactor timelines**

**The glaring blind spot across all 18 categories:** *Physical laws themselves*—dimensional consistency, 3D reference frames, power-conjugate port coupling, linear conservation of energy/mass/charge, and unified discrete-continuous hybrid execution—remain fractured across incompatible tools (CAD, Modelica, ROS/C++, MATLAB, Simulink, VHDL).
