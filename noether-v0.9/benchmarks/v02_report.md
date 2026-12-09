# Phase 7 — Reproducible Benchmark & Validation Report (Noether v0.2)

## 1. Environment & Methodology
- **Hardware / OS:** `Linux-6.12.105+-x86_64-with-glibc2.36`
- **Compilers:** `gcc (Debian 12.2.0-14+deb12u1) 12.2.0`, `g++ 12.2.0`, `Python 3.11.2`, `SymPy 1.13.3`
- **Flags:** `-std=c99 -O2 -lm` (Noether C99 backend) vs `-std=c++17 -O2` (Strong-Typed C++17)
- **Script & Raw Data:** `benchmarks/run_v02_benchmarks.py` → `benchmarks/results_v02.json`

## 2. Static Verification Precision & Recall (15 Adversarial Cases: 12 Bugs + 3 Valid Tricky Programs)
- **Noether v0.2:** **TP = 12, FP = 0, TN = 3, FN = 0 → Precision = 1.00, Recall = 1.00 (100%)**
- **Strong-Typed C++17 (`flagship_strong_typed.cpp`):** **5/12 (41.7%)** static recall (catches unit, `sin`, frame, compose, and copy bugs; misses dropped/early-return/asymmetric conservation leaks, non-conjugate ports, flipped damping sign, missing back-EMF, and incompatible symplectic integrator).
- **Raw C++17 & Python:** **0/12 (0.0%)** static recall.

## 3. Performance, Runtime Monitoring Overhead & Binary Size (200,000 Steps, 5 Trials)
Workload: 3-state coupled electromechanical `AutonomousManipulator` (`40.0 s` @ `dt = 0.2 ms`, 200 Hz PID ticks, 3D SO(3) quaternion kinematics, linear battery audit).

| Configuration | Median Wall Time | Min – Max (5 trials) | Binary Size | Compile Time | Final Hamiltonian |
|---|---|---|---|---|---|
| **Noether v0.2 (Monitor ON)** | **23.83 ms** | 23.71 – 24.29 ms | 20,784 B | 147.46 ms | `1.237161 J` |
| **Noether v0.2 (Monitor OFF)** | **19.87 ms** | 19.80 – 19.97 ms | 20,728 B | 147.46 ms | `1.237161 J` |
| **Strong-Typed C++17 (`-O2`)** | **13.55 ms** | 13.49 – 13.82 ms | 20,440 B | 259.43 ms | `1.237161 J` |

- **Measured Runtime Monitoring Overhead:** **`+19.93%` (`+3.96 ms` over 200k steps)** and **`+56 bytes`** in binary size.
- **Honest Gap Analysis:** Noether (Monitor OFF) is ~6.3 ms slower than Strong C++17 on this 3-state loop because Noether passes a struct pointer to `nth_rhs_*` and evaluates 3 explicit runtime invariants + clamps inside the step loop, whereas the C++17 benchmark inlined the lambda over scalar registers. Marking `nth_rhs_*` `static inline` in v0.3 will close this gap. Meanwhile, Noether compiles **1.76× faster** than C++17 templates even while running SymPy symbolic Lie-derivative proofs.

## 4. Analytical Numerical Validation
- **Undamped Oscillator ($E_0 = 2.0\text{ J}, T = 100\text{ s}, \Delta t = 0.05\text{ s}$):**
  - `implicit_midpoint` (Full-Jacobian Newton): **`2.000000 J`** (`0.0` error — exact quadratic Hamiltonian symplecticity!)
  - `rk4`: `1.999945 J` (`5.5e-5 J` drift)
  - `symplectic` (Störmer-Verlet): `1.996558 J` (`3.4e-3 J` bounded oscillation)
- **Stiff RC Circuit ($\tau = 1\text{ ms}, \Delta t = 10\text{ ms}, |h\lambda| = 10$):**
  - Exact $E(0.2\text{ s}) = 9.58 \times 10^{-177}\text{ J}$
  - `implicit_midpoint`: **`0.000000 J`** (A-stable!)
  - `rk4`: **Exploded to `1.798e+96 J`**

## 5. Investigation of Floating-Point Reproducibility ("Bit-Exact Agreement" Caveat)
Our v0.1 claim of "bit-exact agreement" across Noether interpreter, C99, Python, and C++17 requires an important scientific qualification:
- All four match to **6 decimal places (`1.237161 J`)** under IEEE-754 binary64 with `-O2` (no `-ffast-math`, no `-mfma`) because the arithmetic expressions follow identical parenthesization and left-to-right evaluation.
- True 64-bit ULP-level bit-exactness is **not guaranteed** across architectures or compiler flags if FMA contraction (`-ffp-contract=fast`), `-ffast-math`, or differing `libm` `sin()`/`cos()` implementations are enabled. Noether v0.2 therefore documents IEEE-754 without `-ffast-math` as an explicit `[ASM]` assumption in `noether verify`.
