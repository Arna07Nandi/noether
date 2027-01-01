#!/usr/bin/env python3
"""Noether v0.5 Reproducible Benchmark Suite:
1. Multi-Precision IEEE-754 Gap (float32 vs float64 -O2 vs float64 -ffast-math vs 80-bit long double)
2. Z3 QF_FP Floating-Point Verification Latency
3. Index-1 DAE Resolution Latency & Freestanding Embedded Object Size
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

from noether.codegen_c import generate_embedded_hil
from noether.fp_analyzer import run_z3_fp64_physical_audits
from noether.ir import lower_to_nir
from noether.modules import load_program_with_imports
from noether.typechecker import TypeChecker


FP_SENSITIVITY_TEMPLATE = r"""
#include <stdio.h>
#include <math.h>
typedef {REAL} Real;
int main(void) {{
    const Real R=1.5, L=0.01, Kt=0.25, Ke=0.25, m=1.2, l=0.45, g=9.80665, J=0.243, b=0.08;
    const Real target = (Real)(45.0 * 3.14159265358979323846L / 180.0L);
    Real i_a=0, th=0, om=0, vb=0, ei=0, dt=(Real)0.0002, tick=(Real)0.005, nt=0;
    for (int s = 0; s <= 10000; ++s) {{
        Real t = (Real)s * dt;
        if (t + (Real)1e-12 >= nt) {{
            Real err = target - th;
            ei += err * (Real)0.005;
            if (ei > (Real)0.5) ei = (Real)0.5;
            if (ei < (Real)-0.5) ei = (Real)-0.5;
            vb = err*(Real)36.0 + ei*(Real)12.0 - om*(Real)3.5;
            if (vb > (Real)48.0) vb = (Real)48.0;
            if (vb < (Real)-48.0) vb = (Real)-48.0;
            nt += tick;
        }}
        if (s == 10000) break;
        Real k1i=(vb-R*i_a-Ke*om)/L, k1t=om, k1w=(Kt*i_a-b*om-m*g*l*{SIN}(th))/J;
        Real y1i=i_a+(Real)0.5*dt*k1i, y1t=th+(Real)0.5*dt*k1t, y1w=om+(Real)0.5*dt*k1w;
        Real k2i=(vb-R*y1i-Ke*y1w)/L, k2t=y1w, k2w=(Kt*y1i-b*y1w-m*g*l*{SIN}(y1t))/J;
        Real y2i=i_a+(Real)0.5*dt*k2i, y2t=th+(Real)0.5*dt*k2t, y2w=om+(Real)0.5*dt*k2w;
        Real k3i=(vb-R*y2i-Ke*y2w)/L, k3t=y2w, k3w=(Kt*y2i-b*y2w-m*g*l*{SIN}(y2t))/J;
        Real y3i=i_a+dt*k3i, y3t=th+dt*k3t, y3w=om+dt*k3w;
        Real k4i=(vb-R*y3i-Ke*y3w)/L, k4t=y3w, k4w=(Kt*y3i-b*y3w-m*g*l*{SIN}(y3t))/J;
        i_a += (dt/(Real)6.0)*(k1i+2*k2i+2*k3i+k4i);
        th  += (dt/(Real)6.0)*(k1t+2*k2t+2*k3t+k4t);
        om  += (dt/(Real)6.0)*(k1w+2*k2w+2*k3w+k4w);
    }}
    Real H = (Real)0.5*L*i_a*i_a + (Real)0.5*J*om*om + m*g*l*((Real)1.0 - {COS}(th));
    printf("%.15Le\n", (long double)H);
    return 0;
}}
"""


def bench_fp_precision_gap():
    configs = [
        ("float32_O2", "float", "sinf", "cosf", ["-O2"]),
        ("float64_O2_ieee", "double", "sin", "cos", ["-O2"]),
        ("float64_O2_ffast_math", "double", "sin", "cos", ["-O2", "-ffast-math"]),
        ("long_double_80bit_ref", "long double", "sinl", "cosl", ["-O2"]),
    ]
    vals = {}
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        for name, real_t, sin_fn, cos_fn, flags in configs:
            cp, bp = os.path.join(td, f"{name}.c"), os.path.join(td, f"{name}_bin")
            with open(cp, "w") as f:
                f.write(FP_SENSITIVITY_TEMPLATE.format(REAL=real_t, SIN=sin_fn, COS=cos_fn))
            subprocess.run(["gcc", "-std=c99"] + flags + [cp, "-o", bp, "-lm"], check=True)
            out = subprocess.run([bp], capture_output=True, text=True, check=True).stdout.strip()
            vals[name] = float(out)
    ref = vals["long_double_80bit_ref"]
    return {
        "final_H_joules": vals,
        "abs_err_vs_80bit_ref": {k: abs(v - ref) for k, v in vals.items()},
        "rel_err_vs_80bit_ref": {k: abs(v - ref) / ref for k, v in vals.items()},
    }


def bench_dae_and_hil():
    p_dae = os.path.join(ROOT, "examples", "v05_dae_rc_divider.nth")
    prog_d, _ = load_program_with_imports(p_dae)
    tc_d = TypeChecker()
    tc_d.check_program(prog_d)
    dres = tc_d.dae_results["ConstrainedRCDivider"]

    p_rob = os.path.join(ROOT, "examples", "v04_compositional_robot.nth")
    prog_r, _ = load_program_with_imports(p_rob)
    tc_r = TypeChecker()
    tc_r.check_program(prog_r)
    hil_c = generate_embedded_hil(lower_to_nir(prog_r, tc_r))
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        cp, op = os.path.join(td, "hil.c"), os.path.join(td, "hil.o")
        with open(cp, "w") as f: f.write(hil_c)
        subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-c", cp, "-o", op], check=True)
        obj_bytes = os.path.getsize(op)
    return {
        "dae_status": dres.status,
        "dae_analysis_ms": dres.elapsed_ms,
        "hil_freestanding_c_lines": len(hil_c.splitlines()),
        "hil_freestanding_obj_bytes": obj_bytes,
    }


def main():
    fp_audits = run_z3_fp64_physical_audits(timeout_ms=2000)
    res = {
        "hardware": {
            "platform": platform.platform(),
            "gcc": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0],
        },
        "fp_precision_gap": bench_fp_precision_gap(),
        "z3_qf_fp_audits": [
            {"property": r.property_name, "ideal_real": r.ideal_real_status, "fp64": r.ieee754_fp64_status, "elapsed_ms": r.elapsed_ms}
            for r in fp_audits
        ],
        "dae_and_embedded_hil": bench_dae_and_hil(),
    }
    with open(os.path.join(ROOT, "benchmarks", "results_v05.json"), "w") as f:
        json.dump(res, f, indent=2)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
