"""Noether v0.7 Test Suite — Nonlinear INDEX1_NEWTON DAE, Baumgarte Stabilization, RK45 Bisection, and C99 Lists."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from noether.codegen_c import compile_nir_to_binary
from noether.diagnostics import NoetherError
from noether.interpreter import Interpreter
from noether.ir import lower_to_nir
from noether.modules import load_program_with_imports
from noether.parser import parse_source
from noether.typechecker import TypeChecker


def run_both(code: str):
    prog = parse_source(code, "<v07_test>")
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)

    interp = Interpreter(nir)
    i_out = "\n".join(interp.run(capture_output=True)).strip()
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        c_p, b_p = os.path.join(td, "t.c"), os.path.join(td, "t_bin")
        compile_nir_to_binary(nir, c_p, b_p)
        n_out = subprocess.run([b_p], capture_output=True, text=True, check=True).stdout.strip()
    assert i_out == n_out, f"Differential mismatch!\nInterp:\n{i_out}\nNative:\n{n_out}"
    return i_out, tc


class TestNoetherV07(unittest.TestCase):
    def test_01_nonlinear_transcendental_index1_dae_newton_solver(self):
        path = os.path.join(ROOT, "examples", "v07_nonlinear_dae_and_lists.nth")
        prog, _ = load_program_with_imports(path)
        tc = TypeChecker()
        tc.check_program(prog)
        self.assertEqual(tc.dae_results["NonlinearDiodeRC"].status, "INDEX1_NEWTON")
        nir = lower_to_nir(prog, tc)

        i_out = "\n".join(Interpreter(nir).run(capture_output=True)).strip()
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            c_p, b_p = os.path.join(td, "n.c"), os.path.join(td, "n_bin")
            compile_nir_to_binary(nir, c_p, b_p)
            n_out = subprocess.run([b_p], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(i_out, n_out)
        e_val = float(n_out.splitlines()[0].split()[-1])
        self.assertAlmostEqual(e_val, 0.004049, places=4)

    def test_02_baumgarte_stabilization_holds_tight_manifold_over_100s(self):
        out, tc = run_both("""
            hybrid LongPendulum {
                param L: m = 1.0 [m];
                param g: m/s^2 = 9.81 [m/s^2];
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
                invariant abs(x * x + y * y - L * L) < 0.001 [m^2];
            }
            let e = simulate(LongPendulum, 100.0 [s], 0.01 [s], "rk4");
            print(e);
        """)
        self.assertTrue(tc.dae_results["LongPendulum"].baumgarte_stabilized)
        self.assertAlmostEqual(float(out), 9.81, places=2)

    def test_03_rk45_continuous_zero_crossing_bouncing_ball(self):
        out, _ = run_both("""
            hybrid BallRK45 {
                param g: m/s^2 = 9.81 [m/s^2];
                state x: m = 1.0 [m];
                state v: m/s = 0.0 [m/s];
                assume x >= 0.0 [m];
                der x = v;
                der v = -g;
                energy = 0.5 * 1.0 [kg] * v * v + 1.0 [kg] * g * x;
                on x <= 0.0 [m] && v < 0.0 [m/s] {
                    x = 0.0 [m];
                    v = -0.8 * v;
                }
            }
            let e = simulate(BallRK45, 0.8 [s], 0.02 [s], "rk45");
            print(e);
        """)
        self.assertAlmostEqual(float(out), 6.2784, places=2)

    def test_04_c99_native_list_literals_indexing_and_len(self):
        out, _ = run_both("""
            let speeds: [m/s] = [10.0 [m/s], 20.0 [m/s], 30.0 [m/s]];
            let ids: [i64] = [1, 2, 3, 4];
            let mut s: m/s = 0.0 [m/s];
            for i in 0..len(speeds) {
                s = s + speeds[i];
            }
            print(s, ids[2], len(ids));
        """)
        self.assertEqual(out, "60.000000 3 4")

    def test_05_reject_heterogeneous_physical_list(self):
        prog = parse_source("let bad = [1.0 [m], 2.0 [s]];", "<bad_list>")
        tc = TypeChecker()
        with self.assertRaises(NoetherError) as ctx:
            tc.check_program(prog)
        self.assertEqual(ctx.exception.category, "TypeError")


if __name__ == "__main__":
    unittest.main(verbosity=2)
