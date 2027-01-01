# Noether v1.2.0: Undefined-Behavior-Free Arithmetic, Embedded HIL Fault Latching, Strict `-Werror` Codegen, and In-Process Monotonic Benchmarking

**Version:** 1.2.0  
**Date:** December 9, 2026  
**Compiler Architecture:** Python 3.11+ Frontend, SymPy Symbolic Algebra & CSE, Z3 SMT (`QF_NRA` / `QF_FP`), Hardened ISO C99 AOT Backend (`gcc -std=c99 -O2 -Wall -Wextra -Werror`)  
**Verification Status:** 91/91 v1.2 automated tests passing (645/645 cumulative across v0.1–v1.2); 66/66 `-Wall -Wextra -Werror` builds across 22 examples × 3 targets (native SROA, `--no-scalarize`, freestanding embedded HIL); 22/22 bit-exact interpreter-vs-native parity; 0 UBSan diagnostics; 0 raw Python tracebacks.

---

## 1. Motivation: External Adversarial Audit of v1.1.0

Following the release of Noether v1.1.0 (81/81 tests passing, 22/22 examples bit-exact, all 4 v1.0 bugs resolved), an external adversarial stress-test harness was executed against `noether-v1.1` using differential fuzzing, GCC UndefinedBehaviorSanitizer (`-fsanitize=undefined`), strict `-Wall -Wextra -Werror` compilation, bare-metal `-ffreestanding` builds, deep AST/recursion probes, and in-process timing checks.

That audit surfaced **12 concrete defects** spanning semantic divergence, undefined behavior, missing runtime guards, embedded codegen omissions, and benchmark methodology:

| # | Defect Reported in v1.1.0 | Root Cause | Noether v1.2.0 Resolution |
|---|---|---|---|
| 1 | Integer `/` and `%` diverge across backends (`-7 / 30`: `-1` vs `0`; `50 % -20`: `-10` vs `10`) | Interpreter used Python floor division (`//`, `%`) while C99 truncates toward zero | Implemented exact ISO C99 truncation-toward-zero `_i64_div_trunc` / `_i64_mod_trunc` in `interpreter.py`; verified with 38 signed cases (30 random fuzz) |
| 2 | `i64` signed overflow diverges & triggers C99 UB (UBSan confirmed) | Arbitrary-precision Python `int` vs unchecked C99 `int64_t` arithmetic | Added 64-bit bounds checks in `interpreter.py` and UBSan-clean `nth_add_i64`, `nth_sub_i64`, `nth_mul_i64`, `nth_div_i64`, `nth_mod_i64`, `nth_neg_i64` in `codegen_c.py` → `IntegerOverflowError` |
| 3 | `sqrt(-4.0)` prints raw Python `ValueError` traceback | Unchecked `math.sqrt` / `math.exp` in interpreter and libm `sqrt`/`exp` in C99 | Added `_safe_sqrt`/`_safe_exp` (interpreter) and `nth_sqrt_f64`/`nth_exp_f64` (C99) → clean `MathDomainError` with zero tracebacks |
| 4 | Deep expressions (~100 nested parens or 500-term sum) crash with `RecursionError` | Default Python recursion limit (1000) + unbounded recursive descent | Raised recursion limit to 10,000 in `__init__.py` (so 500-term sums succeed) and added explicit `MAX_EXPR_DEPTH = 256` parser guard (`SyntaxError`) + CLI `RecursionError` catch |
| 5 | Unbounded recursion crashes interpreter & hangs native binary | No call-depth tracking in either runtime | Added `MAX_CALL_DEPTH = 1000` guard (`_call_depth` in interpreter, `nth_call_depth` in C99) → `StackOverflowError` in both backends |
| 6 | `dt = 0` crashes interpreter; negative `dt` / `duration` silently ignored | No static or runtime validation on `simulate()` time parameters | Enforced `dt > 0` and `duration >= 0` statically in `typechecker.py` (for constants) and dynamically in `interpreter.py` & `codegen_c.py` → `SimulationConfigError` |
| 7 | `1.0e309` emits bare `inf` in C99 and fails `gcc` | Lexer accepted overflowing float literals without `isfinite()` check | Lexer rejects non-finite float literals with `FloatOverflowError`; C99 backend double-checks `math.isfinite()` |
| 8 | Embedded HIL silently returns `0.0` with `NTH_HIL_OK` on div-by-zero / OOB | Embedded helpers returned `0` without recording a fault status | Added latched `NthHilStatus fault_code` (`NTH_HIL_DIV_ZERO_ERR`, `NTH_HIL_OOB_ERR`, `NTH_HIL_MATH_DOMAIN_ERR`, `NTH_HIL_INT_OVERFLOW_ERR`, `NTH_HIL_STACK_OVERFLOW_ERR`, `NTH_HIL_CONFIG_ERR`) |
| 9 | Embedded C99 fails on `v06` (struct before typedef) and `08` (missing `NthPair`/`nth_split`/`nth_dissipate`) | Incomplete freestanding preamble and inverted typedef/function emission order | Emitted all builtin types, `NthArr_*`, `NthStruct_*` before functions and added `NthPair`, `nth_split`, `nth_dissipate` to `generate_embedded_hil()` |
| 10 | `--no-scalarize` fails on DAE examples (`'v_d' undeclared`) | Legacy `emit_hybrid_struct()` omitted `h.algs` and algebraic solver calls | Added full `h.algs` struct fields and `nth_solve_algs_<H>()` (closed-form + damped Armijo Newton) to `emit_hybrid_struct()` |
| 11 | 14/22 native C99 outputs fail `gcc -Wall -Wextra -Werror` on unused variables | Unused loop temporaries (`_y0_i`, `_bm_*`, `t_mid`, `_t_prev45`, `_t_prev_ra`, `t1`/`t2`, `_ev_fired`, unused params) | Guarded conditional temporaries and explicitly suppressed unused-parameter/variable diagnostics; 66/66 builds pass `-Wall -Wextra -Werror` |
| 12 | Benchmark timed OS process startup instead of compute | `subprocess.run()` measured process spawn jitter | Replaced with in-process `clock_gettime(CLOCK_MONOTONIC)` C99 timing harnesses (`benchmarks/run_v12_benchmarks.py`) |

---

## 2. Semantic & Runtime Hardening Architecture

### 2.1 UBSan-Free 64-Bit Signed Integer Arithmetic & Truncation Parity

In Noether v1.2.0, `i64` arithmetic is defined identically across both the reference interpreter and the native C99 backend:
- **Range:** Signed two's-complement 64-bit interval $[-2^{63}, 2^{63}-1]$. Every overflow in `+`, `-`, `*`, unary `-` (`-INT64_MIN`), `/` (`INT64_MIN / -1`), and `%` (`INT64_MIN % -1`) deterministically traps with `IntegerOverflowError`.
- **Division & Modulo:** Both backends implement ISO C99 truncation toward zero:
  $$q = \operatorname{trunc}(a / b), \qquad r = a - q \cdot b$$
  ensuring $-7 / 30 = 0$, $-7 \bmod 30 = -7$, and $50 \bmod (-20) = 10$ identically in Python and C99.
- **Zero Undefined Behavior:** All C99 helpers (`nth_add_i64`, `nth_sub_i64`, `nth_mul_i64`, `nth_neg_i64`, `nth_div_i64`, `nth_mod_i64`) perform pre-operation range checks against `INT64_MAX` and `INT64_MIN` before executing the signed operator, passing GCC `-fsanitize=undefined -fno-sanitize-recover=all` with zero sanitizer errors.

### 2.2 Fault-Latching Bare-Metal Embedded HIL (`--target embedded`)

For safety-critical Hardware-in-the-Loop (HIL) targets where `stdio.h`, `malloc`, and `exit()` are forbidden, silently returning `0.0` on a division by zero or out-of-bounds array index is unacceptable. Noether v1.2.0 extends `NthHilStatus` to a 9-state fault enum:

```c
typedef enum {
    NTH_HIL_OK = 0,
    NTH_HIL_INVARIANT_ERR = 1,
    NTH_HIL_BALANCE_ERR = 2,
    NTH_HIL_DIV_ZERO_ERR = 3,
    NTH_HIL_OOB_ERR = 4,
    NTH_HIL_MATH_DOMAIN_ERR = 5,
    NTH_HIL_INT_OVERFLOW_ERR = 6,
    NTH_HIL_STACK_OVERFLOW_ERR = 7,
    NTH_HIL_CONFIG_ERR = 8
} NthHilStatus;
```

Every `NthHil_<System>` state struct carries a sticky `NthHilStatus fault_code` field initialized to `NTH_HIL_OK`. If any checked operation triggers a fault during `nth_hil_<System>_step()`, the fault is latched into `c->fault_code`, state integration is aborted before corrupting state registers, and all subsequent calls to `step()` immediately return the latched fault code until explicit re-initialization via `nth_hil_<System>_init()`.

---

## 3. Empirical Evaluation & In-Process Benchmarks

All measurements were collected on `Linux-6.12.105+-x86_64-with-glibc2.36` (Python 3.11.2, GCC 12.2.0, SymPy 1.13.3, Z3 5.5.0) using `benchmarks/run_v12_benchmarks.py` with in-process `clock_gettime(CLOCK_MONOTONIC)` timing (20 warmups + 200 timed iterations for hybrid simulation; 10,000,000 iterations for checked operator microbenchmarks).

### 3.1 In-Process Simulation & Checked-Operator Performance

| Benchmark | Workload | In-Process Mean | Std / Spread | Binary / Object Size |
|---|---|---:|---:|---:|
| `v11_dc_servo_plant.nth` (`DCServo`, RK4) | 0.5 s @ 0.2 ms (2,500 steps, 4 states, 1 kHz PI tick, 3 invariants) | **0.0995 ms** (99.5 µs) | ±0.0046 ms (min 0.0893, p50 0.0975, p95 0.1084 ms) | Native: `24,600 B` / Embedded `.o`: `3,496 B` |
| Checked `i64` addition (`nth_add_i64`) | 10,000,000 in-process ops (UBSan-clean) | **0.602 ns/op** | Deterministic | Inlined (`static inline`) |
| Checked `f64` div + bounds check | 10,000,000 in-process ops (`nth_div_f64` + `nth_bounds_check`) | **2.383 ns/op** | Deterministic | Inlined (`static inline`) |

Eliminating OS process-startup noise reveals that the scalarized C99 `DCServo` simulation executes in **99.5 µs** per full 0.5 s electromechanical run (compared to the previous process-spawn-dominated `0.69 ms` figure), while retaining exact `0.000761 J` final stored energy parity with the interpreter.

### 3.2 Strict `-Wall -Wextra -Werror` & Multi-Version Audit Matrix

| Verification Gate | Scope | Result |
|---|---|---|
| Native SROA (`-std=c99 -O2 -Wall -Wextra -Werror`) | All 22 examples | **22/22 PASS (0 warnings)** |
| Legacy `--no-scalarize` (`-std=c99 -O2 -Wall -Wextra -Werror`) | All 22 examples (incl. 5 DAE systems) | **22/22 PASS (0 warnings)** |
| Freestanding Embedded HIL (`-ffreestanding -Wall -Wextra -Werror`) | All 22 examples (incl. `08` & `v06`) | **22/22 PASS (0 warnings)** |
| Interpreter vs. Native C99 stdout parity | All 22 examples + 38 signed integer fuzz cases | **100% bit-exact** |
| UBSan (`-fsanitize=undefined -fno-sanitize-recover=all`) | All 6 `i64` overflow edge cases | **6/6 clean `IntegerOverflowError`, 0 UB** |
| Cumulative Regression Suite (`v0.1` – `v1.2`) | 12 versioned folders, 386 `.py` files | **645/645 PASS (0 syntax errors)** |

---

## 4. Conclusion

Noether v1.2.0 closes every semantic, safety, codegen, and measurement gap exposed by external adversarial fuzzing and sanitizer testing—achieving **66/66 zero-warning `-Werror` builds** across native, non-scalarized, and freestanding embedded targets, **UBSan-clean 64-bit integer parity**, **sticky HIL fault latching**, and **sub-100-microsecond** in-process electromechanical plant simulation.
