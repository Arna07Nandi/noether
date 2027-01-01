#!/usr/bin/env python3
"""Noether v0.7 Reproducible Benchmark Suite.

Benchmarks:
1. Baumgarte Stabilization (alpha=5.0 vs unstabilized alpha=0.0) on 100s Index-3 CartesianPendulum.
2. Nonlinear Transcendental INDEX1_NEWTON DAE (10,000-step native C99 Newton-Raphson vs Python reference).
3. Adaptive RK45 + Cubic Hermite Zero-Crossing Bisection vs Fixed RK4 (20ms & 1ms) on BouncingBall.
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
from noether.interpreter import Interpreter
import noether.dae_solver as dae_solver
import noether.typechecker as typechecker_mod


def compile_and_time(src: str, trials: int = 7, baumgarte_alpha: float = 5.0):
    orig_fn = dae_solver.analyze_hybrid_dae
    def patched(hybrid_node, unit_scales, baumgarte_alpha_arg=None):
        return orig_fn(hybrid_node, unit_scales, baumgarte_alpha=baumgarte_alpha)
    dae_solver.analyze_hybrid_dae = patched
    typechecker_mod.analyze_hybrid_dae = patched
    try:
        prog = parse_source(src, "<bench_v07>")
        tc = TypeChecker()
        tc.check_program(prog)
        ir_prog = lower_to_nir(prog, tc)
        c_code = CCodeGen(ir_prog).generate()
    finally:
        dae_solver.analyze_hybrid_dae = orig_fn
        typechecker_mod.analyze_hybrid_dae = orig_fn

    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        c_path = os.path.join(td, "bench.c")
        exe_path = os.path.join(td, "bench")
        with open(c_path, "w") as f:
            f.write(c_code)
        t_cc0 = time.perf_counter()
        subprocess.run(["gcc", "-std=c99", "-O2", c_path, "-lm", "-o", exe_path], check=True)
        cc_ms = (time.perf_counter() - t_cc0) * 1000.0
        bin_bytes = os.path.getsize(exe_path)

        # Warmup
        res = subprocess.run([exe_path], capture_output=True, text=True, check=True)
        out = res.stdout.strip()

        times_ms = []
        for _ in range(trials):
            t0 = time.perf_counter()
            subprocess.run([exe_path], capture_output=True, text=True, check=True)
            times_ms.append((time.perf_counter() - t0) * 1000.0)

    return {
        "output": out,
        "median_ms": round(statistics.median(times_ms), 4),
        "stdev_ms": round(statistics.stdev(times_ms), 4) if len(times_ms) > 1 else 0.0,
        "compile_ms": round(cc_ms, 2),
        "binary_bytes": bin_bytes,
        "tc": tc,
    }


def bench_baumgarte():
    pendulum_energy_src = """
        hybrid LongPendulum {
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
        }
        let e = simulate(LongPendulum, 100.0 [s], 0.01 [s], "rk4");
        print(e);
    """
    pendulum_drift_src = """
        hybrid LongPendulumDrift {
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
        }
        let d = simulate(LongPendulumDrift, 100.0 [s], 0.01 [s], "rk4");
        print(d);
    """
    out = {}
    for label, alpha in [("unstabilized_alpha_0", 0.0), ("baumgarte_alpha_5", 5.0)]:
        r_e = compile_and_time(pendulum_energy_src, trials=7, baumgarte_alpha=alpha)
        r_d = compile_and_time(pendulum_drift_src, trials=3, baumgarte_alpha=alpha)
        e_val = float(r_e["output"])
        d_val = float(r_d["output"])
        out[label] = {
            "alpha": alpha,
            "final_energy_J": e_val,
            "energy_err_J": abs(e_val - 9.81),
            "manifold_drift_m2": d_val,
            "median_ms": r_e["median_ms"],
            "stdev_ms": r_e["stdev_ms"],
            "binary_bytes": r_e["binary_bytes"],
        }
    return out


def bench_nonlinear_newton_dae():
    # 10,000-step transcendental Diode-RC DAE: v_node + 0.5*sin(v_node) == v_in
    src = """
        hybrid NonlinearDiodeRC {
            param R: Ohm = 100.0 [Ohm];
            param C: F = 0.001 [F];
            param v_in: V = 5.0 [V];
            state vc: V = 0.0 [V];
            alg v_node: V = 2.0 [V];
            eq v_node + 0.5 [V] * sin(v_node / 1.0 [V]) == v_in;
            der vc = (v_node - vc) / (R * C);
            energy = 0.5 * C * vc * vc;
        }
        let e = simulate(NonlinearDiodeRC, 1.0 [s], 0.0001 [s], "rk4");
        print(e);
    """
    r = compile_and_time(src, trials=7)
    dae_res = r["tc"].dae_results["NonlinearDiodeRC"]

    # Independent analytical reference: solve v_node + 0.5*sin(v_node) = 5.0 via Newton
    v = 5.0
    for _ in range(50):
        f = v + 0.5 * math.sin(v) - 5.0
        df = 1.0 + 0.5 * math.cos(v)
        v -= f / df
    # Exact analytical ODE solution: vc(t) = v_node * (1 - exp(-t/(R*C)))
    vc_exact = v * (1.0 - math.exp(-1.0 / (100.0 * 0.001)))
    e_exact = 0.5 * 0.001 * vc_exact * vc_exact
    e_meas = float(r["output"])

    return {
        "steps": 10000,
        "dae_status": dae_res.status,
        "jacobian_det": dae_res.detail,
        "sympy_analysis_ms": round(dae_res.elapsed_ms, 2),
        "exact_v_node_V": round(v, 9),
        "exact_energy_J": round(e_exact, 9),
        "measured_energy_J": e_meas,
        "abs_error_J": abs(e_meas - e_exact),
        "median_ms": r["median_ms"],
        "stdev_ms": r["stdev_ms"],
        "binary_bytes": r["binary_bytes"],
    }


def bench_rk45_zero_crossing():
    def make_src(dt_str: str, method: str) -> str:
        return f"""
            hybrid Ball { '{' }
                param g: m/s^2 = 9.81 [m/s^2];
                state x: m = 1.0 [m];
                state v: m/s = 0.0 [m/s];
                assume x >= 0.0 [m];
                der x = v;
                der v = -g;
                energy = 0.5 * 1.0 [kg] * v * v + 1.0 [kg] * g * x;
                on x <= 0.0 [m] && v < 0.0 [m/s] { '{' }
                    x = 0.0 [m];
                    v = -0.8 * v;
                { '}' }
            { '}' }
            let e = simulate(Ball, 0.8 [s], {dt_str} [s], "{method}");
            print(e);
        """

    exact_E = 0.8 * 0.8 * 9.81  # 6.2784 J
    results = {}
    for label, dt_str, method in [
        ("rk45_adaptive_hermite", "0.02", "rk45"),
        ("rk4_fixed_20ms", "0.02", "rk4"),
        ("rk4_fixed_1ms", "0.001", "rk4"),
    ]:
        src = make_src(dt_str, method)
        r = compile_and_time(src, trials=7)
        e_val = float(r["output"])
        # Also get RK45 step counts from interpreter
        acc_steps = None
        rej_steps = None
        if method == "rk45":
            prog = parse_source(src, "<bench_rk45>")
            tc = TypeChecker(); tc.check_program(prog)
            interp = Interpreter(lower_to_nir(prog, tc))
            interp.run()
            acc_steps = interp.rk45_accepted_steps
            rej_steps = interp.rk45_rejected_steps
        else:
            acc_steps = int(round(0.8 / float(dt_str)))
            rej_steps = 0
        results[label] = {
            "method": method,
            "dt_s": float(dt_str),
            "accepted_steps": acc_steps,
            "rejected_steps": rej_steps,
            "final_energy_J": e_val,
            "exact_energy_J": exact_E,
            "abs_error_J": abs(e_val - exact_E),
            "median_ms": r["median_ms"],
            "stdev_ms": r["stdev_ms"],
            "binary_bytes": r["binary_bytes"],
        }
    return results


def main():
    gcc_ver = subprocess.run(["gcc", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    report = {
        "version": "Noether v0.7",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gcc": gcc_ver,
        },
        "benchmark_1_baumgarte_100s": bench_baumgarte(),
        "benchmark_2_nonlinear_newton_dae": bench_nonlinear_newton_dae(),
        "benchmark_3_rk45_zero_crossing": bench_rk45_zero_crossing(),
    }
    out_path = os.path.join(ROOT, "benchmarks", "results_v07.json")
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
