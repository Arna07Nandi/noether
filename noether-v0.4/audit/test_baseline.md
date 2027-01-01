# Phase 1 — v0.1 Test & Benchmark Baseline

*Reproduced cleanly on 2026-12-07 on `Linux-6.12.105+-x86_64`, `gcc 12.2.0`, `Python 3.11.2`.*

- **Unit & Differential Test Suite (`tests/test_noether.py`):** 14/14 passing in `0.381s` (interpreter == native C99 on all positive tests; 7 negative compile-fail tests verified).
- **Example Programs (`examples/01..10`):** 10/10 passing identically in interpreter and native C99.
- **Benchmark Baseline (`benchmarks/results.json`):**
  - Defect detection: 10/10 Noether vs 0/10 raw C++17 vs 0/10 Python.
  - 1,000,000 RK4 steps + 20k ticks: Noether Native `64.79 ms` vs C++17 `-O2` `64.69 ms` (`1.00×`) vs Python `904.28 ms` (`14.0×`).
  - Compilation time: Noether `71.85 ms` vs `g++ -O2` `208.60 ms`.
  - Long-horizon oscillator (20,000 steps, `dt = 0.05 s`, $E_0 = 2.0\text{ J}$): Symplectic `1.999379 J` (`0.031%`), RK4 `1.999445 J` (`0.028%`), Naive Euler `5.352e+86 J`.

## What This Baseline Does NOT Prove
- Does **not** test whether physically inconsistent ODEs (valid units, valid ownership, broken energy balance) are caught.
- Does **not** test early-return linear conservation leaks.
- Does **not** test stiff ODE stability or incompatible integrator rejection.
- Does **not** compare against a *strongly-typed* C++17 or Rust competitor.
- Does **not** measure runtime monitoring overhead or binary size.
