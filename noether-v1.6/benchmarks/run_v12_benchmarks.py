"""Reproducible In-Process C99 Benchmark Suite for Noether v1.2.0.

Replaces process-startup subprocess timing with true in-process
`clock_gettime(CLOCK_MONOTONIC)` timing inside compiled C99 harnesses.
"""
from __future__ import annotations
import json
import os
import platform
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from noether.codegen_c import CCodeGen, compile_nir_to_binary, generate_embedded_hil
from noether.ir import lower_to_nir
from noether.modules import load_program_with_imports
from noether.typechecker import TypeChecker


def _time_c_harness(c_code: str, extra_flags=None) -> dict:
    extra_flags = extra_flags or []
    with tempfile.TemporaryDirectory() as td:
        cp = os.path.join(td, "bench.c")
        bp = os.path.join(td, "bench_bin")
        with open(cp, "w", encoding="utf-8") as f:
            f.write(c_code)
        cmd = ["gcc", "-std=c99", "-O2", "-D_POSIX_C_SOURCE=199309L", "-Wall", "-Wextra", "-Werror"] + extra_flags + [cp, "-o", bp, "-lm"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"Benchmark harness gcc failed:\n{r.stderr}")
        out = subprocess.run([bp], capture_output=True, text=True, check=True).stdout.strip()
        return json.loads(out)


def bench_dc_servo_inprocess() -> dict:
    ex_path = os.path.join(ROOT, "examples", "v11_dc_servo_plant.nth")
    prog, _ = load_program_with_imports(ex_path)
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)

    # Measure native binary & embedded .o sizes
    with tempfile.TemporaryDirectory() as td:
        c_p = os.path.join(td, "servo.c")
        b_p = os.path.join(td, "servo_bin")
        compile_nir_to_binary(nir, c_p, b_p)
        native_bin_bytes = os.path.getsize(b_p)

        ec_p = os.path.join(td, "servo_emb.c")
        eo_p = os.path.join(td, "servo_emb.o")
        with open(ec_p, "w", encoding="utf-8") as f:
            f.write(generate_embedded_hil(nir))
        subprocess.run(
            ["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", ec_p, "-o", eo_p],
            check=True,
        )
        embedded_obj_bytes = os.path.getsize(eo_p)

    # Build in-process monotonic-clock harness by stripping main() from generated C
    c_src = CCodeGen(nir, monitor_balance=True, scalarize=True).generate()
    main_idx = c_src.rindex("int main(void) {")
    c_prefix = "#include <time.h>\n" + c_src[:main_idx]
    harness = c_prefix + r"""
static int cmp_dbl(const void* a, const void* b) {
    double da = *(const double*)a, db = *(const double*)b;
    return (da > db) - (da < db);
}
int main(void) {
    const int WARMUP = 20, ITERS = 200;
    volatile double sink = 0.0;
    for (int i = 0; i < WARMUP; ++i) sink = nth_sim_DCServo(0.5, 0.0002, "rk4");
    double times_ms[200];
    double sum = 0.0;
    for (int i = 0; i < ITERS; ++i) {
        struct timespec t0, t1;
        clock_gettime(CLOCK_MONOTONIC, &t0);
        sink = nth_sim_DCServo(0.5, 0.0002, "rk4");
        clock_gettime(CLOCK_MONOTONIC, &t1);
        double ms = ((double)(t1.tv_sec - t0.tv_sec) * 1e3) + ((double)(t1.tv_nsec - t0.tv_nsec) * 1e-6);
        times_ms[i] = ms;
        sum += ms;
    }
    double mean = sum / (double)ITERS;
    double var = 0.0;
    for (int i = 0; i < ITERS; ++i) { double d = times_ms[i] - mean; var += d * d; }
    double sd = sqrt(var / (double)ITERS);
    qsort(times_ms, ITERS, sizeof(double), cmp_dbl);
    printf("{\"final_energy_J\": %.6f, \"mean_ms\": %.4f, \"std_ms\": %.4f, \"min_ms\": %.4f, \"p50_ms\": %.4f, \"p95_ms\": %.4f}\n",
           sink, mean, sd, times_ms[0], times_ms[ITERS / 2], times_ms[(ITERS * 95) / 100]);
    return 0;
}
"""
    timing = _time_c_harness(harness)
    timing["native_bin_bytes"] = native_bin_bytes
    timing["embedded_obj_bytes"] = embedded_obj_bytes
    timing["iters"] = 200
    return timing


def bench_checked_ops_inprocess() -> dict:
    harness = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <limits.h>
#include <math.h>
#include <time.h>

static inline int64_t nth_add_i64(int64_t a, int64_t b) {
    if ((b > 0 && a > INT64_MAX - b) || (b < 0 && a < INT64_MIN - b)) exit(1);
    return a + b;
}
static inline double nth_div_f64(double a, double b) {
    if (b == 0.0) exit(1);
    return a / b;
}
static inline int64_t nth_bounds_check(int64_t idx, int64_t len) {
    if (idx < 0 || idx >= len) exit(1);
    return idx;
}

int main(void) {
    const int64_t N = 10000000LL;
    double arr[64];
    for (int i = 0; i < 64; ++i) arr[i] = (double)(i + 1) * 1.1;

    struct timespec t0, t1;
    volatile int64_t acc_i = 0;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    for (int64_t i = 0; i < N; ++i) acc_i = nth_add_i64(acc_i, (i & 7LL) + 1LL);
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double add_checked_ns = (((double)(t1.tv_sec - t0.tv_sec) * 1e9) + (double)(t1.tv_nsec - t0.tv_nsec)) / (double)N;

    volatile double acc_f = 1.0;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    for (int64_t i = 0; i < N; ++i) {
        int64_t idx = nth_bounds_check(i & 63LL, 64LL);
        acc_f += nth_div_f64(arr[idx], (double)((i & 7LL) + 1LL));
    }
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double div_oob_ns = (((double)(t1.tv_sec - t0.tv_sec) * 1e9) + (double)(t1.tv_nsec - t0.tv_nsec)) / (double)N;

    printf("{\"iters\": %lld, \"checked_i64_add_ns\": %.3f, \"checked_div_plus_oob_ns\": %.3f, \"sink_i\": %lld, \"sink_f\": %.2f}\n",
           (long long)N, add_checked_ns, div_oob_ns, (long long)acc_i, acc_f);
    return 0;
}
"""
    return _time_c_harness(harness)


def main():
    print("Running Noether v1.2 In-Process Monotonic-Clock Benchmark Suite...")
    dc = bench_dc_servo_inprocess()
    ops = bench_checked_ops_inprocess()
    results = {
        "version": "1.2.0",
        "method": "in-process clock_gettime(CLOCK_MONOTONIC)",
        "platform": platform.platform(),
        "python": platform.python_version(),
        "dc_servo_inprocess": dc,
        "checked_ops_inprocess": ops,
    }
    out_path = os.path.join(ROOT, "benchmarks", "results_v12.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print(json.dumps(results, indent=2))
    print(f"Saved: {out_path}")


if __name__ == "__main__":
    main()
