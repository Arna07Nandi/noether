"""Noether v1.4.0 Regression & Stress Tests:
1. Analytical CSE Jacobian inside freestanding Embedded HIL Radau IIA (zero finite-difference loop).
2. `--fp32` single-precision Cortex-M4F embedded HIL mode (`sizeof(nth_real_t) == 4`, `-ffreestanding -Werror`).
3. `--target fmu` FMI 3.0 Co-Simulation XML + C99 wrapper compiled and stepped end-to-end.
4. Per-hybrid Z3 `QF_FP` IEEE-754 binary64 audit in `verify --json` and `verify --emit-smt`.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
import z3

REPO_ROOT = Path(__file__).resolve().parent.parent
NOETHER_BIN = str(REPO_ROOT / "bin" / "noether")


class TestNoetherV14(unittest.TestCase):
    def test_01_analytical_cse_jacobian_in_embedded_radau(self):
        ex = str(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth")
        with tempfile.TemporaryDirectory() as td:
            hil_c = os.path.join(td, "stiff_hil.c")
            hil_o = os.path.join(td, "stiff_hil.o")
            r = subprocess.run([NOETHER_BIN, "build", ex, "--target", "embedded", "--hil-integrator", "radau", "-o", hil_c],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            c_txt = Path(hil_c).read_text(encoding="utf-8")
            self.assertIn("v1.4 Analytical CSE Jacobian", c_txt)
            self.assertNotIn("eps1 =", c_txt)
            g = subprocess.run(["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", hil_c, "-o", hil_o],
                               capture_output=True, text=True)
            self.assertEqual(g.returncode, 0, g.stderr)

    def test_02_fp32_cortex_m4f_embedded_hil(self):
        ex = str(REPO_ROOT / "examples" / "v11_dc_servo_plant.nth")
        with tempfile.TemporaryDirectory() as td:
            hil_c = os.path.join(td, "servo_f32.c")
            hil_h = os.path.join(td, "servo_f32.h")
            hil_o = os.path.join(td, "servo_f32.o")
            drv_c = os.path.join(td, "drv.c")
            drv_bin = os.path.join(td, "drv")
            r = subprocess.run([NOETHER_BIN, "build", ex, "--target", "embedded", "--fp32", "--hil-integrator", "radau", "-o", hil_c],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("typedef float nth_real_t;", Path(hil_h).read_text(encoding="utf-8"))
            g = subprocess.run(["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", hil_c, "-o", hil_o],
                               capture_output=True, text=True)
            self.assertEqual(g.returncode, 0, g.stderr)

            Path(drv_c).write_text("""
#include <stdio.h>
#include "servo_f32.h"
int main(void) {
    NthHil_DCServo c;
    nth_hil_DCServo_init(&c);
    for (int i = 0; i < 100; ++i) {
        if (nth_hil_DCServo_step(&c, 0.0002f) != NTH_HIL_OK) return 2;
    }
    printf("%zu %.6f\\n", sizeof(nth_real_t), (double)nth_hil_DCServo_energy(&c));
    return 0;
}
""", encoding="utf-8")
            subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", drv_c, hil_o, "-lm", "-o", drv_bin],
                           check=True, capture_output=True, text=True)
            out = subprocess.run([drv_bin], check=True, capture_output=True, text=True).stdout.strip()
            sz_s, energy_s = out.split()
            self.assertEqual(int(sz_s), 4)
            self.assertGreaterEqual(float(energy_s), 0.0)

    def test_03_fmi3_cosimulation_export_and_execution(self):
        ex = str(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth")
        with tempfile.TemporaryDirectory() as td:
            fmu_dir = os.path.join(td, "stiff_fmu")
            r = subprocess.run([NOETHER_BIN, "build", ex, "--target", "fmu", "--hil-integrator", "radau", "-o", fmu_dir],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

            xml_path = os.path.join(fmu_dir, "modelDescription.xml")
            self.assertTrue(os.path.isfile(xml_path))
            root = ET.parse(xml_path).getroot()
            self.assertEqual(root.attrib.get("fmiVersion"), "3.0")
            self.assertEqual(root.attrib.get("generationTool"), "Noether v1.5.0")

            # Compile and run an FMI 3.0 orchestrator driver against the generated FMU C99 files
            orch_c = os.path.join(fmu_dir, "orchestrator.c")
            orch_bin = os.path.join(fmu_dir, "orchestrator")
            Path(orch_c).write_text("""
#include <stdio.h>
#include "fmi3_noether.h"
int main(void) {
    fmi3Instance inst = fmi3InstantiateCoSimulation("stiff_inst", "{noether-v1.5.0-stiffthermaldamper}", NULL, false, false, false, false, NULL, 0, NULL, NULL, NULL);
    if (!inst) return 2;
    if (fmi3EnterInitializationMode(inst, false, 0.0, 0.0, true, 0.5) != fmi3OK) return 6;
    if (fmi3ExitInitializationMode(inst) != fmi3OK) return 7;
    fmi3Boolean ev = false, term = false, early = false;
    fmi3Float64 last_t = 0.0;
    for (int i = 0; i < 25; ++i) {
        if (fmi3DoStep(inst, i * 0.02, 0.02, true, &ev, &term, &early, &last_t) != fmi3OK) return 3;
    }
    fmi3ValueReference vrs[2] = {0u, 7u}; /* time, energy */
    fmi3Float64 vals[2] = {0.0, 0.0};
    if (fmi3GetFloat64(inst, vrs, 2, vals, 2) != fmi3OK) return 4;
    fmi3ValueReference fvr[1] = {8u};
    fmi3Int32 fault[1] = {-1};
    if (fmi3GetInt32(inst, fvr, 1, fault, 1) != fmi3OK) return 5;
    printf("%.4f %.6f %d\\n", vals[0], vals[1], (int)fault[0]);
    fmi3FreeInstance(inst);
    return 0;
}
""", encoding="utf-8")
            hil_c = os.path.join(fmu_dir, "v13_embedded_hil_stiff_plant_hil.c")
            fmi_c = os.path.join(fmu_dir, "fmi3_wrapper.c")
            g = subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-I", fmu_dir, orch_c, fmi_c, hil_c, "-lm", "-o", orch_bin],
                               capture_output=True, text=True)
            self.assertEqual(g.returncode, 0, g.stderr)
            run = subprocess.run([orch_bin], check=True, capture_output=True, text=True)
            t_s, e_s, f_s = run.stdout.strip().split()
            self.assertAlmostEqual(float(t_s), 0.5, places=3)
            self.assertGreater(float(e_s), 0.0)
            self.assertLess(float(e_s), 2.0)
            self.assertEqual(int(f_s), 0)

    def test_04_per_hybrid_z3_qffp_certificate_and_smt2_export(self):
        ex = str(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth")
        with tempfile.TemporaryDirectory() as td:
            smt_dir = os.path.join(td, "smt_v14")
            r = subprocess.run([NOETHER_BIN, "verify", ex, "--json", "--emit-smt", smt_dir],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            cert = json.loads(r.stdout)
            self.assertEqual(cert["noether_version"], "1.5.0")
            logics = {ob["logic"] for ob in cert["smt_obligations"]}
            self.assertIn("QF_NRA", logics)
            self.assertIn("QF_FP", logics)

            # Re-verify every exported QF_NRA AND QF_FP .smt2 obligation independently in Z3
            for sf in sorted(Path(smt_dir).glob("*.smt2")):
                s = z3.Solver()
                s.from_string(sf.read_text(encoding="utf-8"))
                self.assertEqual(s.check(), z3.unsat, f"SMT2 obligation failed re-verification: {sf.name}")


if __name__ == "__main__":
    unittest.main()
