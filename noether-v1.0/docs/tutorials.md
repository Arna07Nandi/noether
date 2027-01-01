# Noether Installation, Quickstart & Tutorials

## Installation
Requirements: **Python 3.11+** and **GCC (`gcc`)** for native C99 AOT compilation.
```bash
# Add Noether CLI to your PATH
export PATH="$PWD/noether/bin:$PATH"

# Verify installation
noether check examples/10_flagship_robot_arm_cps.nth
noether run --native examples/10_flagship_robot_arm_cps.nth
```

## CLI Commands
- `noether check <file.nth>` — Static SI dimension, 3D frame, port-conjugacy, and linear conservation check.
- `noether run <file.nth>` — Run via reference interpreter.
- `noether run --native <file.nth>` — Compile to C99 (`gcc -O2 -lm`) and execute natively.
- `noether build <file.nth> -o <out_bin> [--emit-c out.c]` — Produce standalone native binary.
- `noether ir <file.nth>` — Inspect physics-erased Noether Intermediate Representation (`NIR`).

## Tutorial 1: Zero-Cost SI Dimensions
Attach units with `[unit]`. Metric prefixes (`ms`, `cm`, `km`, `kW`) and imperial units (`ft`, `lbf`) auto-scale to canonical SI at compile time and erase to raw `double`:
```noether
let d: m = 250.0 [cm] + 0.5 [m]; // 3.0 m
let t: s = 500.0 [ms];           // 0.5 s
let v: m/s = d / t;              // 6.0 m/s
```

## Tutorial 2: Compile-Time 3D Coordinate Frames
Declare nominal frames with `frame Name;` and transform vectors safely with `Transform<From -> To>`:
```noether
frame World;
frame Tool;
let p_tool: Vec3<m, Tool> = vec3(1.0, 0.0, 0.0) [m @ Tool];
let tf: Transform<Tool -> World> = transform(Tool, World, 2.0 [m], 0.0 [m], 0.0 [m], 90.0 [deg]);
let p_world: Vec3<m, World> = apply(tf, p_tool);
```

## Tutorial 3: Linear Physical Conservation (`conserved<Dim>`)
Conserved quantities (`J`, `C`, `kg`) must be used **exactly once**:
```noether
let bat: conserved<J> = source(100.0 [J]);
let (work, heat) = split(bat, 0.85);
print("Work (J):", measure(work));
dissipate(work);
dissipate(heat);
```

## Tutorial 4: Hybrid Continuous-Discrete Systems
Unite ODEs (`der`) and discrete real-time controllers (`tick every`) in one `hybrid` block:
```noether
hybrid Pendulum {
    state theta: rad = 0.5 [rad];
    state omega: rad/s = 0.0 [rad/s];
    der theta = omega;
    der omega = -9.81 [m/s^2] * sin(theta) * 1.0 [rad] / 1.0 [m];
    energy = 0.5 * 1.0 [kg] * 1.0 [m^2] * (omega * omega) / (1.0 [rad^2])
           + 1.0 [kg] * 9.81 [m/s^2] * 1.0 [m] * (1.0 - cos(theta));
}
```
