# Phase 7 — Advanced Reproducible Benchmark Report (Noether v0.3)

## 1. Environment & Reproducibility Command
- **Hardware / OS:** `Linux-6.12.105+-x86_64-with-glibc2.36`
- **Compilers:** `gcc 12.2.0`, `g++ 12.2.0`, `Python 3.11.2`, `SymPy 1.13.3`, `Z3 5.5.0`
- **Flags:** `-std=c99 -O2 -lm` (Noether) vs `-std=c++17 -O2` (Strong-Typed C++17)
- **Command:** `python3 benchmarks/run_v03_benchmarks.py` (raw data preserved in `benchmarks/results_v03.json`)

## 2. Phase 3 SROA Scalarized C99 vs Legacy v0.2 Struct C99 vs Strong-Typed C++17
Workload: 200,000 RK4 steps (`40.0 s @ 0.2 ms`) of 3-state coupled electromechanical `ManipulatorV03` with 200 Hz PID ticks, 3 monomorphized generic specializations (`clamp_sym<rad*s>`, `clamp_sym<V>`, `frame_midpoint<m, World>`), and 3D $SO(3)$ kinematics (7 repeated trials):

| Implementation | Median Wall Time | Std Dev ($\sigma$) | Min – Max | Binary Size | Output |
|---|---|---|---|---|---|
| **Noether v0.3 SROA Scalarized (Monitor OFF)** | **13.35 ms** | 0.11 ms | 13.25 – 13.55 ms | 20,680 B | `1.237161 J` |
| **Strong-Typed C++17 (`-O2`)** | **13.58 ms** | 0.11 ms | 13.36 – 13.69 ms | 20,440 B | `1.237161 J` |
| **Noether v0.3 SROA Scalarized (Monitor ON)** | **14.69 ms** | 0.16 ms | 14.59 – 15.03 ms | 20,680 B | `1.237161 J` |
| **Noether v0.2 Legacy Struct (Monitor OFF)** | **19.54 ms** | 0.12 ms | 19.48 – 19.81 ms | 20,688 B | `1.237161 J` |

- **SROA Optimization Gain:** **`1.46×` speedup** over v0.2 Struct C99 (`19.54 ms` → `13.35 ms`), achieving **`0.98×` parity (slightly faster than)** hand-written Strong-Typed C++17 (`13.58 ms`) with identical `1.237161 J` output and zero `-ffast-math`.
- **Runtime Monitoring Overhead (SROA):** Dropped from `19.93%` (v0.2) to **`10.04%` (`+1.34 ms`)** with `0 B` binary size growth.
- **Compilation Time Breakdown:** Noether frontend + SymPy symbolic Lie-derivative proof + 3 generic monomorphizations = `46.72 ms`; `gcc -O2` = `123.63 ms`; total = **`170.36 ms`** vs Strong C++17 `g++ -O2` = **`238.55 ms`**.

## 3. Z3 SMT Verification & Flagship Timing
- **Flagship #1 (`ManipulatorV03`):** `10.63 ms` frontend (3 monomorphized generics, exact symbolic Lie-derivative proof).
- **Flagship #2 (`EVPowertrain`):** `145.30 ms` total frontend; Z3 proved autonomous passivity (`113.79 ms`) and global energy positivity (`15.36 ms`).
- **Flagship #3 (`ThermalMOSFET`):** `29.48 ms` total frontend; Z3 proved Differential Barrier Certificate $T_{\text{dev}} \ge 298.15\text{ K}$ (`24.66 ms`).
