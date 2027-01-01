#!/usr/bin/env python3
"""Noether v0.9 Automated Test Suite (5 tests).

Covers:
1. Compile-time symbolic analytical Jacobian synthesis on Index-3 DAE pendulum & inlining in C99.
2. Adaptive L-stable Radau IIA(3,2) on stiff two-timescale RC network (bit-exact interp == C99).
3. Continuous degree-2 collocation zero-crossing bisection in fixed `radau`.
4. Continuous degree-2 collocation zero-crossing bisection in `radau_adaptive`.
5. Graceful FD Jacobian fallback for `INDEX1_NEWTON` transcendental DAEs.
"""
import math
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from noether.parser import parse_source
from noether.typechecker import TypeChecker
from noether.ir import lower_to_nir
from noether.interpreter import Interpreter
from noether.codegen_c import CCodeGen


def run_both(src: str):
    prog = parse_source(src, "<test_v09>")
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)

    interp = Interpreter(nir)
    out_py = "\n".join(interp.run()).strip()

    c_code = CCodeGen(nir).generate()
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        c_path = os.path.join(td, "t.c")
        exe = os.path.join(td, "t")
        with open(c_path, "w") as f:
            f.write(c_code)
        subprocess.run(["gcc", "-std=c99", "-O2", c_path, "-lm", "-o", exe], check=True)
        out_c = subprocess.run([exe], capture_output=True, text=True, check=True).stdout.strip()

    assert out_py == out_c, f"Interpreter vs C99 mismatch:\nPY: {out_py}\nC99: {out_c}"
    return out_c, tc, c_code, interp


class TestNoetherV09(unittest.TestCase):
    def test_01_analytical_jacobian_synthesized_for_pendulum_dae_and_inlined_in_c99(self):
        src = """
            hybrid AnalytPend {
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
            let e = simulate(AnalytPend, 2.0 [s], 0.01 [s], "radau");
            print(e);
        """
        out, tc, c_code, _ = run_both(src)
        self.assertIn("AnalytPend", tc.jacobians)
        self.assertEqual(tc.jacobians["AnalytPend"].n_states, 4)
        self.assertTrue(any("analytical Jacobian" in s for s in tc.report.proven_static))
        # Ensure C99 uses analytical block assembly rather than FD perturbation loop in radau
        self.assertIn("double _j1 =", c_code)
        self.assertAlmostEqual(float(out), 9.81, places=1)

    def test_02_radau_adaptive_solves_stiff_two_timescale_circuit_accurately(self):
        src = """
            hybrid StiffDecay {
                param R: Ohm = 1.0 [Ohm];
                param C: F = 0.0001 [F];
                state vc: V = 10.0 [V];
                der vc = -vc / (R * C);
                energy = 0.5 * C * vc * vc;
            }
            let e = simulate(StiffDecay, 0.1 [s], 0.0001 [s], "radau_adaptive");
            print(e);
        """
        out, tc, _, interp = run_both(src)
        self.assertLess(float(out), 1e-6)
        self.assertTrue(any("Adaptive L-stable Radau IIA(3,2)" in s for s in tc.report.proven_static))
        self.assertLess(interp.radau_accepted_steps, 650, "Adaptive Radau should grow step size after fast transient")

    def test_03_radau_collocation_zero_crossing_bisection_bouncing_ball(self):
        src = """
            hybrid BallRadau {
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
            let e = simulate(BallRadau, 0.8 [s], 0.02 [s], "radau");
            print(e);
        """
        out, _, _, _ = run_both(src)
        self.assertAlmostEqual(float(out), 6.2784, places=4)

    def test_04_radau_adaptive_collocation_zero_crossing_bouncing_ball(self):
        src = """
            hybrid BallRadauAdapt {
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
            let e = simulate(BallRadauAdapt, 0.8 [s], 0.02 [s], "radau_adaptive");
            print(e);
        """
        out, _, _, _ = run_both(src)
        self.assertAlmostEqual(float(out), 6.2784, places=4)

    def test_05_index1_newton_gracefully_falls_back_to_fd_jacobian(self):
        src = """
            hybrid DiodeRadauAdapt {
                param R: Ohm = 100.0 [Ohm];
                param C: F = 0.001 [F];
                param v_in: V = 5.0 [V];
                state vc: V = 0.0 [V];
                alg v_d: V = 8.0 [V];
                eq v_d + 0.001 [V] * (exp(v_d / 0.5 [V]) - 1.0) == v_in;
                der vc = (v_d - vc) / (R * C);
                energy = 0.5 * C * vc * vc;
            }
            let e = simulate(DiodeRadauAdapt, 0.5 [s], 0.01 [s], "radau_adaptive");
            print(e);
        """
        out, tc, _, _ = run_both(src)
        self.assertNotIn("DiodeRadauAdapt", tc.jacobians)
        self.assertAlmostEqual(float(out), 0.006452, places=5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
