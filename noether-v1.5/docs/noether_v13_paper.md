# Noether v1.3.0 — Production Embedded HIL (RK4 & L-Stable Radau IIA), Project Manifests & Visibility Encapsulation, and Exportable SMT-LIB2 Verification Certificates

**Version**: Noether v1.3.0 (`noether-v1.3/`)
**Audit Baseline**: 13 preserved release trees (`v0.1`–`v1.3`), **433 `.py` files (0 syntax errors)**, **742/742 cumulative tests passing** (97/97 in v1.3), **23/23 examples** with bit-exact interpreter-vs-native parity and zero-warning freestanding C99 HIL compilation (`-std=c99 -O2 -ffreestanding -Wall -Wextra -Werror`).

## 1. Release Summary

Noether v1.3.0 extends the hardened v1.2 compiler with three production-engineering capabilities aimed at real-time embedded firmware integration, multi-file engineering workflows, and independent external proof auditing:

1. **Production Freestanding Embedded HIL (`.h` + `.c` with Euler, RK4, and L-Stable Radau IIA)**:

   * `noether build <file.nth> --target embedded [--hil-integrator {rk4,radau,euler}] -o <out.c>` now emits both a freestanding C99 implementation (`<out>.c`) and a C99/C++ (`extern "C"`) companion header (`<out>.h`).

   * Every hybrid system exposes `nth_hil_<H>_init`, `nth_hil_<H>_energy`, `nth_hil_<H>_step_euler`, `nth_hil_<H>_step_rk4`, `nth_hil_<H>_step_radau`, and the configured default dispatcher `nth_hil_<H>_step`.

   * The freestanding **2-stage 3rd-order L-stable Radau IIA** stepper runs entirely on the stack (`2N × 2N` Newton–Raphson with partial-pivoting Gaussian elimination), using **zero `stdio`, zero `malloc`, and zero `exit()`**, while damping ultra-stiff modes ($\lambda \Delta t = -100$) cleanly to `0.000000 J` and preserving the sticky 9-state `NthHilStatus` fault latch across every substage.

2. **Project Manifests (`noether.toml`), `pub` Visibility Encapsulation, and `noether new`**:

   * Added `pub fn` and `pub struct` syntax in the lexer, AST, and parser.

   * Modules that declare at least one `pub` symbol opt into strict encapsulation: external calls to non-`pub` functions fail statically with `VisibilityError` (while legacy modules without `pub` remain 100% backwards-compatible).

   * `modules.py` walks upward using Python 3.11's built-in `tomllib` to discover `noether.toml` and automatically add `src/`, `[paths].include`, and `[dependencies]` search roots.

   * `noether new <name>` scaffolds a complete ready-to-run project (`noether.toml`, `src/controller.nth` with `pub fn` + private helper, and `src/main.nth`).

3. **Exportable Machine-Readable & SMT-LIB2 Verification Certificates**:

   * `noether verify <file.nth> --json` emits a structured JSON Verification Boundary Certificate (`noether_version`, `proven_static`, `proven_smt`, `monitored_runtime`, `assumed`, `out_of_scope`, and `smt_obligations`).

   * `noether verify <file.nth> --emit-smt <dir>` exports every Z3 `QF_NRA` proof obligation (passivity, algebraic/barrier invariants, and discrete reset energy conservation) as standalone `.smt2` files that independently re-verify `unsat` in external SMT solvers.

## 2. Verified In-Process Freestanding Embedded HIL Benchmarks

Measured on `Linux-6.12.105+-x86_64-with-glibc2.36` (`gcc 12.2.0 -std=c99 -O2 -ffreestanding -Wall -Wextra -Werror`) using in-process `clock_gettime(CLOCK_MONOTONIC)` over 20,000 steps per run (median of 5 runs; saved in `benchmarks/results_v13.json`):

| Plant Example | States | `.o` Footprint | `step_euler` (ns/step) | `step_rk4` (ns/step) | `step_radau` (ns/step) | Max Radau Loop Rate | 
| ----- | ----- | ----- | ----- | ----- | ----- | ----- | 
| `DCServo` (`v11_dc_servo_plant.nth`) | 4 | 12,896 B | 15.97 ns | 67.62 ns | 417.49 ns | \~2.40 MHz | 
| `StiffThermalDamper` (`v13_embedded_hil_stiff_plant.nth`) | 2 | 7,832 B | 11.53 ns | 42.04 ns | 132.21 ns | \~7.56 MHz | 

## 3. Cumulative 13-Version Audit (`v0.1`–`v1.3`)

Every historical release folder remains preserved untouched:

| Release | Directory | Python Files | Syntax Errors | Unit Tests | 
| ----- | ----- | ----- | ----- | ----- | 
| v0.1 | `noether/` | 15 | 0 | 14/14 PASS | 
| v0.2 | `noether-v0.2/` | 21 | 0 | 25/25 PASS | 
| v0.3 | `noether-v0.3/` | 24 | 0 | 33/33 PASS | 
| v0.4 | `noether-v0.4/` | 26 | 0 | 41/41 PASS | 
| v0.5 | `noether-v0.5/` | 30 | 0 | 47/47 PASS | 
| v0.6 | `noether-v0.6/` | 32 | 0 | 52/52 PASS | 
| v0.7 | `noether-v0.7/` | 34 | 0 | 57/57 PASS | 
| v0.8 | `noether-v0.8/` | 36 | 0 | 63/63 PASS | 
| v0.9 | `noether-v0.9/` | 39 | 0 | 68/68 PASS | 
| v1.0 | `noether-v1.0/` | 41 | 0 | 73/73 PASS | 
| v1.1 | `noether-v1.1/` | 43 | 0 | 81/81 PASS | 
| v1.2 | `noether-v1.2/` | 45 | 0 | 91/91 PASS | 
| **v1.3** | **`noether-v1.3/`** | **47** | **0** | **97/97 PASS** | 
| **Total** | **13 releases** | **433** | **0** | **742/742 PASS** | 
