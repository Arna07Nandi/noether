# Phase 1D — Mechanical Engineering Research Analysis

*Investigating 15 mechanical engineering subfields and where engineers repeatedly translate the same design intent across incompatible tools.*

## 1. Domain Breakdown

1. **Mechanical Design, CAD & Geometric Modelling:** Parametric geometry lives in SolidWorks, Fusion 360, Onshape (FeatureScript), OpenSCAD, or CadQuery (Python). Geometry is detached from physical dynamics, material constitutive laws, and control software. Changing a link length in CAD requires manually updating inertia tensors and URDF/Simulink/firmware constants.
2. **Computational Mechanics, FEA & Structural Analysis:** Engineers export STEP/IGES meshes from CAD into ANSYS, Abaqus, or FEniCS, redefine boundary conditions and material properties, and solve PDEs. Units are often implicit ("mm-tonne-s" vs "m-kg-s" in Abaqus—a notorious source of 1000x errors).
3. **Fluid Dynamics (CFD), Thermodynamics & Heat Transfer:** OpenFOAM, ANSYS Fluent, and CoolProp solve Navier-Stokes and energy-balance PDEs. Coupling thermal/fluid plant models to real-time embedded thermal management controllers requires exporting reduced-order models (FMUs/FMI) or lookup tables.
4. **Material Science:** Constitutive stress-strain, fatigue, and thermal conductivity models are encoded in incompatible vendor databases or ad-hoc Python/MATLAB scripts.
5. **Multibody Dynamics & Robotics:** Rigid-body kinematics and dynamics ($M(q)\ddot{q} + C(q,\dot{q})\dot{q} + g(q) = \tau$) are modeled in MuJoCo (MJCF XML), Drake (C++), Pinocchio, Adams, or Simscape Multibody. **Coordinate frame errors** (body frame vs. world frame, ENU vs. NED, left-handed vs. right-handed, active vs. passive rotations) are one of the highest-frequency bug classes in robotics and aerospace (documented by PhysFrame, ESEC/FSE 2021).
6. **Motion Planning & Control:** Trajectory optimization (CasADi, IPOPT, Crocoddyl) runs in Python/C++ using a *different* dynamics model than the simulator and a *different* representation than the onboard C++ controller.
7. **Manufacturing (CAM/CNC/Additive):** G-code is an imperative 1950s machine-tool instruction stream disconnected from CAD tolerances, cutting-force physics, and spindle thermal/power limits.
8. **Mechanical Simulation & Acausal Modeling (Modelica):** Modelica is the gold standard for equation-based multi-physics modeling (acausal connectors like `flange_a`, `pin_p` with across/through variables). However, as documented by Bourke & Pouzet (CDC 2010) and ModiGen (2025):
   - Global DAE index reduction and structural singularity errors are opaque and brittle.
   - Discrete-continuous mode switching (zero-crossings) lacks clean synchronous semantics.
   - Modelica is *not* a general-purpose software or embedded control language—deploying to real-time hardware requires FMI export or code-gen wrappers that strip high-level invariants.
9. **Digital Twins:** A digital twin requires the *same* physical model, units, frames, and conservation laws to run both in high-fidelity simulation and alongside live telemetry/control—yet today it is stitched together from CAD + Modelica/FMU + Python + C++ + MQTT/ROS.

## 2. Structural Gaps Identified in ME
- **Gap ME-1 (The Design-Intent Translation Tax):** The exact same physical system (e.g., a 2-DOF robotic arm or EV thermal loop) is rewritten 4–5 times: CAD (geometry) → FEA/Modelica (physics) → MATLAB/Python (control design) → C++/C (real-time firmware). Every manual translation introduces drift.
- **Gap ME-2 (Coordinate Frame & Sign-Convention Errors):** Adding a force in `end_effector` frame to a gravity vector in `world` frame compiles cleanly in C++, Python, Julia, and MATLAB—resulting in silent physical nonsense or hardware damage.
- **Gap ME-3 (Unchecked Conservation Laws):** Energy ($\dot{H} = u^T y - d \le u^T y$), momentum, and mass conservation are the bedrock of mechanical engineering, yet simulation and control code routinely leaks or creates energy due to sign errors, missing reaction terms, or non-symplectic integration—undetected by any compiler.
- **Gap ME-4 (Weak Unit & Dimensional Safety in Production Code):** While academic libraries (`Pint` in Python, `Unitful.jl` in Julia, `Boost.Units` in C++) exist, they either incur heavy runtime overhead (`Pint`), horrific template error messages (`Boost.Units`), or cannot bridge into embedded real-time targets and coordinate frames.
