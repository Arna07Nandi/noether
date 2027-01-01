#!/usr/bin/env python3
"""Phase 7 — Advanced Reproducible Benchmark Suite for Noether v0.3.

Measures (7 repeated trials, medians + std dev):
1. Phase 3 SROA Scalarized C99 vs Legacy v0.2 Struct C99 vs Strong-Typed C++17 (-O2)
2. Runtime Monitoring Overhead (Monitor ON vs Monitor OFF on Scalarized C99)
3. Compilation Breakdown (Parse/Type/Monomorphize vs SymPy Symbolic vs Z3 SMT vs GCC -O2)
4. Binary Sizes & Semantic Preservation
"""
from __future__ import annotations
import json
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
from noether.ir import lower_to_nir
from noether.modules import load_program_with_imports
from noether.typechecker import TypeChecker


def time_binary(bin_path: str, trials: int = 7):
    ts = []
    out = ""
    for _ in range(trials):
        t0 = time.perf_counter()
        r = subprocess.run([bin_path], capture_output=True, text=True, check=True)
        ts.append((time.perf_counter() - t0) * 1000.0)
        out = r.stdout.strip().splitlines()[0]
    return {
        "median_ms": round(statistics.median(ts), 2),
        "stdev_ms": round(statistics.stdev(ts), 2),
        "min_ms": round(min(ts), 2),
        "max_ms": round(max(ts), 2),
        "binary_bytes": os.path.getsize(bin_path),
        "output": out,
    }


def bench_sroa_vs_struct_vs_cpp17():
    """200,000-step Flagship Manipulator (40.0s @ 0.2ms) comparing:
       1. Noether v0.3 Scalarized SROA (Monitor OFF)
       2. Noether v0.3 Scalarized SROA (Monitor ON)
       3. Noether v0.2 Legacy Struct   (Monitor OFF)
       4. Strong-Typed C++17 (-O2)
    """
    with open(os.path.join(ROOT, "examples", "v03_flagship_1_manipulator.nth")) as f:
        src = f.read().replace('simulate(ManipulatorV03, 2.0 [s], 0.2 [ms], "rk4")',
                               'simulate(ManipulatorV03, 40.0 [s], 0.2 [ms], "rk4")')
    with open(os.path.join(ROOT, "examples", "comparisons", "flagship_strong_typed.cpp")) as f:
        cpp_src = f.read().replace("simulate_manipulator(2.0, 0.0002)", "simulate_manipulator(40.0, 0.0002)")

    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        nth_f = os.path.join(td, "m.nth")
        cpp_f = os.path.join(td, "m.cpp")
        with open(nth_f, "w") as f: f.write(src)
        with open(cpp_f, "w") as f: f.write(cpp_src)

        t0 = time.perf_counter()
        prog, _ = load_program_with_imports(nth_f)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)
        fe_ms = (time.perf_counter() - t0) * 1000.0

        b_sroa_off = os.path.join(td, "b_sroa_off")
        b_sroa_on  = os.path.join(td, "b_sroa_on")
        b_struct   = os.path.join(td, "b_struct")
        b_cpp      = os.path.join(td, "b_cpp")

        t0 = time.perf_counter()
        compile_nir_to_binary(nir, os.path.join(td, "sroa_off.c"), b_sroa_off, opt="-O2", monitor_balance=False, scalarize=True)
        gcc_sroa_ms = (time.perf_counter() - t0) * 1000.0

        compile_nir_to_binary(nir, os.path.join(td, "sroa_on.c"), b_sroa_on, opt="-O2", monitor_balance=True, scalarize=True)
        compile_nir_to_binary(nir, os.path.join(td, "struct.c"), b_struct, opt="-O2", monitor_balance=False, scalarize=False)

        t0 = time.perf_counter()
        subprocess.run(["g++", "-std=c++17", "-O2", cpp_f, "-o", b_cpp], check=True)
        gpp_ms = (time.perf_counter() - t0) * 1000.0

        r_sroa_off = time_binary(b_sroa_off, trials=7)
        r_sroa_on  = time_binary(b_sroa_on, trials=7)
        r_struct   = time_binary(b_struct, trials=7)
        r_cpp      = time_binary(b_cpp, trials=7)

    sroa_speedup = r_struct["median_ms"] / r_sroa_off["median_ms"]
    ratio_cpp = r_sroa_off["median_ms"] / r_cpp["median_ms"]
    mon_overhead = ((r_sroa_on["median_ms"] - r_sroa_off["median_ms"]) / r_sroa_off["median_ms"]) * 100.0

    return {
        "steps": 200_000,
        "trials": 7,
        "compile_breakdown_ms": {
            "noether_frontend_and_symbolic": round(fe_ms, 2),
            "noether_gcc_O2": round(gcc_sroa_ms, 2),
            "noether_total": round(fe_ms + gcc_sroa_ms, 2),
            "strong_cpp17_gpp_O2": round(gpp_ms, 2),
        },
        "v03_sroa_monitor_off": r_sroa_off,
        "v03_sroa_monitor_on": r_sroa_on,
        "v02_legacy_struct_monitor_off": r_struct,
        "strong_cpp17_O2": r_cpp,
        "sroa_speedup_vs_v02_struct": round(sroa_speedup, 2),
        "sroa_ratio_vs_strong_cpp17": round(ratio_cpp, 2),
        "monitoring_overhead_pct": round(mon_overhead, 2),
        "generic_specializations": len(tc.monomorphized_fns),
    }


def bench_smt_and_flagships():
    """Measure SMT verification times across all 3 Phase 6 Flagship Applications."""
    out = {}
    for fn in ["v03_flagship_1_manipulator.nth", "v03_flagship_2_ev_powertrain.nth", "v03_flagship_3_thermal_electrical.nth"]:
        p = os.path.join(ROOT, "examples", fn)
        t0 = time.perf_counter()
        prog, _ = load_program_with_imports(p)
        tc = TypeChecker()
        tc.check_program(prog)
        total_ms = (time.perf_counter() - t0) * 1000.0
        out[fn] = {
            "frontend_total_ms": round(total_ms, 2),
            "monomorphized_generics": len(tc.monomorphized_fns),
            "smt_proofs": [{"status": r.status, "elapsed_ms": r.elapsed_ms, "desc": r.property_desc} for r in tc.smt_results],
        }
    return out


def main():
    res = {
        "hardware": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gcc": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0],
            "flags": "-std=c99 -O2 -lm vs -std=c++17 -O2",
        },
        "sroa_performance": bench_sroa_vs_struct_vs_cpp17(),
        "flagship_verification_timing": bench_smt_and_flagships(),
    }
    out_p = os.path.join(ROOT, "benchmarks", "results_v03.json")
    with open(out_p, "w") as f:
        json.dump(res, f, indent=2)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
