"""Noether v1.6.0 In-Process Embedded HIL Benchmark Suite (Analytical-CSE Radau IIA & FP32 Cortex-M4F Mode)."""
from __future__ import annotations
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parent.parent
NOETHER_BIN = str(REPO_ROOT / "bin" / "noether")


def bench_hil(nth_path: Path, hybrid_name: str, dt: float, fp32: bool = False, steps: int = 20000) -> dict:
    with tempfile.TemporaryDirectory() as td:
        hil_c = os.path.join(td, "hil.c")
        hil_o = os.path.join(td, "hil.o")
        drv_c = os.path.join(td, "drv.c")
        drv_bin = os.path.join(td, "drv")
        cmd = [NOETHER_BIN, "build", str(nth_path), "--target", "embedded", "-o", hil_c]
        if fp32:
            cmd.append("--fp32")
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        subprocess.run(["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", hil_c, "-o", hil_o],
                       check=True, capture_output=True, text=True)
        obj_bytes = os.path.getsize(hil_o)

        dt_expr = f"(nth_real_t){dt}"
        drv_code = f"""
#define _POSIX_C_SOURCE 199309L
#include <stdio.h>
#include <time.h>
#include "hil.h"

static double bench_method(int mode) {{
    NthHil_{hybrid_name} c;
    nth_hil_{hybrid_name}_init(&c);
    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    for (int i = 0; i < {steps}; ++i) {{
        if (mode == 0) nth_hil_{hybrid_name}_step_euler(&c, {dt_expr});
        else if (mode == 1) nth_hil_{hybrid_name}_step_rk4(&c, {dt_expr});
        else nth_hil_{hybrid_name}_step_radau(&c, {dt_expr});
    }}
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double ns = (double)(t1.tv_sec - t0.tv_sec) * 1e9 + (double)(t1.tv_nsec - t0.tv_nsec);
    if (c.t < (nth_real_t)-1.0) printf("never\\n");
    return ns / (double){steps};
}}

int main(void) {{
    printf("%.2f %.2f %.2f\\n", bench_method(0), bench_method(1), bench_method(2));
    return 0;
}}
"""
        Path(drv_c).write_text(drv_code, encoding="utf-8")
        subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", drv_c, hil_o, "-lm", "-o", drv_bin],
                       check=True, capture_output=True, text=True)
        samples = [[], [], []]
        for _ in range(5):
            out = subprocess.run([drv_bin], check=True, capture_output=True, text=True).stdout.strip()
            vals = list(map(float, out.split()))
            for i in range(3):
                samples[i].append(vals[i])
        for s in samples:
            s.sort()
        return {
            "example": nth_path.name,
            "hybrid": hybrid_name,
            "precision": "fp32" if fp32 else "fp64",
            "dt_s": dt,
            "steps_per_run": steps,
            "embedded_obj_bytes": obj_bytes,
            "euler_ns_per_step": round(samples[0][2], 2),
            "rk4_ns_per_step": round(samples[1][2], 2),
            "radau_analytical_cse_ns_per_step": round(samples[2][2], 2),
        }


def main() -> int:
    results = {
        "noether_version": "1.6.0",
        "method": "in-process clock_gettime(CLOCK_MONOTONIC), freestanding -O2 -ffreestanding -Wall -Wextra -Werror, Analytical CSE Jacobian Radau IIA",
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "hil_benchmarks": [
            bench_hil(REPO_ROOT / "examples" / "v11_dc_servo_plant.nth", "DCServo", 0.0002, fp32=False),
            bench_hil(REPO_ROOT / "examples" / "v11_dc_servo_plant.nth", "DCServo", 0.0002, fp32=True),
            bench_hil(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth", "StiffThermalDamper", 0.001, fp32=False),
            bench_hil(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth", "StiffThermalDamper", 0.001, fp32=True),
        ],
    }
    out_path = REPO_ROOT / "benchmarks" / "results_v16.json"
    out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
