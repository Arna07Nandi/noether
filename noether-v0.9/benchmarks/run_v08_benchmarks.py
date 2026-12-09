#!/usr/bin/env python3
"""Noether v0.8 Reproducible Benchmark Suite.

Benchmarks:
1. L-Stable Radau IIA vs A-Stable Implicit Midpoint vs Explicit RK4 on Ultra-Stiff RC (lambda*dt = -100)
   + 3rd-order vs 2nd-order accuracy benchmark on moderate decay.
2. Armijo Damped Backtracking Newton on Shockley Exponential Diode DAE (1,000 steps, native C99).
3. Per-Hybrid Tunable Baumgarte alpha sweep (0, 2, 5, 10) on 100s Index-3 CartesianPendulum
   + Fixed-Size [T; 3] vs Dynamic [T] stack footprint.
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
from noether.codegen_c import CCodeGen


def compile_and_time(src: str, trials: int = 7):
    prog = parse_source(src, "<bench_v08>")
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)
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
    }


def bench_stiff_radau():
    # Part A: Ultra-stiff lambda*dt = -100 (E0 = 0.005 J, exact E(0.1s) = 0 J)
    ultra = {}
    for method in ["radau", "implicit_midpoint", "rk4"]:
        src = f"""
            hybrid UltraStiff {{
                param R: Ohm = 1.0 [Ohm];
                param C: F = 0.0001 [F];
                state vc: V = 10.0 [V];
                der vc = -vc / (R * C);
                energy = 0.5 * C * vc * vc;
            }}
            let e = simulate(UltraStiff, 0.1 [s], 0.01 [s], "{method}");
            print(e);
        """
        r = compile_and_time(src, trials=7)
        raw = r["output"]
        val = float(raw) if raw not in ("inf", "-inf", "nan", "-nan") else raw
        ultra[method] = {
            "final_energy_J": val,
            "parasitic_energy_pct": round((val / 0.005) * 100.0, 4) if isinstance(val, float) and math.isfinite(val) else "OVERFLOW/BLOWUP",
            "median_ms": r["median_ms"],
            "stdev_ms": r["stdev_ms"],
            "binary_bytes": r["binary_bytes"],
        }

    # Part B: Order-of-accuracy test (tau = 0.1s, T = 0.2s, dt = 0.02s => 10 steps)
    # Exact vc(0.2) = 10*exp(-2), E_exact = 0.5 * 0.1 * (10*exp(-2))^2 = 5.0 * exp(-4)
    e_exact = 5.0 * math.exp(-4.0)
    accuracy = {"exact_energy_J": round(e_exact, 9)}
    for method in ["radau", "implicit_midpoint"]:
        src = f"""
            hybrid ModerateDecay {{
                param R: Ohm = 1.0 [Ohm];
                param C: F = 0.1 [F];
                state vc: V = 10.0 [V];
                der vc = -vc / (R * C);
                energy = 0.5 * C * vc * vc;
            }}
            let e = simulate(ModerateDecay, 0.2 [s], 0.02 [s], "{method}");
            print(e);
        """
        r = compile_and_time(src, trials=7)
        ev = float(r["output"])
        accuracy[method] = {
            "final_energy_J": ev,
            "abs_error_J": abs(ev - e_exact),
            "median_ms": r["median_ms"],
        }
    return {"ultra_stiff_lambda_dt_minus_100": ultra, "order_accuracy_moderate": accuracy}


def bench_shockley_damped_newton():
    # Analytical reference root for v_d + 0.001*(exp(v_d/0.5) - 1) = 5.0
    v = 3.0
    for _ in range(60):
        f = v + 0.001 * (math.exp(v / 0.5) - 1.0) - 5.0
        df = 1.0 + 0.002 * math.exp(v / 0.5)
        v -= f / df
    vc_exact = v * (1.0 - math.exp(-0.5 / (100.0 * 0.001)))
    e_exact = 0.5 * 0.001 * vc_exact * vc_exact

    # 1,000 steps in native C99 with both rk4 and radau
    out = {
        "exact_v_d_V": round(v, 9),
        "exact_energy_J": round(e_exact, 9),
        "initial_guess_V": 8.0,
    }
    for method in ["rk4", "radau"]:
        src = f"""
            hybrid ShockleyRC {{
                param R: Ohm = 100.0 [Ohm];
                param C: F = 0.001 [F];
                param v_in: V = 5.0 [V];
                state vc: V = 0.0 [V];
                alg v_d: V = 8.0 [V];
                eq v_d + 0.001 [V] * (exp(v_d / 0.5 [V]) - 1.0) == v_in;
                der vc = (v_d - vc) / (R * C);
                energy = 0.5 * C * vc * vc;
            }}
            let e = simulate(ShockleyRC, 0.5 [s], 0.0005 [s], "{method}");
            print(e);
        """
        r = compile_and_time(src, trials=7)
        dae = r["tc"].dae_results["ShockleyRC"]
        ev = float(r["output"])
        out[method] = {
            "steps": 1000,
            "dae_status": dae.status,
            "sympy_analysis_ms": round(dae.elapsed_ms, 2),
            "measured_energy_J": ev,
            "abs_error_J": abs(ev - e_exact),
            "median_ms": r["median_ms"],
            "stdev_ms": r["stdev_ms"],
            "binary_bytes": r["binary_bytes"],
        }
    return out


def bench_baumgarte_sweep_and_arrays():
    sweep = {}
    for alpha in [0.0, 2.0, 5.0, 10.0]:
        src_e = f"""
            hybrid PendE {{
                baumgarte = {alpha};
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
            let e = simulate(PendE, 100.0 [s], 0.01 [s], "rk4");
            print(e);
        """
        src_d = f"""
            hybrid PendD {{
                baumgarte = {alpha};
                param g: m/s^2 = 9.81 [m/s^2];
                param L: m = 1.0 [m];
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
                energy = 1.0 [kg/s^2] * abs(x * x + y * y - L * L);
            }}
            let d = simulate(PendD, 100.0 [s], 0.01 [s], "rk4");
            print(d);
        """
        re = compile_and_time(src_e, trials=5)
        rd = compile_and_time(src_d, trials=3)
        ev = float(re["output"])
        dv = float(rd["output"])
        sweep[f"alpha_{alpha}"] = {
            "alpha": alpha,
            "final_energy_J": ev,
            "energy_err_J": abs(ev - 9.81),
            "manifold_drift_m2": dv,
            "median_ms": re["median_ms"],
        }

    # Stack footprint comparison: [f64; 3] (3*8 + 8 = 32 B) vs [f64] (64*8 + 8 = 520 B)
    r_arr = compile_and_time('let a: [N/m; 3] = [10.0 [N/m], 20.0 [N/m], 30.0 [N/m]]; print(a[0] + a[1] + a[2]);', trials=3)
    r_lst = compile_and_time('let a: [N/m] = [10.0 [N/m], 20.0 [N/m], 30.0 [N/m]]; print(a[0] + a[1] + a[2]);', trials=3)
    return {
        "baumgarte_100s_sweep": sweep,
        "stack_footprint_bytes": {
            "fixed_array_N3_struct_bytes": 3 * 8 + 8,
            "dynamic_list_64_struct_bytes": 64 * 8 + 8,
            "stack_reduction_factor": round((64 * 8 + 8) / (3 * 8 + 8), 2),
            "fixed_array_binary_bytes": r_arr["binary_bytes"],
            "dynamic_list_binary_bytes": r_lst["binary_bytes"],
        },
    }


def main():
    gcc_ver = subprocess.run(["gcc", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    report = {
        "version": "Noether v0.8",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gcc": gcc_ver,
        },
        "benchmark_1_stiff_radau_vs_midpoint_vs_rk4": bench_stiff_radau(),
        "benchmark_2_shockley_damped_newton_dae": bench_shockley_damped_newton(),
        "benchmark_3_baumgarte_sweep_and_fixed_arrays": bench_baumgarte_sweep_and_arrays(),
    }
    out_path = os.path.join(ROOT, "benchmarks", "results_v08.json")
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
