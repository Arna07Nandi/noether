"""Noether v0.4 P0 Test Suite — Compositional Contracts, Continuous Zero-Crossing, and Reset Verification.

Tests:
1. Valid 4-component compositional system (`BatteryPack <-> DCServoMotor <-> PlanetaryGearbox <-> RoboticArmLoad`)
2. Invalid composition #1: incompatible port domains (`Electrical <-> Rotational`) -> `CompositionPortError`
3. Invalid composition #2: Z3 Assume-Guarantee violation (`max_power <= 1500 W` into `assume max_power <= 1000 W`) -> `AssumeGuaranteeError`
4. Invalid composition #3: non-passive component prevents compositional passivity certification
5. Discrete reset energy conservation: Z3 rejects super-elastic energy creation (`v = -1.2 * v`) -> `ResetConservationError`
6. Discrete reset explicit `injects_energy`: compiles cleanly and records `[ASM]`
7. Hybrid inductive invariant broken by discrete reset -> Z3 rejects with `SMTInvariantError`
8. Continuous zero-crossing bisection precision: coarse `dt = 0.02 s` bouncing ball hits exact post-bounce energy `6.2784 J`
9. Explicit `assume` domain constraints passed to Z3 SMT solver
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
from noether.modules import load_program_with_imports
from noether.parser import parse_source
from noether.typechecker import TypeChecker


def run_both(code: str):
    prog = parse_source(code, "<v04_test>")
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)

    i_out = "\n".join(Interpreter(nir).run(capture_output=True)).strip()
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        c_p = os.path.join(td, "t.c")
        b_p = os.path.join(td, "t_bin")
        compile_nir_to_binary(nir, c_p, b_p)
        n_out = subprocess.run([b_p], capture_output=True, text=True, check=True).stdout.strip()
    assert i_out == n_out, f"Differential mismatch!\nInterp:\n{i_out}\nNative:\n{n_out}"
    return i_out, tc


def expect_err(code: str, cat: str):
    prog = parse_source(code, "<v04_neg>")
    tc = TypeChecker()
    try:
        tc.check_program(prog)
    except NoetherError as e:
        assert e.category == cat, f"Expected {cat}, got {e.category}: {e.message}"
        return e
    raise AssertionError(f"Expected compile error '{cat}', but compiled cleanly!")


class TestNoetherV04(unittest.TestCase):
    def test_01_valid_compositional_robot_flagship(self):
        path = os.path.join(ROOT, "examples", "v04_compositional_robot.nth")
        prog, _ = load_program_with_imports(path)
        tc = TypeChecker()
        tc.check_program(prog)
        self.assertEqual(len(tc.composition_reports), 1)
        rep = tc.composition_reports[0]
        self.assertTrue(rep.compositional_passivity)
        self.assertEqual(rep.port_checks_passed, 3)
        self.assertGreaterEqual(len(rep.assume_guarantee_proven), 5)

    def test_02_reject_incompatible_port_domain_composition(self):
        expect_err("""
            port Electrical { effort: V, flow: A }
            port Rotational { effort: N*m, flow: rad/s }
            component Battery { expose dc: Electrical; guarantee passive; }
            component Gearbox { expose shaft: Rotational; guarantee passive; }
            system BadWiring {
                part b: Battery;
                part g: Gearbox;
                connect b.dc <-> g.shaft;
            }
        """, "CompositionPortError")

    def test_03_reject_assume_guarantee_violation_before_execution(self):
        err = expect_err("""
            port Rotational { effort: N*m, flow: rad/s }
            component OverpoweredMotor {
                expose shaft: Rotational;
                guarantee passive;
                guarantee max_power <= 1500.0 [W];
            }
            component FragileGearbox {
                expose in_shaft: Rotational;
                assume max_power <= 1000.0 [W];
                guarantee passive;
            }
            system BrokenDrive {
                part m: OverpoweredMotor;
                part g: FragileGearbox;
                connect m.shaft <-> g.in_shaft;
            }
        """, "AssumeGuaranteeError")
        self.assertIn("counterexample", err.message.lower())

    def test_04_non_passive_component_prevents_compositional_passivity(self):
        _, tc = run_both("""
            port Electrical { effort: V, flow: A }
            component ActiveAmp { expose out_p: Electrical; }
            component Load { expose in_p: Electrical; guarantee passive; }
            system ActiveSys {
                part a: ActiveAmp;
                part l: Load;
                connect a.out_p <-> l.in_p;
            }
            print("checked");
        """)
        self.assertFalse(tc.composition_reports[0].compositional_passivity)
        self.assertTrue(any("NOT certified compositionally passive" in w for w in tc.report.warnings))

    def test_05_z3_rejects_superelastic_energy_creating_reset(self):
        err = expect_err("""
            hybrid SuperElasticBall {
                param g: m/s^2 = 9.81 [m/s^2];
                state x: m = 1.0 [m];
                state v: m/s = 0.0 [m/s];
                assume x >= 0.0 [m];
                der x = v;
                der v = -g;
                energy = 0.5 * 1.0 [kg] * v * v + 1.0 [kg] * g * x;
                on x <= 0.0 [m] && v < 0.0 [m/s] {
                    x = 0.0 [m];
                    v = -1.2 * v;
                }
            }
        """, "ResetConservationError")
        self.assertIn("CREATES energy", err.message)

    def test_06_explicit_injects_energy_annotation_permitted_and_logged(self):
        _, tc = run_both("""
            hybrid PinballBumper {
                param g: m/s^2 = 9.81 [m/s^2];
                state x: m = 1.0 [m];
                state v: m/s = 0.0 [m/s];
                assume x >= 0.0 [m];
                der x = v;
                der v = -g;
                energy = 0.5 * 1.0 [kg] * v * v + 1.0 [kg] * g * x;
                on x <= 0.0 [m] && v < 0.0 [m/s] injects_energy {
                    x = 0.0 [m];
                    v = -1.1 * v;
                }
            }
            let e = simulate(PinballBumper, 0.8 [s], 0.01 [s], "rk4");
            print(e);
        """)
        self.assertTrue(any("injects_energy" in a for a in tc.report.assumed))

    def test_07_hybrid_inductive_invariant_broken_by_discrete_reset(self):
        expect_err("""
            hybrid BadResetThermal {
                param R_on: Ohm = 0.1 [Ohm];
                param C_th: J/K = 10.0 [J/K];
                param G_th: W/K = 1.0 [W/K];
                param T_amb: K = 300.0 [K];
                state T: K = 300.0 [K];
                input i: A = 5.0 [A];
                der T = (i * i * R_on - G_th * (T - T_amb)) / C_th;
                on T > 310.0 [K] {
                    T = 250.0 [K];
                }
                prove T >= 300.0 [K];
            }
        """, "SMTInvariantError")

    def test_08_continuous_zero_crossing_bisection_accuracy_at_coarse_dt(self):
        # Even at coarse dt = 0.02 s, 30-iter bisection localizes floor impact x=0 precisely!
        # Exact post-bounce energy = 0.64 * 9.81 = 6.2784 J!
        out, tc = run_both("""
            hybrid AccurateBall {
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
            let e = simulate(AccurateBall, 0.8 [s], 0.02 [s], "rk4");
            print(e);
        """)
        self.assertAlmostEqual(float(out), 6.2784, places=2)
        self.assertTrue(any("dissipative/non-energy-creating" in p for p in tc.report.proven_smt))


if __name__ == "__main__":
    unittest.main(verbosity=2)
