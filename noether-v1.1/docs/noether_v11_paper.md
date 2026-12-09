# Noether v1.1: External-Audit Hardening — Checked Runtime Safety, Module Namespacing, Derived Hybrid Constants, and Bit-Exact Parity Across All 22 Examples

**Research Lab Release Report — Noether Cyber-Physical Systems Programming Language (`v1.1.0`)**  
**Artifact Suite:** `noether-v1.1` (81/81 automated tests passing; 554/554 cumulative tests across v0.1–v1.1; 22/22 examples bit-exact C99 == interpreter)  
**Environment:** `Linux-6.12.105+-x86_64-with-glibc2.36`, `Python 3.11.2`, `gcc (Debian 12.2.0-14+deb12u1) 12.2.0`, `SymPy 1.13.3`, `Z3 5.5.0`

## Abstract

Following an independent external stress test of `noether-v1.0` (which reproduced 73/73 passing tests on Python 3.12.3 / gcc 13.3.0 / SymPy 1.14.0 and built a standalone DC servo binary, while uncovering 4 real bugs/ergonomics gaps), **Noether v1.1.0** hardens every reported defect, resolves a 5th parity defect uncovered by our own 22-example stress test, and adds standard Python packaging (`pyproject.toml`):

1. **Checked Runtime Division & Modulo (`DivisionByZeroError`):** Eliminates raw Python `ZeroDivisionError` tracebacks in `interpreter.py` and adds strict ISO C99 inline guards (`nth_div_f64`, `nth_div_i64`, `nth_mod_i64`) in `codegen_c.py` (with freestanding-safe variants in `--target embedded`, verified under `-ffreestanding -Wall -Wextra -Werror`).
2. **Checked Dynamic Array/List Indexing (`IndexBoundsError`):** Eliminates raw Python `IndexError` tracebacks and C99 stack out-of-bounds reads on dynamic indices (`arr[i]` for positive or negative `i`) via `nth_bounds_check(idx, len)` in both backends. Over 100,000 combined checked divisions and dynamic array reads, native C99 completes in **`0.49 ± 0.02 ms`** (~4.9 ns/op).
3. **Module-Qualified Namespacing & Collision Diagnostics:** Imported functions are now registered canonically by module path (`physics::kinetic_energy`, `std::mechanics::kinetic_energy`) with C99 symbol mangling (`::` → `__`). Importing both `physics` and `std::mechanics` now succeeds cleanly via qualified calls, ambiguous unqualified calls raise `AmbiguousCallError`, and same-module duplicates raise `DuplicateDefinitionError`.
4. **Derived `let` Constants Inside `hybrid` Blocks:** `parse_hybrid()` and `typechecker.py` now support `let <name> [: <Type>] = <expr>;` inside `hybrid` declarations (desugared into ordered `param` bindings with automatic dimensional inference), exercised by the new flagship electromechanical plant `examples/v11_dc_servo_plant.nth` (4-state DC motor servo + gearbox + 1 kHz discrete PI controller + 3 safety invariants: **`0.69 ± 0.05 ms`** native, `24,600 B` native binary, **`2,952 B`** freestanding embedded `.o`).
5. **Internal Self-Stress Test Fix (Bit-Exact `implicit_midpoint` Event Parity):** Stress-testing all 22 valid `.nth` examples uncovered a latent parity divergence on `v03_flagship_3_thermal_electrical.nth` (`448.559794 J` C99 vs. `447.353634 J` interpreter) caused by `interpreter.py` running RK4 post-step event bisection on `implicit_midpoint` steps. Scoping that bisection block to `method == "rk4"` (since `radau`, `radau_adaptive`, and `rk45` use dense collocation) and aligning `interpreter.py`'s `implicit_midpoint` Jacobian to `eval_jac` achieved **22/22 bit-exact C99 == interpreter parity**.

## Measured v1.1 Benchmarks (`benchmarks/results_v11.json`)

| Benchmark | Metric | Measured Value |
| :--- | :--- | :--- |
| **`v11_dc_servo_plant.nth` (4-state servo + 1 kHz PI)** | Stored Energy (Native == Interp) | `0.000761 J` (bit-exact) |
| **`v11_dc_servo_plant.nth`** | Analytical Jacobian | `4x4`, `6` nonzeros, `2` CSE temps |
| **`v11_dc_servo_plant.nth`** | Native C99 Runtime (7 trials) | `0.69 ± 0.05 ms` (`24,600 B`) |
| **`v11_dc_servo_plant.nth`** | Freestanding Embedded `.o` (`-Werror`) | `2,952 B` (0 warnings) |
| **100,000 Checked `arr[i] / 2.0` Ops** | Native C99 Runtime (7 trials) | `0.49 ± 0.02 ms` (~4.9 ns/op) |

## Full Cross-Version Verification (`v0.1` – `v1.1`)

- **Adversarial CLI Stress Test:** `10/10` crash/error inputs produced clean `NoetherError` diagnostics (**0 raw Python tracebacks**).
- **Example Parity Audit:** `22/22` valid `.nth` examples passed `noether verify` and matched bit-for-bit between `noether run` and `noether run --native`.
- **11-Version Regression Audit:** **341 `.py` files** byte-compiled with **0 syntax errors**, **554/554 cumulative tests passed** (`v0.1`: 14, `v0.2`: 25, `v0.3`: 33, `v0.4`: 41, `v0.5`: 47, `v0.6`: 52, `v0.7`: 57, `v0.8`: 63, `v0.9`: 68, `v1.0`: 73, `v1.1`: 81).
