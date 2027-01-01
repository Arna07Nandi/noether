# Noether v1.6.0 — Complete Language Tutorial

> **Physical-Contract Typing + Pure `--fp32` Analytical-CSE Radau IIA HIL + Dual-Theory Z3 (`QF_NRA` & `QF_FP`) + FMI 3.0.2 FMU & Validator**

Every `.nth` snippet in this tutorial is automatically verified by `noether check` in `tests/test_v15_fmi302_and_audit_fixes.py` (blocks marked `// expect-error:` are verified to fail with the documented compile-time error).

---

## Table of Contents

1. [Chapter 1: Installation, CLI & First Program](#chapter-1-installation-cli--first-program)
2. [Chapter 2: SI Dimensional Analysis & Units](#chapter-2-si-dimensional-analysis--units)
3. [Chapter 3: Linear Conservation Ownership](#chapter-3-linear-conservation-ownership)
4. [Chapter 4: 3D Coordinate Frames & SO(3) Safety](#chapter-4-3d-coordinate-frames--so3-safety)
5. [Chapter 5: Hybrid ODE/DAE Systems & Integrators](#chapter-5-hybrid-odedae-systems--integrators)
6. [Chapter 6: Formal Verification (`QF_NRA` & `QF_FP`)](#chapter-6-formal-verification-qf_nra--qf_fp)
7. [Chapter 7: Modules, Visibility & `noether.toml`](#chapter-7-modules-visibility--noethertoml)
8. [Chapter 8: Freestanding Embedded HIL (`--fp32`), FMI 3.0.2 FMU & Benchmarks](#chapter-8-freestanding-embedded-hil---fp32-fmi-302-fmu--benchmarks)

---

## Chapter 1: Installation, CLI & First Program

### Prerequisites
- **Python 3.11+**
- **SymPy >= 1.13** and **Z3 >= 4.12** (installed via `pip install -e .`)
- **GCC** or **Clang** with ISO C99 support (`-std=c99`) for native, embedded HIL, and FMI 3.0.2 `.fmu` compilation

### Installation & Baseline Verification

```bash
git clone https://github.com/Arna07Nandi/noether.git
cd noether/noether-v1.6
pip install -e .

./bin/noether version
# Noether v1.6.0 (Physical-Contract Typing + Pure FP32 Analytical-CSE HIL + FMI 3.0.2)

./bin/noether test
```

### Your First `.nth` Program

Save the following as `hello_physics.nth`:

```noether
fn kinetic_energy(mass: kg, speed: m/s) -> J {
    return 0.5 * mass * speed * speed;
}

fn main() {
    let m: kg = 2.5 [kg];
    let v: m/s = 12.0 [m/s];
    let ke: J = kinetic_energy(m, v);
    print("Kinetic energy (J):", ke);
}
```

Check, run in the reference interpreter, and compile to native C99:

```bash
./bin/noether check hello_physics.nth
./bin/noether run hello_physics.nth
./bin/noether run --native hello_physics.nth
./bin/noether build hello_physics.nth -o hello_bin
```

---

## Chapter 2: SI Dimensional Analysis & Units

Every physical scalar carries a compile-time 7-tuple of SI base exponents (`[M, L, T, I, Θ, N, J]`). Imperial-to-SI conversions (`km`, `min`, `lbf`, `deg`) are scaled at compile time and erased completely before C99 emission.

```noether
fn main() {
    let distance: m = 1.5 [km] + 250.0 [m];
    let elapsed: s = 2.0 [min] + 30.0 [s];
    let avg_speed: m/s = distance / elapsed;

    let thrust_us: N = 100.0 [lbf];
    let thrust_eu: N = 500.0 [N];
    let total_thrust: N = thrust_us + thrust_eu;

    print("Average speed (m/s):", avg_speed);
    print("Total thrust (N):", total_thrust);
}
```

### Compile-Time Dimensional Rejection

```noether
// expect-error: DimensionMismatchError
fn main() {
    let dist: m = 10.0 [m];
    let elapsed: s = 2.0 [s];
    let bad: m = dist + elapsed;
    print(bad);
}
```

---

## Chapter 3: Linear Conservation Ownership

Conserved physical quantities (`conserved<J>`) follow linear ownership semantics: they cannot be duplicated or silently dropped. Every Joule created via `source(...)` must be accounted for through `split(...)`, `merge(...)`, `measure(...)`, and `dissipate(...)`.

```noether
fn inverter_stage(e_in: conserved<J>, efficiency: f64) -> conserved<J> {
    let (e_ac, e_sw_loss) = split(e_in, efficiency);
    dissipate(e_sw_loss);
    return e_ac;
}

fn main() {
    let battery_draw: conserved<J> = source(500.0 [kJ]);
    let regen_capture: conserved<J> = source(40.0 [kJ]);
    let total_input: conserved<J> = merge(battery_draw, regen_capture);

    let after_inverter: conserved<J> = inverter_stage(total_input, 0.96);
    let delivered: J = measure(after_inverter);
    dissipate(after_inverter);

    print("Delivered energy (J):", delivered);
}
```

---

## Chapter 4: 3D Coordinate Frames & SO(3) Safety

Coordinate frames are nominal compile-time types declared with `frame`. Adding or assigning vectors across frames fails unless transformed through `Transform<From -> To>`.

```noether
frame World;
frame RobotBase;
frame Lidar;

fn main() {
    let obs_lidar: Vec3<m, Lidar> = vec3(2.0, 0.5, 0.0) [m @ Lidar];

    let tf_lidar_to_base: Transform<Lidar -> RobotBase> =
        transform(Lidar, RobotBase, 0.3 [m], 0.0 [m], 0.4 [m], 0.0 [rad]);
    let tf_base_to_world: Transform<RobotBase -> World> =
        transform(RobotBase, World, 5.0 [m], 2.0 [m], 0.0 [m], 90.0 [deg]);

    let tf_lidar_to_world: Transform<Lidar -> World> = compose(tf_base_to_world, tf_lidar_to_base);
    let obs_world: Vec3<m, World> = apply(tf_lidar_to_world, obs_lidar);

    print("Obstacle in World frame (m):", obs_world);
    print("Distance from origin (m):", norm(obs_world));
}
```

---

## Chapter 5: Hybrid ODE/DAE Systems & Integrators

A `hybrid` block unifies `param`, `state`, `input`, `energy = ...;`, `assume`, `prove`, `invariant`, continuous derivatives (`der x = ...;`), and discrete periodic ticks (`tick every <dt> { ... }`).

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

## Chapter 6: Formal Verification (`QF_NRA` & `QF_FP`)

`noether verify` audits every `hybrid` block across both ideal reals (`QF_NRA`) and IEEE-754 binary64 floating point (`QF_FP`), and exports standalone `.smt2` proof obligations for independent checking:

```bash
./bin/noether verify examples/v13_embedded_hil_stiff_plant.nth \
    --json \
    --emit-smt ./proof_artifacts/

z3 proof_artifacts/StiffThermalDamper_qf_fp.smt2
# unsat
```

---

## Chapter 7: Modules, Visibility & `noether.toml`

Create a multi-file project with `./bin/noether new rotor_demo`. Functions are module-private by default; export public APIs with `pub fn` and call them via qualified module paths (`controller::pd_torque`):

### `noether.toml`

```toml
[package]
name = "rotor_demo"
version = "0.1.0"
edition = "noether-1.6"

[paths]
include = ["src"]

[dependencies]
```

### Standard Library Imports

```noether
import physics;
import control;

fn main() {
    let ke: J = kinetic_energy(1500.0 [kg], 20.0 [m/s]);
    let tau: N*m = pd_torque(1.0 [rad], 0.4 [rad], 0.2 [rad/s], 25.0 [N*m/rad], 3.0 [N*m*s/rad], 20.0 [N*m]);
    print("Kinetic Energy (J):", ke);
    print("PD Controller Torque (N*m):", tau);
}
```

---

## Chapter 8: Freestanding Embedded HIL (`--fp32`), FMI 3.0.2 FMU & Benchmarks

### 1. Freestanding Embedded HIL & Pure Single-Precision Cortex-M4F `--fp32`

In Noether v1.6.0, `--fp32` maps all embedded math helpers (`fabsf`, `sqrtf`, `expf`, `sinf`, `cosf`) to single-precision `float` so compiled `.o` objects pull **zero** double-precision libm symbols (`sqrt`, `exp`, `fabs`).

```bash
# Double-precision (fp64)
./bin/noether build --target embedded --hil-integrator radau examples/v11_dc_servo_plant.nth -o build/dc_servo_hil.c

# Pure single-precision Cortex-M4F (fp32, sizeof(nth_real_t) == 4, 0 double libm calls)
./bin/noether build --target embedded --fp32 --hil-integrator radau examples/v11_dc_servo_plant.nth -o build/dc_servo_hil_fp32.c

gcc -std=c99 -O2 -ffreestanding -Wall -Wextra -Werror -c build/dc_servo_hil_fp32.c
```

### 2. FMI 3.0.2 ABI-Compliant Co-Simulation `.fmu` Archive & Offline Validator

```bash
./bin/noether build --target fmu --hil-integrator radau examples/v13_embedded_hil_stiff_plant.nth -o build/stiff_fmu
# Emits build/stiff_fmu/StiffThermalDamper.fmu containing:
#   - modelDescription.xml (fmiVersion="3.0", CoSimulation)
#   - sources/ (fmi3_noether.h, fmi3_wrapper.c, *_hil.h, *_hil.c)
#   - binaries/x86_64-linux/StiffThermalDamper.so (compiled with -shared -fPIC -Werror)

# Validate ZIP safety, FMI 3.0.2 XML rules, 18 C API symbols, and live dlopen DoStep
./bin/noether validate-fmu build/stiff_fmu/StiffThermalDamper.fmu --exec --json
```

### 3. Single-Host Reference HIL Benchmarks

Measured in-process via `clock_gettime(CLOCK_MONOTONIC)` over 20,000 steps/run (median of 5) on `Linux-6.12.105+-x86_64` with `gcc 12.2.0 -std=c99 -O2 -ffreestanding -Wall -Wextra -Werror` (`benchmarks/results_v16.json`). Absolute `ns/step` depends on host hardware; run `./bin/noether bench` to measure locally:

| Plant | Precision | `.o` Size | Euler | RK4 | Analytical-CSE Radau IIA |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `DCServo` (4 states, `dt = 0.2 ms`) | `fp64` | 12,432 B | 16.64 ns/step | 73.13 ns/step | **362.87 ns/step** |
| `DCServo` (4 states, `dt = 0.2 ms`) | `fp32` | 12,352 B | 19.52 ns/step | 80.93 ns/step | **111.84 ns/step** |
| `StiffThermalDamper` (2 states, `dt = 1 ms`) | `fp64` | 7,520 B | 11.86 ns/step | 43.22 ns/step | **100.35 ns/step** |
| `StiffThermalDamper` (2 states, `dt = 1 ms`) | `fp32` | 7,288 B | 11.23 ns/step | 40.05 ns/step | **98.57 ns/step** |
