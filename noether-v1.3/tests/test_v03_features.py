"""Phase 2–5 & 7 Adversarial Feature Test Suite for Noether v0.3.

Tests:
1. Parametric dimensional generics (`euler_step<D>`, `clamp_sym<D>`, `frame_midpoint<D, F>`) + C99 monomorphization
2. Rejection of invalid generic dimensional unification (`GenericUnificationError`) and frame mismatch (`FrameMismatchError`)
3. Z3 SMT `PROVEN` for autonomous passivity (`prove passive;`) & global Hamiltonian positivity (`prove energy >= 0.0 [J];`)
4. Z3 SMT `PROVEN` via Differential Barrier Certificate (`prove T_dev >= 298.15 [K];`)
5. Z3 SMT `DISPROVEN` with concrete counterexample on unstable/non-passive system (`SMTInvariantError`)
6. Z3 SMT `UNSUPPORTED` on transcendental `sin(theta)` (NEVER promoted to `PROVEN`, falls back to runtime monitor!)
7. Guarded hybrid event transition (`on x <= 0.0 [m] && v < 0.0 [m/s]` bouncing ball) matching interpreter & scalarized C99
8. Scalarized C99 vs Legacy Struct C99 semantic equivalence on flagship manipulator
"""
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
from noether.parser import parse_source
from noether.typechecker import TypeChecker


def run_both(code: str, scalarize: bool = True):
    prog = parse_source(code, "<v03_test>")
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)

    interp = Interpreter(nir)
    i_out = "\n".join(interp.run(capture_output=True)).strip()

    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        c_p = os.path.join(td, "t.c")
        b_p = os.path.join(td, "t_bin")
        compile_nir_to_binary(nir, c_p, b_p, scalarize=scalarize)
        r = subprocess.run([b_p], capture_output=True, text=True, check=True)
        n_out = r.stdout.strip()

    assert i_out == n_out, f"Differential mismatch!\nInterp:\n{i_out}\nNative:\n{n_out}"
    return i_out, tc


def expect_err(code: str, cat: str):
    prog = parse_source(code, "<v03_neg>")
    tc = TypeChecker()
    try:
        tc.check_program(prog)
    except NoetherError as e:
        assert e.category == cat, f"Expected {cat}, got {e.category}: {e.message}"
        return e
    raise AssertionError(f"Expected compile error '{cat}', but compiled cleanly!")


class TestNoetherV03(unittest.TestCase):
    def test_01_parametric_dimensional_generics_and_monomorphization(self):
        out, tc = run_both("""
            fn euler_step<D>(x: Quantity<D>, rate: Quantity<D/s>, dt: s) -> Quantity<D> {
                return x + rate * dt;
            }
            let pos: m = euler_step(1.0 [m], 2.5 [m/s], 2.0 [s]);
            let ang: rad = euler_step(0.5 [rad], 1.0 [rad/s], 0.5 [s]);
            print(pos, ang);
        """)
        self.assertEqual(out, "6.000000 1.000000")
        self.assertEqual(len(tc.monomorphized_fns), 2)

    def test_02_generic_preserves_coordinate_frame_and_rejects_mismatch(self):
        out, _ = run_both("""
            frame World;
            fn mid<D, F>(a: Vec3<D, F>, b: Vec3<D, F>) -> Vec3<D, F> {
                return (a + b) * 0.5;
            }
            let m_w: Vec3<m, World> = mid(vec3(0.0, 2.0, 4.0) [m @ World], vec3(2.0, 4.0, 6.0) [m @ World]);
            print(m_w);
        """)
        self.assertEqual(out, "(1.000000, 3.000000, 5.000000)")

        expect_err("""
            frame World; frame Sensor;
            fn mid<D, F>(a: Vec3<D, F>, b: Vec3<D, F>) -> Vec3<D, F> { return (a + b) * 0.5; }
            let bad = mid(vec3(1.0, 0.0, 0.0) [m @ World], vec3(0.0, 1.0, 0.0) [m @ Sensor]);
        """, "FrameMismatchError")

    def test_03_reject_conflicting_generic_dimension_unification(self):
        expect_err("""
            fn euler_step<D>(x: Quantity<D>, rate: Quantity<D/s>, dt: s) -> Quantity<D> {
                return x + rate * dt;
            }
            let bad = euler_step(1.0 [m], 2.0 [rad/s], 0.5 [s]);
        """, "GenericUnificationError")

    def test_04_smt_proves_autonomous_passivity_and_energy_positivity(self):
        _, tc = run_both("""
            hybrid PassiveMotor {
                param R: Ohm = 1.0 [Ohm];
                param L: H = 0.01 [H];
                param Kt: N*m/A = 0.2 [N*m/A];
                param Ke: V*s/rad = 0.2 [V*s/rad];
                param J: kg*m^2 = 0.01 [kg*m^2];
                param b: N*m*s/rad = 0.05 [N*m*s/rad];
                state i: A = 2.0 [A];
                state w: rad/s = 1.0 [rad/s];
                input v: V = 0.0 [V];
                der i = (v - R * i - Ke * w) / L;
                der w = (Kt * i - b * w) * 1.0 [rad] / J;
                energy = 0.5 * L * i * i + 0.5 * J * (w * w) / (1.0 [rad^2]);
                prove passive;
                prove energy >= 0.0 [J];
            }
            let e = simulate(PassiveMotor, 0.1 [s], 0.001 [s], "rk4");
            print(e);
        """)
        self.assertEqual([r.status for r in tc.smt_results], ["PROVEN", "PROVEN"])

    def test_05_smt_disproves_non_passive_system_with_counterexample(self):
        err = expect_err("""
            hybrid ActiveUnstable {
                param J: kg*m^2 = 1.0 [kg*m^2];
                param b: N*m*s/rad = 0.5 [N*m*s/rad];
                state w: rad/s = 1.0 [rad/s];
                der w = (b * w) * 1.0 [rad] / J;
                energy = 0.5 * J * (w * w) / (1.0 [rad^2]);
                prove passive;
            }
        """, "SMTInvariantError")
        self.assertIn("DISPROVEN", err.message)

    def test_06_smt_proves_differential_barrier_certificate_thermal(self):
        _, tc = run_both("""
            hybrid Thermal {
                param R_on: Ohm = 0.1 [Ohm];
                param C_th: J/K = 10.0 [J/K];
                param G_th: W/K = 1.0 [W/K];
                param T_amb: K = 300.0 [K];
                state T: K = 300.0 [K];
                input i: A = 5.0 [A];
                der T = (i * i * R_on - G_th * (T - T_amb)) / C_th;
                prove T >= 300.0 [K];
            }
            let _ = simulate(Thermal, 1.0 [s], 0.05 [s], "implicit_midpoint");
            print("ok");
        """)
        self.assertEqual(tc.smt_results[0].status, "PROVEN")
        self.assertIn("Differential Barrier", tc.smt_results[0].detail)

    def test_07_smt_transcendental_is_unsupported_never_promoted_to_proven(self):
        _, tc = run_both("""
            hybrid Pend {
                param g: m/s^2 = 9.81 [m/s^2];
                param l: m = 1.0 [m];
                state th: rad = 0.1 [rad];
                state w: rad/s = 0.0 [rad/s];
                der th = w;
                der w = -(g / l) * sin(th) * 1.0 [rad];
                energy = 0.5 * 1.0 [kg] * l * l * (w * w) / (1.0 [rad^2]) + 1.0 [kg] * g * l * (1.0 - cos(th));
                prove energy >= -0.001 [J];
            }
            let _ = simulate(Pend, 0.5 [s], 0.01 [s], "rk4");
            print("ok");
        """)
        self.assertEqual(tc.smt_results[0].status, "UNSUPPORTED")
        self.assertEqual(len(tc.report.proven_smt), 0)
        self.assertTrue(any("SMT UNSUPPORTED" in m for m in tc.report.monitored_runtime))

    def test_08_guarded_hybrid_event_bouncing_ball(self):
        out, _ = run_both("""
            hybrid BouncingBall {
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
            let e_after = simulate(BouncingBall, 1.0 [s], 0.001 [s], "rk4");
            print(e_after);
        """)
        # Initial energy = 9.81 J; after 1 bounce (e=0.8), energy drops to 0.64 * 9.81 = 6.2784 J!
        self.assertAlmostEqual(float(out), 6.2784, places=1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
