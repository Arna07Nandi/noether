# Noether Design Decisions & Architectural Rationale

1. **Why C99 AOT Compilation + Reference Interpreter (instead of LLVM Python bindings or pure interpreter)?**
   - In our environment, `gcc 12.2.0` is natively installed while LLVM bindings are absent. Compiling `NIR` → clean C99 → `gcc -O2` delivers **genuine native machine-code performance**, zero-allocation real-time loops, trivial embedded MCU portability (C99 runs on every microcontroller on Earth), and auditable generated code—while our reference interpreter gives instant feedback and differential testing (comparing interpreter output vs. compiled native binary output!).
2. **Why Strict Linear Types (`use == 1`) instead of Rust-style Affine Types (`use <= 1`) for `conserved<Dim>`?**
   - In memory management, dropping a value frees memory (safe). In physics, silently dropping `50 [J]` of energy or `2 [kg]` of mass violates the First Law of Thermodynamics / conservation of mass! Strict linearity forces every conserved quantity to be accounted for via `transfer`, `split`, `merge`, or explicit `dissipate` (heat/entropy sink).
3. **Why Track `rad` as an 8th Dimension Exponent with Power-Conjugate Exemption?**
   - Tracking `rad` distinguishes torque (`N*m = kg*m^2/s^2`) from angular velocity (`rad/s`) and frequency (`Hz = 1/s`) in kinematics, while allowing rotational power `torque * omega` (`N*m * rad/s`) to unify with `W` (`kg*m^2/s^3`) in power-conjugate ports and `sin(theta)` to require `rad` (catching degree/radian bugs at compile time!).
4. **Why Separate Continuous `der` and Discrete `tick every dt` (Superdense Hybrid Time)?**
   - Following Zélus (Bourke & Pouzet, 2013), keeping continuous RHS evaluation pure and aligning discrete controller updates to exact sample boundaries prevents solver instability and guarantees deterministic reproducibility.
5. **Why Nominal Coordinate Frames instead of Structural?**
   - Two distinct 3D frames (`CameraLeft` and `CameraRight`) have identical mathematical structure ($\mathbb{R}^3$) yet must never be conflated. Nominal frame tags (`frame CameraLeft; frame CameraRight;`) catch bugs that structural typing would miss.
