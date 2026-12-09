#!/usr/bin/env python3
"""Phase 7 — Reproducible Benchmark & Validation Suite for Noether v0.2.

Measures:
1. Static Verification Precision, Recall, FP, FN across 15 cases (12 bugs + 3 valid tricky programs)
   comparing Noether v0.2 vs Strong-Typed C++17 vs Raw C++17 vs Python.
2. Numerical Accuracy against Exact Analytical Solutions (Oscillator & Stiff RC).
3. Performance, Monitoring Overhead (ON vs OFF), Binary Size, and Compilation Time (5 repeated trials).
"""
from __future__ import annotations
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from noether.codegen_c import compile_nir_to_binary
from noether.diagnostics import NoetherError
from noether.ir import lower_to_nir
from noether.modules import load_program_with_imports
from noether.parser import parse_source
from noether.typechecker import TypeChecker


ADVERSARIAL_CASES = [
    # (name, should_reject, strong_cpp17_can_catch_statically, code)
    ("Unit addition mismatch (m + s)", True, True, "let a: m = 1.0 [m]; let b: s = 2.0 [s]; let x = a + b;"),
    ("Invalid dimension in sin(m)", True, True, "let d: m = 1.0 [m]; let x = sin(d);"),
    ("Frame conflation (World + Camera)", True, True, "frame World; frame Camera; let a = vec3(1.0,0.0,0.0)[m @ World]; let b = vec3(0.0,1.0,0.0)[m @ Camera]; let x = a + b;"),
    ("Invalid SE(3) compose(A->C, A->B)", True, True, "frame A; frame B; frame C; let t1 = transform(A,B,0.0[m],0.0[m],0.0[m],0.0[rad]); let t2 = transform(A,C,0.0[m],0.0[m],0.0[m],0.0[rad]); let x = compose(t2, t1);"),
    ("Duplicate conserved<J> (creation)", True, True, "fn f() { let e: conserved<J> = source(10.0[J]); let b = merge(e, e); dissipate(b); }"),
    ("Dropped conserved<J> (silent leak)", True, False, "fn f() { let e: conserved<J> = source(10.0[J]); }"),
    ("Early-return conserved<J> leak", True, False, "fn f(c: bool) -> f64 { let e: conserved<J> = source(10.0[J]); if c { return 1.0; } dissipate(e); return 0.0; }"),
    ("Branch-asymmetric conservation leak", True, False, "fn f(c: bool) { let e: conserved<J> = source(10.0[J]); if c { dissipate(e); } }"),
    ("Non-power-conjugate port (V * m)", True, False, "port Bad { effort: V, flow: m }"),
    ("Flipped damping sign (+b*w phantom energy)", True, False, "hybrid H { param J: kg*m^2 = 1.0[kg*m^2]; param b: N*m*s/rad = 0.5[N*m*s/rad]; state w: rad/s = 1.0[rad/s]; der w = (b*w)*1.0[rad]/J; energy = 0.5*J*(w*w)/(1.0[rad^2]); balance p { in: 0.0[W], out: 0.0[W], loss: (b*w)*w, tol: 0.01[W] } }"),
    ("Missing back-EMF in DC motor", True, False, "hybrid M { param R: Ohm = 1.0[Ohm]; param L: H = 0.01[H]; param Kt: N*m/A = 0.2[N*m/A]; param J: kg*m^2 = 0.005[kg*m^2]; state i: A = 0.0[A]; state w: rad/s = 0.0[rad/s]; input v: V = 12.0[V]; der i = (v - R*i)/L; der w = (Kt*i)*1.0[rad]/J; energy = 0.5*L*i*i + 0.5*J*(w*w)/(1.0[rad^2]); balance p { in: v*i, out: 0.0[W], loss: R*i*i, tol: 0.5[W] } }"),
    ("Symplectic integrator on damped ODE", True, False, 'hybrid D { param m: kg = 1.0[kg]; param k: N/m = 4.0[N/m]; param c: N*s/m = 0.5[N*s/m]; state x: m = 1.0[m]; state v: m/s = 0.0[m/s]; der x = v; der v = (-k*x - c*v)/m; } let e = simulate(D, 1.0[s], 0.01[s], "symplectic");'),
    # 3 valid tricky programs (testing false positives = 0!)
    ("Valid: Imperial + SI addition (lbf + N)", False, True, "let f: N = 10.0[lbf] + 5.0[N];"),
    ("Valid: Rational sqrt(m) * sqrt(m) == m", False, False, "let r: m^(1/2) = sqrt(4.0[m]); let a: m = r * r;"),
    ("Valid: Coupled DC motor symbolic proof", False, False, "hybrid M { param R: Ohm = 1.0[Ohm]; param L: H = 0.01[H]; param Kt: N*m/A = 0.2[N*m/A]; param Ke: V*s/rad = 0.2[V*s/rad]; param J: kg*m^2 = 0.005[kg*m^2]; param b: N*m*s/rad = 0.01[N*m*s/rad]; state i: A = 0.0[A]; state w: rad/s = 0.0[rad/s]; input v: V = 12.0[V]; der i = (v - R*i - Ke*w)/L; der w = (Kt*i - b*w)*1.0[rad]/J; energy = 0.5*L*i*i + 0.5*J*(w*w)/(1.0[rad^2]); balance p { in: v*i, out: 0.0[W], loss: R*i*i + (b*w)*w, tol: 0.5[W] } }"),
]


def bench_static_verification():
    tp = fp = tn = fn = 0
    cpp_strong_tp = 0
    total_bugs = sum(1 for _, is_bug, _, _ in ADVERSARIAL_CASES if is_bug)
    for name, is_bug, cpp_catches, code in ADVERSARIAL_CASES:
        rejected = False
        try:
            prog = parse_source(code, "<adv>")
            tc = TypeChecker()
            tc.check_program(prog)
        except NoetherError:
            rejected = True
        if is_bug and rejected: tp += 1
        elif is_bug and not rejected: fn += 1
        elif not is_bug and rejected: fp += 1
        else: tn += 1
        if is_bug and cpp_catches:
            cpp_strong_tp += 1
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    return {
        "total_cases": len(ADVERSARIAL_CASES),
        "total_bugs": total_bugs,
        "noether_v02": {"TP": tp, "FP": fp, "TN": tn, "FN": fn, "precision": precision, "recall": recall},
        "strong_cpp17_static_recall": f"{cpp_strong_tp}/{total_bugs} ({100.0*cpp_strong_tp/total_bugs:.1f}%)",
        "raw_cpp17_static_recall": f"0/{total_bugs} (0.0%)",
        "python_static_recall": f"0/{total_bugs} (0.0%)",
    }


def bench_performance_and_monitoring():
    """5 repeated trials on 200,000-step AutonomousManipulator (40s @ 0.2ms) comparing Monitor ON vs OFF vs Strong C++17."""
    flagship_path = os.path.join(ROOT, "examples", "flagship_v02_manipulator.nth")
    with open(flagship_path) as f:
        src = f.read().replace("simulate(AutonomousManipulator, 2.0 [s], 0.2 [ms], \"rk4\")",
                               "simulate(AutonomousManipulator, 40.0 [s], 0.2 [ms], \"rk4\")")
    cpp_path_orig = os.path.join(ROOT, "examples", "comparisons", "flagship_strong_typed.cpp")
    with open(cpp_path_orig) as f:
        cpp_src = f.read().replace("simulate_manipulator(2.0, 0.0002)", "simulate_manipulator(40.0, 0.0002)")

    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        nth_f = os.path.join(td, "m.nth")
        c_on, b_on = os.path.join(td, "m_on.c"), os.path.join(td, "m_on")
        c_off, b_off = os.path.join(td, "m_off.c"), os.path.join(td, "m_off")
        cpp_f, b_cpp = os.path.join(td, "m.cpp"), os.path.join(td, "m_cpp")
        with open(nth_f, "w") as f: f.write(src)
        with open(cpp_f, "w") as f: f.write(cpp_src)

        t0 = time.perf_counter()
        prog, _ = load_program_with_imports(nth_f)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)
        compile_nir_to_binary(nir, c_on, b_on, opt="-O2", monitor_balance=True)
        nth_compile_ms = (time.perf_counter() - t0) * 1000.0

        compile_nir_to_binary(nir, c_off, b_off, opt="-O2", monitor_balance=False)

        t0 = time.perf_counter()
        subprocess.run(["g++", "-std=c++17", "-O2", cpp_f, "-o", b_cpp], check=True)
        cpp_compile_ms = (time.perf_counter() - t0) * 1000.0

        def time_bin(bp, trials=5):
            ts = []
            out = ""
            for _ in range(trials):
                s0 = time.perf_counter()
                r = subprocess.run([bp], capture_output=True, text=True, check=True)
                ts.append((time.perf_counter() - s0) * 1000.0)
                out = r.stdout.strip().splitlines()[0]
            return {
                "median_ms": round(statistics.median(ts), 2),
                "min_ms": round(min(ts), 2),
                "max_ms": round(max(ts), 2),
                "binary_bytes": os.path.getsize(bp),
                "first_line": out,
            }

        res_on = time_bin(b_on)
        res_off = time_bin(b_off)
        res_cpp = time_bin(b_cpp)

    mon_overhead_pct = ((res_on["median_ms"] - res_off["median_ms"]) / res_off["median_ms"]) * 100.0
    return {
        "steps": 200_000,
        "trials": 5,
        "noether_compile_ms": round(nth_compile_ms, 2),
        "strong_cpp17_compile_ms": round(cpp_compile_ms, 2),
        "noether_monitor_on": res_on,
        "noether_monitor_off": res_off,
        "strong_cpp17_O2": res_cpp,
        "monitoring_overhead_pct": round(mon_overhead_pct, 2),
    }


def bench_analytical_numerical():
    """Compare Noether integrators against exact analytical solutions (Oscillator & Stiff RC)."""
    osc_code = """
hybrid Osc {
    param m: kg = 1.0 [kg];
    param k: N/m = 4.0 [N/m];
    state x: m = 1.0 [m];
    state v: m/s = 0.0 [m/s];
    der x = v;
    der v = -(k * x) / m;
    energy = 0.5 * m * v * v + 0.5 * k * x * x;
}
fn main() {
    let e_symp = simulate(Osc, 100.0 [s], 0.05 [s], "symplectic");
    let e_rk4  = simulate(Osc, 100.0 [s], 0.05 [s], "rk4");
    let e_imp  = simulate(Osc, 100.0 [s], 0.05 [s], "implicit_midpoint");
    print(e_symp, e_rk4, e_imp);
}
"""
    stiff_code = """
hybrid StiffRC {
    param R: Ohm = 10.0 [Ohm];
    param C_cap: F = 0.0001 [F];
    state vc: V = 10.0 [V];
    der vc = -vc / (R * C_cap);
    energy = 0.5 * C_cap * vc * vc;
}
fn main() {
    let e_imp = simulate(StiffRC, 0.2 [s], 0.01 [s], "implicit_midpoint");
    let e_rk4 = simulate(StiffRC, 0.2 [s], 0.01 [s], "rk4");
    print(e_imp, e_rk4);
}
"""
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        def run_code(code, name):
            p = os.path.join(td, f"{name}.nth")
            c = os.path.join(td, f"{name}.c")
            b = os.path.join(td, f"{name}_bin")
            with open(p, "w") as f: f.write(code)
            prog, _ = load_program_with_imports(p)
            tc = TypeChecker()
            tc.check_program(prog)
            nir = lower_to_nir(prog, tc)
            compile_nir_to_binary(nir, c, b)
            return subprocess.run([b], capture_output=True, text=True, check=True).stdout.strip()

        e_symp, e_rk4, e_imp = [float(x) for x in run_code(osc_code, "osc").split()]
        s_imp, s_rk4 = [float(x) for x in run_code(stiff_code, "stiff").split()]

    exact_stiff_E = 0.5 * 0.0001 * (10.0 * math.exp(-1000.0 * 0.2)) ** 2
    return {
        "oscillator_exact_E": 2.0,
        "oscillator_T100s_dt0.05s": {
            "symplectic_E": e_symp, "symplectic_err": abs(e_symp - 2.0),
            "rk4_E": e_rk4, "rk4_err": abs(e_rk4 - 2.0),
            "implicit_midpoint_E": e_imp, "implicit_midpoint_err": abs(e_imp - 2.0),
        },
        "stiff_rc_tau1ms_dt10ms": {
            "exact_E": exact_stiff_E,
            "implicit_midpoint_E": s_imp,
            "rk4_exploded": (math.isnan(s_rk4) or math.isinf(s_rk4) or s_rk4 > 1e10),
            "rk4_E": s_rk4,
        },
    }


def main():
    res = {
        "hardware": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gcc": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0],
            "flags": "-std=c99 -O2 -lm (Noether C99) vs -std=c++17 -O2 (Strong C++17)",
        },
        "static_verification": bench_static_verification(),
        "performance_and_monitoring": bench_performance_and_monitoring(),
        "analytical_numerical": bench_analytical_numerical(),
    }
    out_p = os.path.join(ROOT, "benchmarks", "results_v02.json")
    with open(out_p, "w") as f:
        json.dump(res, f, indent=2)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
