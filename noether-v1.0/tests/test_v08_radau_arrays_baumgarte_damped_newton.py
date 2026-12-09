#!/usr/bin/env python3
"""Noether v0.8 Automated Test Suite (6 tests).

Covers:
1. L-stable 2-stage 3rd-order Radau IIA damping ultra-stiff modes where implicit_midpoint oscillates.
2. Armijo damped backtracking Newton-Raphson converging on Shockley exponential DAE from far initial guess.
3. Compile-time fixed-size physical arrays ([T; N]) exact-capacity C99 lowering.
4. Static rejection of fixed-size array length mismatch (ArrayLengthError).
5. Static rejection of out-of-bounds constant array index (IndexBoundsError).
6. Per-hybrid tunable `baumgarte = <alpha>;` and explicit stability advisory warning.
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
from noether.diagnostics import NoetherError
from noether.ir import lower_to_nir
from noether.interpreter import Interpreter
from noether.codegen_c import CCodeGen


def run_both(src: str):
    prog = parse_source(src, "<test_v08>")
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
    return out_c, tc, c_code


class TestNoetherV08(unittest.TestCase):
    def test_01_l_stable_radau_damps_ultra_stiff_mode_where_midpoint_oscillates(self):
        # tau = R*C = 1e-4 s, dt = 0.01 s => lambda*dt = -100 (ultra-stiff!)
        # Exact energy at t=0.1s is ~0 (exp(-2000)).
        # Implicit Midpoint has R(-100) = -49/51 => after 10 steps retains ~(49/51)^20 = 45% energy!
        # L-stable Radau IIA has R(-100) ~ -0.019 => damps to ~0 in a few steps!
        src = """
            hybrid UltraStiff {
                param R: Ohm = 1.0 [Ohm];
                param C: F = 0.0001 [F];
                state vc: V = 10.0 [V];
                der vc = -vc / (R * C);
                energy = 0.5 * C * vc * vc;
            }
            let e_radau = simulate(UltraStiff, 0.1 [s], 0.01 [s], "radau");
            let e_imp = simulate(UltraStiff, 0.1 [s], 0.01 [s], "implicit_midpoint");
            print(e_radau, e_imp);
        """
        out, tc, _ = run_both(src)
        e_radau, e_imp = [float(x) for x in out.split()]
        self.assertLess(e_radau, 1e-6, "Radau IIA must damp ultra-stiff mode to ~0")
        self.assertGreater(e_imp, 1e-3, "Implicit midpoint retains parasitic ringing on lambda*dt=-100")
        self.assertTrue(any("Radau IIA" in s for s in tc.report.proven_static))

    def test_02_damped_backtracking_newton_converges_on_shockley_exponential_dae(self):
        # Shockley diode loop: v_d + 0.001*(exp(v_d / 0.5) - 1) == 5.0, started far at v_d = 8.0 V!
        src = """
            hybrid ShockleyRC {
                param R: Ohm = 100.0 [Ohm];
                param C: F = 0.001 [F];
                param v_in: V = 5.0 [V];
                state vc: V = 0.0 [V];
                alg v_d: V = 8.0 [V];
                eq v_d + 0.001 [V] * (exp(v_d / 0.5 [V]) - 1.0) == v_in;
                der vc = (v_d - vc) / (R * C);
                energy = 0.5 * C * vc * vc;
            }
            let e = simulate(ShockleyRC, 0.5 [s], 0.005 [s], "radau");
            print(e);
        """
        out, tc, _ = run_both(src)
        self.assertEqual(tc.dae_results["ShockleyRC"].status, "INDEX1_NEWTON")
        # Independent reference root
        v = 3.0
        for _ in range(50):
            f = v + 0.001 * (math.exp(v / 0.5) - 1.0) - 5.0
            df = 1.0 + 0.002 * math.exp(v / 0.5)
            v -= f / df
        vc_exact = v * (1.0 - math.exp(-0.5 / (100.0 * 0.001)))
        e_exact = 0.5 * 0.001 * vc_exact * vc_exact
        self.assertAlmostEqual(float(out), e_exact, places=5)

    def test_03_fixed_size_physical_array_exact_c99_lowering(self):
        src = """
            let gains: [N/m; 3] = [10.0 [N/m], 20.0 [N/m], 30.0 [N/m]];
            let idx: [i64; 2] = [0, 2];
            let s: N/m = gains[idx[0]] + gains[1] + gains[idx[1]];
            print(s, len(gains), len(idx));
        """
        out, _, c_code = run_both(src)
        self.assertEqual(out, "60.000000 3 2")
        self.assertIn("typedef struct { double data[3]; int64_t len; } NthArr_f64_3;", c_code)
        self.assertIn("typedef struct { int64_t data[2]; int64_t len; } NthArr_i64_2;", c_code)

    def test_04_reject_fixed_size_array_length_mismatch(self):
        prog = parse_source("let bad: [m; 3] = [1.0 [m], 2.0 [m]];", "<bad_len>")
        tc = TypeChecker()
        with self.assertRaises(NoetherError) as ctx:
            tc.check_program(prog)
        self.assertEqual(ctx.exception.category, "ArrayLengthError")

    def test_05_reject_static_out_of_bounds_array_index(self):
        prog = parse_source("let a: [m; 3] = [1.0 [m], 2.0 [m], 3.0 [m]]; let x = a[3];", "<oob>")
        tc = TypeChecker()
        with self.assertRaises(NoetherError) as ctx:
            tc.check_program(prog)
        self.assertEqual(ctx.exception.category, "IndexBoundsError")

    def test_06_per_hybrid_tunable_baumgarte_alpha_and_explicit_warning(self):
        src = """
            hybrid TunedPendulum {
                baumgarte = 20.0;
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
            let e = simulate(TunedPendulum, 1.0 [s], 0.05 [s], "rk4");
            print(e);
        """
        out, tc, _ = run_both(src)
        # alpha * dt = 20.0 * 0.05 = 1.0 > 0.5 => explicit stability warning emitted!
        self.assertTrue(any("alpha*dt" in w for w in tc.report.warnings))
        self.assertTrue(tc.dae_results["TunedPendulum"].baumgarte_stabilized)
        self.assertAlmostEqual(float(out), 9.81, places=1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
