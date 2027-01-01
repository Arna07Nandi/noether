"""Noether v1.3.0 In-Process Embedded HIL Benchmark Suite (clock_gettime CLOCK_MONOTONIC).

Measures per-step freestanding C99 HIL latency (ns/step) for:
  - Fixed-step Euler (`step_euler`)
  - Fixed-step RK4 (`step_rk4`)
  - Fixed-step L-stable 2-stage Radau IIA (`step_radau`)
and `.o` object footprint on DCServo and StiffThermalDamper plants.
"""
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


def bench_hil(nth_path: Path, hybrid_name: str, dt: float, steps: int = 20000) -> dict:
    with tempfile.TemporaryDirectory() as td:
        hil_c = os.path.join(td, "hil.c")
        hil_o = os.path.join(td, "hil.o")
        drv_c = os.path.join(td, "drv.c")
        drv_bin = os.path.join(td, "drv")
        subprocess.run([NOETHER_BIN, "build", str(nth_path), "--target", "embedded", "-o", hil_c],
                       check=True, capture_output=True, text=True)
        subprocess.run(["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", hil_c, "-o", hil_o],
                       check=True, capture_output=True, text=True)
        obj_bytes = os.path.getsize(hil_o)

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
        if (mode == 0) nth_hil_{hybrid_name}_step_euler(&c, {dt});
        else if (mode == 1) nth_hil_{hybrid_name}_step_rk4(&c, {dt});
        else nth_hil_{hybrid_name}_step_radau(&c, {dt});
    }}
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double ns = (double)(t1.tv_sec - t0.tv_sec) * 1e9 + (double)(t1.tv_nsec - t0.tv_nsec);
    if (c.t < -1.0) printf("never\\n");
    return ns / (double){steps};
}}

int main(void) {{
    double e_ns = bench_method(0);
    double r4_ns = bench_method(1);
    double rad_ns = bench_method(2);
    printf("%.2f %.2f %.2f\\n", e_ns, r4_ns, rad_ns);
    return 0;
}}
"""
        Path(drv_c).write_text(drv_code, encoding="utf-8")
        subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", drv_c, hil_o, "-lm", "-o", drv_bin],
                       check=True, capture_output=True, text=True)
        # Warmup + 5 runs, take median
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
            "dt_s": dt,
            "steps_per_run": steps,
            "embedded_obj_bytes": obj_bytes,
            "euler_ns_per_step": round(samples[0][2], 2),
            "rk4_ns_per_step": round(samples[1][2], 2),
            "radau_ns_per_step": round(samples[2][2], 2),
        }


def main() -> int:
    results = {
        "noether_version": "1.3.0",
        "method": "in-process clock_gettime(CLOCK_MONOTONIC), freestanding -O2 -ffreestanding -Wall -Wextra -Werror",
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "hil_benchmarks": [
            bench_hil(REPO_ROOT / "examples" / "v11_dc_servo_plant.nth", "DCServo", 0.0002, steps=20000),
            bench_hil(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth", "StiffThermalDamper", 0.001, steps=20000),
        ],
    }
    out_path = REPO_ROOT / "benchmarks" / "results_v13.json"
    out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
