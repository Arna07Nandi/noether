# Noether

**A compiled cyber-physical programming language with compile-time SI dimensional safety, linear conservation ownership, 3D SO(3) frames, dual-theory Z3 proofs (`QF_NRA` + `QF_FP`), and zero-cost ISO C99 / freestanding HIL / FMI 3.0.2 FMU lowering.**

`v1.6.0` · `Python 3.11+` · `ISO C99 (-ffreestanding -Werror)` · `Pure Single-Precision --fp32` · `FMI 3.0.2 (.fmu + validate-fmu)` · `46/46 HIL Builds`

---

## Why Noether?

Physics and control bugs—unit mismatches, silently dropped energy, mixed coordinate frames, and explicit integrators exploding on stiff plants—usually surface only on hardware. Noether catches them statically before a single line of C99 is emitted:

- **Compile-Time SI Dimensional Analysis**: 7-tuple SI base-unit checking (`m`, `s`, `kg`, `N`, `J`, `W`, `V`, `A`, `Ohm`, `K`, …) erased completely at codegen for zero runtime overhead.
- **Linear Conservation Ownership**: `conserved<J>` values cannot be copied or silently dropped; every control-flow path must explicitly `split()`, `merge()`, or `dissipate()` them.
- **SO(3) Coordinate Frame Safety**: Nominal `frame` declarations prevent mixing `Vec3<m, World>` and `Vec3<m, Body>` without an explicit `Transform<Body -> World>`.
- **Hybrid ODE/DAE + Analytical-CSE Radau IIA**: Continuous `der x = ...;`, discrete `tick every dt { ... }`, `invariant` guards, and SymPy-differentiated CSE-factored Jacobians lowered directly into L-stable Radau IIA.
- **Dual-Theory Z3 Verification**: `noether verify` audits every `hybrid` block in both ideal reals (`QF_NRA`) and IEEE-754 binary64 (`QF_FP`), with exportable `.smt2` certificates.
- **Bare-Metal HIL (Pure `--fp32` Hard-Float) & FMI 3.0.2 FMU + Validator**: Zero-`malloc`, zero-`stdio` freestanding C99 `.h`/`.c` targets (`fp64` and zero-double-libm Cortex-M4F `--fp32`), ABI-compliant FMI 3.0.2 Co-Simulation `.fmu` ZIP archives, and an offline `noether validate-fmu` compliance & `dlopen` smoke validator.

---

## Quick Example

Every `.nth` block in this README is automatically checked by `noether check` in `tests/test_v15_fmi302_and_audit_fixes.py`:

```noether
hybrid StiffThermalDamper {
    param m: Quantity<kg> = 1.0 [kg];
    param k: Quantity<N/m> = 4.0 [N/m];
    param c_fast: Quantity<N*s/m> = 200.0 [N*s/m];

    state x: Quantity<m> = 1.0 [m];
    state v: Quantity<m/s> = 0.0 [m/s];
    input f_ext: Quantity<N> = 0.0 [N];

    energy = 0.5 * m * v * v + 0.5 * k * x * x;

    assume m > 0.0 [kg] && k > 0.0 [N/m] && c_fast >= 0.0 [N*s/m];
    prove passive;
    prove energy >= 0.0 [J];
    invariant x >= -5.0 [m] && x <= 5.0 [m];

    der x = v;
    der v = (f_ext - c_fast * v - k * x) / m;
}

fn main() {
    let e_end: f64 = simulate(StiffThermalDamper, 0.5 [s], 0.02 [s], "radau");
    print("StiffThermalDamper final energy (J):", e_end);
}
```

---

## Quick Start

```bash
git clone https://github.com/Arna07Nandi/noether.git
cd noether/noether-v1.6
pip install -e .        # installs sympy >= 1.13 and z3-solver >= 4.12

# Verify installation
./bin/noether version
./bin/noether test
```

### Common Commands

```bash
# 1. Static physical-contract checks
./bin/noether check examples/v11_dc_servo_plant.nth

# 2. Analytical Jacobian + Z3 QF_NRA & QF_FP formal verification
./bin/noether verify examples/v11_dc_servo_plant.nth --json --emit-smt ./proofs

# 3. Run in interpreter or compiled native C99 (-O2)
./bin/noether run examples/v11_dc_servo_plant.nth
./bin/noether run --native examples/v11_dc_servo_plant.nth

# 4. Freestanding embedded HIL (.h + .c) for fp64 or pure single-precision Cortex-M4F --fp32
./bin/noether build --target embedded examples/v11_dc_servo_plant.nth -o build/dc_servo_hil.c
./bin/noether build --target embedded --fp32 examples/v11_dc_servo_plant.nth -o build/dc_servo_hil_fp32.c

# 5. Export and validate an FMI 3.0.2 Co-Simulation FMU (.fmu ZIP + compiled shared library)
./bin/noether build --target fmu examples/v13_embedded_hil_stiff_plant.nth -o build/stiff_fmu
./bin/noether validate-fmu build/stiff_fmu/StiffThermalDamper.fmu --exec --json
```

---

## Single-Host Reference HIL Benchmarks

Measured in-process via `clock_gettime(CLOCK_MONOTONIC)` over 20,000 steps/run (median of 5) on a single reference host (`Linux-6.12.105+-x86_64`, `gcc 12.2.0 -std=c99 -O2 -ffreestanding -Wall -Wextra -Werror`, recorded in `benchmarks/results_v16.json`). Absolute `ns/step` figures depend on host CPU and container virtualization; the reproducible takeaways are the relative integrator ordering (`Euler < RK4 < Radau`) and zero double-precision libm symbols in `--fp32` builds:

| Plant | Precision | `.o` Size | Euler | RK4 | Analytical-CSE Radau IIA |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `DCServo` (4 states, `dt = 0.2 ms`) | `fp64` | 12,432 B | 16.64 ns/step | 73.13 ns/step | **362.87 ns/step** |
| `DCServo` (4 states, `dt = 0.2 ms`) | `fp32` | 12,352 B | 19.52 ns/step | 80.93 ns/step | **111.84 ns/step** |
| `StiffThermalDamper` (2 states, `dt = 1 ms`) | `fp64` | 7,520 B | 11.86 ns/step | 43.22 ns/step | **100.35 ns/step** |
| `StiffThermalDamper` (2 states, `dt = 1 ms`) | `fp32` | 7,288 B | 11.23 ns/step | 40.05 ns/step | **98.57 ns/step** |

Run `./bin/noether bench` to measure numbers on your own machine.

---

## Repository Structure

```text
noether/
├── noether-v1.6/          # Current release (pure fp32 math, full C99 StrLit escape, validate-fmu CLI)
│   ├── src/noether/       # Compiler, typechecker, Z3 verifier, C99/HIL/FMI3 backends, CLI, LSP
│   ├── examples/          # 23 verified `.nth` physical & hybrid control examples
│   ├── tests/             # Regression, Z3, HIL, fp32 nm purity, FMI 3.0.2 validator, ASan/UBSan, doc-tests
│   ├── benchmarks/        # In-process monotonic C99 benchmark harness (results_v16.json)
│   └── docs/              # Technical paper (.tex / .md) & interactive tutorial (index.html)
├── noether-v1.5/ ...      # Preserved historical snapshots (v0.1 through v1.5)
├── research/              # Research notes and experiments
├── index.html             # GitHub Pages interactive tutorial (https://arna07nandi.github.io/noether/)
├── TUTORIAL_README.md     # Full 8-chapter compiler-verified language tutorial
└── README.md              # This file
```

---

## Documentation

- **Full Chapter-Wise Tutorial**: See [`TUTORIAL_README.md`](TUTORIAL_README.md) (every `.nth` snippet is verified by `noether check`), or visit the interactive web tutorial at [`index.html`](https://arna07nandi.github.io/noether/).
- **Technical Paper**: Located in `noether-v1.6/docs/`.
