"""Noether v0.5 Test Suite — Index-1 DAEs, Z3 QF_FP Floating-Point Gap, and Freestanding Embedded HIL."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from noether.codegen_c import compile_nir_to_binary, generate_embedded_hil
from noether.diagnostics import NoetherError
from noether.fp_analyzer import run_z3_fp64_physical_audits
from noether.interpreter import Interpreter
from noether.ir import lower_to_nir
from noether.modules import load_program_with_imports
from noether.parser import parse_source
from noether.typechecker import TypeChecker


class TestNoetherV05(unittest.TestCase):
    def test_01_index1_dae_rc_divider_exact_steady_state(self):
        path = os.path.join(ROOT, "examples", "v05_dae_rc_divider.nth")
        prog, _ = load_program_with_imports(path)
        tc = TypeChecker()
        tc.check_program(prog)
        self.assertEqual(tc.dae_results["ConstrainedRCDivider"].status, "RESOLVED_CLOSED_FORM")
        nir = lower_to_nir(prog, tc)

        i_out = "\n".join(Interpreter(nir).run(capture_output=True)).strip()
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            c_p, b_p = os.path.join(td, "d.c"), os.path.join(td, "d_bin")
            compile_nir_to_binary(nir, c_p, b_p)
            n_out = subprocess.run([b_p], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(i_out, n_out)
        # Steady-state v_cap = 6.0 V => E = 0.5 * 0.001 * 36 = 0.018000 J
        val = float(n_out.split()[-1])
        self.assertAlmostEqual(val, 0.018, places=4)

    def test_02_reject_structurally_singular_dae(self):
        code = """
            hybrid SingularDAE {
                state x: m = 1.0 [m];
                alg z: m = 0.0 [m];
                eq x == 1.0 [m];
                der x = 0.0 [m/s];
            }
        """
        prog = parse_source(code, "<sing>")
        tc = TypeChecker()
        with self.assertRaises(NoetherError) as ctx:
            tc.check_program(prog)
        self.assertEqual(ctx.exception.category, "DAESingularityError")

    def test_03_reject_dae_dimension_mismatch(self):
        code = """
            hybrid BadDimDAE {
                state x: m = 1.0 [m];
                alg z: V = 0.0 [V];
                eq z == x;
                der x = 0.0 [m/s];
            }
        """
        prog = parse_source(code, "<baddim>")
        tc = TypeChecker()
        with self.assertRaises(NoetherError) as ctx:
            tc.check_program(prog)
        self.assertEqual(ctx.exception.category, "DimensionMismatchError")

    def test_04_z3_qf_fp_binary64_audit(self):
        audits = run_z3_fp64_physical_audits(timeout_ms=2000)
        self.assertEqual(audits[0].ieee754_fp64_status, "PROVEN (QF_FP)")
        self.assertIn(audits[1].ieee754_fp64_status, ("UNKNOWN", "DISPROVEN (1-ULP rounding)"))

    def test_05_freestanding_embedded_c99_hil_compiles_with_Werror_ffreestanding(self):
        path = os.path.join(ROOT, "examples", "v04_compositional_robot.nth")
        prog, _ = load_program_with_imports(path)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)
        hil_c = generate_embedded_hil(nir)
        code_only = "\n".join(l for l in hil_c.splitlines() if not l.strip().startswith("/*"))
        self.assertNotIn("<stdio.h>", code_only)
        self.assertNotIn("<stdlib.h>", code_only)
        self.assertNotIn("malloc(", code_only)
        self.assertNotIn("exit(", code_only)

        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            c_p = os.path.join(td, "hil.c")
            o_p = os.path.join(td, "hil.o")
            with open(c_p, "w") as f: f.write(hil_c)
            # Compile strictly with -ffreestanding -Wall -Wextra -Werror!
            res = subprocess.run(
                ["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-c", c_p, "-o", o_p],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, f"Freestanding compile failed:\n{res.stderr}")
            self.assertGreater(os.path.getsize(o_p), 0)

    def test_06_hil_closed_loop_harness_execution(self):
        path = os.path.join(ROOT, "examples", "v04_compositional_robot.nth")
        prog, _ = load_program_with_imports(path)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)
        hil_c = generate_embedded_hil(nir)
        harness = hil_c + """
#include <stdio.h>
int main(void) {
    NthHil_CoupledRobotDrive ctx;
    nth_hil_CoupledRobotDrive_init(&ctx);
    for (int i = 0; i < 200; ++i) {
        if (nth_hil_CoupledRobotDrive_step(&ctx, 0.005) != NTH_HIL_OK) return 1;
    }
    printf("HIL_OK theta=%.6f\\n", ctx.s_theta);
    return 0;
}
"""
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            c_p, b_p = os.path.join(td, "h.c"), os.path.join(td, "h_bin")
            with open(c_p, "w") as f: f.write(harness)
            subprocess.run(["gcc", "-std=c99", "-O2", c_p, "-o", b_p, "-lm"], check=True)
            out = subprocess.run([b_p], capture_output=True, text=True, check=True).stdout.strip()
            self.assertTrue(out.startswith("HIL_OK theta="))


if __name__ == "__main__":
    unittest.main(verbosity=2)
