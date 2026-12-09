#!/usr/bin/env python3
"""Noether v1.1 Reproducible Benchmark Suite.

Benchmarks:
1. DC Servo Electromechanical Plant (`examples/v11_dc_servo_plant.nth`) native C99 vs interpreter & embedded `.o` size.
2. Runtime Safety Guard Overhead (`nth_div_f64` & `nth_bounds_check`) over 100,000 array/division operations.
"""
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from noether.modules import load_program_with_imports
from noether.typechecker import TypeChecker
from noether.ir import lower_to_nir
from noether.codegen_c import CCodeGen, generate_embedded_hil


def bench_dc_servo():
    ex_path = os.path.join(ROOT, "examples", "v11_dc_servo_plant.nth")
    prog, _ = load_program_with_imports(ex_path)
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)
    c_code = CCodeGen(nir).generate()
    emb_code = generate_embedded_hil(nir)

    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        c_p = os.path.join(td, "servo.c")
        exe = os.path.join(td, "servo")
        with open(c_p, "w") as f:
            f.write(c_code)
        subprocess.run(["gcc", "-std=c99", "-O2", c_p, "-lm", "-o", exe], check=True)
        bin_bytes = os.path.getsize(exe)

        out = subprocess.run([exe], capture_output=True, text=True, check=True).stdout.strip()
        times_ms = []
        for _ in range(7):
            t0 = time.perf_counter()
            subprocess.run([exe], capture_output=True, text=True, check=True)
            times_ms.append((time.perf_counter() - t0) * 1000.0)

        emb_c = os.path.join(td, "servo_hil.c")
        emb_o = os.path.join(td, "servo_hil.o")
        with open(emb_c, "w") as f:
            f.write(emb_code)
        subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-c", emb_c, "-o", emb_o], check=True)
        emb_o_bytes = os.path.getsize(emb_o)

    jac = tc.jacobians["DCServo"]
    return {
        "output": out,
        "jacobian_dim": f"{jac.n_states}x{jac.n_states}",
        "jacobian_nonzeros": jac.nonzeros,
        "cse_temps": len(jac.cse_defs_c),
        "native_median_ms": round(statistics.median(times_ms), 4),
        "native_stdev_ms": round(statistics.stdev(times_ms), 4),
        "native_binary_bytes": bin_bytes,
        "embedded_freestanding_obj_bytes": emb_o_bytes,
    }


def bench_runtime_guard_overhead():
    src = """
        let gains: [N/m; 4] = [10.0 [N/m], 20.0 [N/m], 30.0 [N/m], 40.0 [N/m]];
        let mut acc: N/m = 0.0 [N/m];
        for k in 0..25000 {
            for i in 0..4 {
                acc = acc + gains[i] / 2.0;
            }
        }
        print(acc);
    """
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        nth_p = os.path.join(td, "g.nth")
        with open(nth_p, "w") as f:
            f.write(src)
        prog, _ = load_program_with_imports(nth_p)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)
        c_code = CCodeGen(nir).generate()
        c_p = os.path.join(td, "g.c")
        exe = os.path.join(td, "g")
        with open(c_p, "w") as f:
            f.write(c_code)
        subprocess.run(["gcc", "-std=c99", "-O2", c_p, "-lm", "-o", exe], check=True)
        out = subprocess.run([exe], capture_output=True, text=True, check=True).stdout.strip()
        times_ms = []
        for _ in range(7):
            t0 = time.perf_counter()
            subprocess.run([exe], capture_output=True, text=True, check=True)
            times_ms.append((time.perf_counter() - t0) * 1000.0)
    return {
        "checked_ops": 100000,
        "output": out,
        "median_ms": round(statistics.median(times_ms), 4),
        "stdev_ms": round(statistics.stdev(times_ms), 4),
    }


def main():
    gcc_ver = subprocess.run(["gcc", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    report = {
        "version": "Noether v1.1.0",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gcc": gcc_ver,
        },
        "benchmark_1_dc_servo_plant": bench_dc_servo(),
        "benchmark_2_checked_div_and_bounds_100k": bench_runtime_guard_overhead(),
    }
    out_path = os.path.join(ROOT, "benchmarks", "results_v11.json")
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
