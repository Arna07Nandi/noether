#!/usr/bin/env python3
"""Noether v0.9 Reproducible Benchmark Suite.

Benchmarks:
1. Analytical Jacobian vs Finite-Difference Jacobian in native C99 `radau` and `implicit_midpoint`
   on 4-state nonlinear Index-3 CartesianPendulum (5,000 steps, 7 trials).
2. Adaptive L-Stable `radau_adaptive` vs Fixed `radau` vs Explicit `rk45` on Stiff Two-Timescale RC.
3. Exact Degree-2 Radau Collocation Zero-Crossing Bisection (`radau` & `radau_adaptive`) on BouncingBall.
"""
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from noether.parser import parse_source
from noether.typechecker import TypeChecker
from noether.ir import lower_to_nir
from noether.interpreter import Interpreter
from noether.codegen_c import CCodeGen


def compile_and_time(src: str, trials: int = 7, force_fd_jac: bool = False):
    prog = parse_source(src, "<bench_v09>")
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)
    if force_fd_jac:
        for h in nir.hybrids:
            h.jac_c = None
            h.jac_py = None
    c_code = CCodeGen(nir).generate()

    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        c_path = os.path.join(td, "bench.c")
        exe = os.path.join(td, "bench")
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
        "tc": tc,
        "nir": nir,
    }


def bench_analytical_vs_fd_jacobian():
    def make_src(method: str) -> str:
        return f"""
            hybrid PendJac {{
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
            let e = simulate(PendJac, 50.0 [s], 0.01 [s], "{method}");
            print(e);
        """

    out = {}
    for method in ["radau", "implicit_midpoint"]:
        src = make_src(method)
        r_an = compile_and_time(src, trials=7, force_fd_jac=False)
        r_fd = compile_and_time(src, trials=7, force_fd_jac=True)
        speedup = round(r_fd["median_ms"] / r_an["median_ms"], 2) if r_an["median_ms"] > 0 else 0.0
        jac_info = r_an["tc"].jacobians["PendJac"]
        out[method] = {
            "steps": 5000,
            "jacobian_dim": f"{jac_info.n_states}x{jac_info.n_states}",
            "jacobian_nonzeros": jac_info.nonzeros,
            "sympy_synth_ms": jac_info.elapsed_ms,
            "analytical_median_ms": r_an["median_ms"],
            "analytical_stdev_ms": r_an["stdev_ms"],
            "analytical_energy_J": float(r_an["output"]),
            "fd_median_ms": r_fd["median_ms"],
            "fd_stdev_ms": r_fd["stdev_ms"],
            "fd_energy_J": float(r_fd["output"]),
            "speedup_x": speedup,
        }
    return out


def bench_stiff_adaptive_radau():
    # Two-timescale stiff RC: tau1 = 1e-4 s, tau2 = 1.0 s, T = 1.0 s
    # Exact: v1(t) = 10*exp(-10000 t), v2(t) = 10 * (exp(-t) - exp(-10000 t)) / 9999
    v1_ex = 10.0 * math.exp(-10000.0)
    v2_ex = 10.0 * (math.exp(-1.0) - math.exp(-10000.0)) / 9999.0
    e_ex = 0.5 * 0.0001 * v1_ex * v1_ex + 0.5 * 0.001 * v2_ex * v2_ex

    def make_src(dt_s: str, method: str) -> str:
        return f"""
            hybrid TwoScaleRC {{
                param R1: Ohm = 1.0 [Ohm];
                param C1: F = 0.0001 [F];
                param R2: Ohm = 1000.0 [Ohm];
                param C2: F = 0.001 [F];
                state v1: V = 10.0 [V];
                state v2: V = 0.0 [V];
                der v1 = -v1 / (R1 * C1);
                der v2 = (v1 - v2) / (R2 * C2);
                energy = 0.5 * C1 * v1 * v1 + 0.5 * C2 * v2 * v2;
            }}
            let e = simulate(TwoScaleRC, 1.0 [s], {dt_s} [s], "{method}");
            print(e);
        """

    out = {"exact_energy_J": e_ex}
    for label, dt_s, method in [
        ("radau_adaptive", "0.0001", "radau_adaptive"),
        ("rk45_explicit", "0.0001", "rk45"),
        ("radau_fixed_1ms", "0.001", "radau"),
    ]:
        src = make_src(dt_s, method)
        r = compile_and_time(src, trials=7)
        acc, rej = None, None
        if method in ("radau_adaptive", "rk45"):
            interp = Interpreter(r["nir"])
            interp.run()
            if method == "radau_adaptive":
                acc, rej = interp.radau_accepted_steps, interp.radau_rejected_steps
            else:
                acc, rej = interp.rk45_accepted_steps, interp.rk45_rejected_steps
        else:
            acc, rej = int(round(1.0 / float(dt_s))), 0
        out[label] = {
            "accepted_steps": acc,
            "rejected_steps": rej,
            "final_energy_J": float(r["output"]),
            "abs_error_J": abs(float(r["output"]) - e_ex),
            "median_ms": r["median_ms"],
            "stdev_ms": r["stdev_ms"],
            "binary_bytes": r["binary_bytes"],
        }
    return out


def bench_radau_collocation_events():
    exact_e = 6.2784
    out = {"exact_energy_J": exact_e}
    for method in ["radau", "radau_adaptive"]:
        src = f"""
            hybrid BallR {{
                param g: m/s^2 = 9.81 [m/s^2];
                state x: m = 1.0 [m];
                state v: m/s = 0.0 [m/s];
                assume x >= 0.0 [m];
                der x = v;
                der v = -g;
                energy = 0.5 * 1.0 [kg] * v * v + 1.0 [kg] * g * x;
                on x <= 0.0 [m] && v < 0.0 [m/s] {{
                    x = 0.0 [m];
                    v = -0.8 * v;
                }}
            }}
            let e = simulate(BallR, 0.8 [s], 0.02 [s], "{method}");
            print(e);
        """
        r = compile_and_time(src, trials=7)
        ev = float(r["output"])
        acc = 40
        rej = 0
        if method == "radau_adaptive":
            interp = Interpreter(r["nir"])
            interp.run()
            acc, rej = interp.radau_accepted_steps, interp.radau_rejected_steps
        out[method] = {
            "accepted_steps": acc,
            "rejected_steps": rej,
            "final_energy_J": ev,
            "abs_error_J": abs(ev - exact_e),
            "median_ms": r["median_ms"],
            "stdev_ms": r["stdev_ms"],
        }
    return out


def main():
    gcc_ver = subprocess.run(["gcc", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    report = {
        "version": "Noether v0.9",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gcc": gcc_ver,
        },
        "benchmark_1_analytical_vs_fd_jacobian": bench_analytical_vs_fd_jacobian(),
        "benchmark_2_stiff_adaptive_radau_vs_rk45": bench_stiff_adaptive_radau(),
        "benchmark_3_radau_collocation_events": bench_radau_collocation_events(),
    }
    out_path = os.path.join(ROOT, "benchmarks", "results_v09.json")
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
