# Noether Full Codebase Audit Report (`v0.1` through `v0.9`)

**Audit Date:** 2026-12-07  
**Environment:** `Linux-6.12.105+-x86_64-with-glibc2.36`, `Python 3.11.2`, `gcc (Debian 12.2.0-14+deb12u1) 12.2.0`, `SymPy 1.13.3`, `Z3 5.5.0`

## 1. Cross-Version Integrity Matrix

Every `.py` module across all 9 versioned compiler repositories was byte-compiled (`py_compile`, `doraise=True`) and every version's independent `unittest` suite was executed in full:

| Version | Directory | `.py` Files Checked | Syntax Errors | Tests Executed | Status |
| :---: | :--- | :---: | :---: | :---: | :---: |
| `v0.1` | `noether/` | `15` | `0` | `14 / 14` | **PASS** |
| `v0.2` | `noether-v0.2/` | `21` | `0` | `25 / 25` | **PASS** |
| `v0.3` | `noether-v0.3/` | `24` | `0` | `33 / 33` | **PASS** |
| `v0.4` | `noether-v0.4/` | `26` | `0` | `41 / 41` | **PASS** |
| `v0.5` | `noether-v0.5/` | `30` | `0` | `47 / 47` | **PASS** |
| `v0.6` | `noether-v0.6/` | `32` | `0` | `52 / 52` | **PASS** |
| `v0.7` | `noether-v0.7/` | `34` | `0` | `57 / 57` | **PASS** |
| `v0.8` | `noether-v0.8/` | `36` | `0` | `63 / 63` | **PASS** |
| `v0.9` | `noether-v0.9/` | `39` | `0` | `68 / 68` | **PASS** |
| **Total** | **9 versions** | **`257`** | **`0`** | **`400 / 400`** | **ALL PASS** |

Additionally, all **8** persisted benchmark JSON files in `noether-v0.9/benchmarks/` parsed cleanly as valid JSON.

## 2. Defects Discovered & Fixed During v0.9 Double-Check Audit

1. **Latent `implicit_midpoint` DAE Algebraic Update Gap (`codegen_c.py`):** During the v0.9 analytical-vs-FD Jacobian benchmark on the 4-state Index-3 `CartesianPendulum`, inspection revealed that `nth_sim_<H>_imp` had not been invoking `emit_solve_algs(mm)` inside its midpoint Newton loop (leaving algebraic multipliers frozen at step start during FD perturbations). Fixed in `noether-v0.9/src/noether/codegen_c.py` so both analytical and FD branches evaluate consistent algebraic states at $t_{\text{mid}}$.
2. **Elimination of `libm` `pow()` Overhead in Analytical Jacobians (`jacobian.py`):** SymPy's default `sp.ccode()` emitted `pow(x, 2)` and `pow(x, 4)` inside inner Newton loops, causing a `3.56×` slowdown on `implicit_midpoint` (`6.99 ms` vs `1.96 ms`). Replacing integer powers $2, 3, 4$ with inline multiplications via `_FastC99Printer(C99CodePrinter)` delivered verified speedups on both `radau` (`1.36×`) and `implicit_midpoint` (`1.19×`).
3. **Adaptive Radau IIA(3,2) Embedded Error Order (`interpreter.py`, `codegen_c.py`):** Upgrading the L-damped error filter from the 1st-order Backward Euler difference $\frac{3}{4}h(f_1 - f_2)$ to the exact $O(h^3)$ embedded Radau IIA(3,2) difference $h(-\frac{1}{2}f_0 + \frac{3}{4}f_1 - \frac{1}{4}f_2)$ cut stiff-transient step counts by **`15.3×`** (`8,779` → `573` steps on `StiffDecay`) while preserving L-damped stability on ultra-stiff modes.
