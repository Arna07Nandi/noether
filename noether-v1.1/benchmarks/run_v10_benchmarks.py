#!/usr/bin/env python3
"""Noether v1.0 Reproducible Benchmark Suite.

Benchmarks:
1. SymPy CSE Analytical Jacobian vs Finite-Difference on 4-state nonlinear Index-3 CartesianPendulum
   (5,000 steps in `radau` and `implicit_midpoint`, 7 trials) + exact Jacobian C99 code-size reduction.
2. Zero-Cost Standard Library (`std::mechanics`, `std::circuits`, `std::control`) binary size & runtime.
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
from noether.codegen_c import CCodeGen


def compile_and_time(src: str, trials: int = 7, force_fd_jac: bool = False):
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        nth_p = os.path.join(td, "b.nth")
        with open(nth_p, "w") as f:
            f.write(src)
        prog, _ = load_program_with_imports(nth_p)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)
        if force_fd_jac:
            for h in nir.hybrids:
                h.jac_c = None
                h.jac_py = None
                h.jac_cse_c = []
        c_code = CCodeGen(nir).generate()
        c_path = os.path.join(td, "b.c")
        exe = os.path.join(td, "b")
        with open(c_path, "w") as f:
            f.write(c_code)
        t_cc0 = time.perf_counter()
        subprocess.run(["gcc", "-std=c99", "-O2", c_path, "-lm", "-o", exe], check=True)
        cc_ms = (time.perf_counter() - t_cc0) * 1000.0
        bin_bytes = os.path.getsize(exe)

        res = subprocess.run([exe], capture_output=True, text=True, check=True)
        out = res.stdout.strip()

        times_ms = []
        for _ in range(trials):
            t0 = time.perf_counter()
            subprocess.run([exe], capture_output=True, text=True, check=True)
            times_ms.append((time.perf_counter() - t0) * 1000.0)

    return {
        "output": out,
        "median_ms": round(statistics.median(times_ms), 4),
        "stdev_ms": round(statistics.stdev(times_ms), 4) if len(times_ms) > 1 else 0.0,
        "compile_ms": round(cc_ms, 2),
        "binary_bytes": bin_bytes,
        "c_code_bytes": len(c_code),
        "tc": tc,
    }


def bench_cse_jacobian():
    def make_src(method: str) -> str:
        return f"""
            hybrid PendCSE {{
                param g: m/s^2 = 9.81 [m/s^2];
                param L: m = 1.0 [m];
                param m_bob: kg = 1.0 [kg];
                state x: m = 1.0 [m];
                state y: m = 0.0 [m];
                state vx: m/s = 0.0 [m/s];
                state vy: m/s = 0.0 [m/s];
                alg lam: 1/s^2 = 0.0 [1/s^2];
                eq x * x + y * y == L * L;
                der x = vx;
                der y = vy;
                der vx = -lam * x;
                der vy = -lam * y - g;
                energy = 0.5 * m_bob * (vx * vx + vy * vy) + m_bob * g * (y + L);
            }}
            let e = simulate(PendCSE, 50.0 [s], 0.01 [s], "{method}");
            print(e);
        """

    out = {}
    for method in ["radau", "implicit_midpoint"]:
        src = make_src(method)
        r_cse = compile_and_time(src, trials=7, force_fd_jac=False)
        r_fd = compile_and_time(src, trials=7, force_fd_jac=True)
        j = r_cse["tc"].jacobians["PendCSE"]
        speedup = round(r_fd["median_ms"] / r_cse["median_ms"], 2) if r_cse["median_ms"] > 0 else 0.0
        reduction = round(j.raw_c_chars / j.cse_c_chars, 2) if j.cse_c_chars > 0 else 1.0
        out[method] = {
            "steps": 5000,
            "cse_temps": len(j.cse_defs_c),
            "raw_jac_c_chars": j.raw_c_chars,
            "cse_jac_c_chars": j.cse_c_chars,
            "code_size_reduction_x": reduction,
            "cse_median_ms": r_cse["median_ms"],
            "cse_stdev_ms": r_cse["stdev_ms"],
            "fd_median_ms": r_fd["median_ms"],
            "fd_stdev_ms": r_fd["stdev_ms"],
            "speedup_vs_fd_x": speedup,
            "energy_J": float(r_cse["output"]),
            "cse_binary_bytes": r_cse["binary_bytes"],
            "fd_binary_bytes": r_fd["binary_bytes"],
        }
    return out


def bench_stdlib_zero_cost():
    src_std = """
        import std::mechanics;
        import std::control;
        let mut s: J = 0.0 [J];
        let mut x: m = 0.0 [m];
        for i in 0..100000 {
            x = euler_step(x, 2.0 [m/s], 0.001 [s]);
            s = s + kinetic_energy(1.0 [kg], 2.0 [m/s]);
        }
        print(s, x);
    """
    src_inline = """
        let mut s: J = 0.0 [J];
        let mut x: m = 0.0 [m];
        for i in 0..100000 {
            x = x + 2.0 [m/s] * 0.001 [s];
            s = s + 0.5 * 1.0 [kg] * 2.0 [m/s] * 2.0 [m/s];
        }
        print(s, x);
    """
    r_std = compile_and_time(src_std, trials=7)
    r_inl = compile_and_time(src_inline, trials=7)
    return {
        "stdlib_output": r_std["output"],
        "inline_output": r_inl["output"],
        "stdlib_median_ms": r_std["median_ms"],
        "inline_median_ms": r_inl["median_ms"],
        "stdlib_binary_bytes": r_std["binary_bytes"],
        "inline_binary_bytes": r_inl["binary_bytes"],
        "binary_overhead_bytes": r_std["binary_bytes"] - r_inl["binary_bytes"],
    }


def main():
    gcc_ver = subprocess.run(["gcc", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    report = {
        "version": "Noether v1.0.0",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gcc": gcc_ver,
        },
        "benchmark_1_cse_jacobian_vs_fd": bench_cse_jacobian(),
        "benchmark_2_stdlib_zero_cost_abstraction": bench_stdlib_zero_cost(),
    }
    out_path = os.path.join(ROOT, "benchmarks", "results_v10.json")
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
