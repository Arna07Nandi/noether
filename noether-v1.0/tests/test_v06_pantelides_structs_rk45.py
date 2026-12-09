"""Noether v0.6 Test Suite — Pantelides Index-3 DAE Reduction, Generic Structs, and Adaptive RK45."""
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
    prog = parse_source(code, "<v06_test>")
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
    return i_out, tc, interp


def expect_err(code: str, cat: str):
    prog = parse_source(code, "<v06_neg>")
    tc = TypeChecker()
    try:
        tc.check_program(prog)
    except NoetherError as e:
        assert e.category == cat, f"Expected {cat}, got {e.category}: {e.message}"
        return e
    raise AssertionError(f"Expected compile error '{cat}', but compiled cleanly!")


class TestNoetherV06(unittest.TestCase):
    def test_01_pantelides_index3_cartesian_pendulum(self):
        path = os.path.join(ROOT, "examples", "v06_cartesian_pendulum_index3_dae.nth")
        prog, _ = load_program_with_imports(path)
        tc = TypeChecker()
        tc.check_program(prog)
        dres = tc.dae_results["CartesianPendulum"]
        self.assertEqual(dres.status, "INDEX_REDUCED_CLOSED_FORM")
        self.assertEqual(dres.dae_index, 3)

        nir = lower_to_nir(prog, tc)
        i_out = "\n".join(Interpreter(nir).run(capture_output=True)).strip()
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            c_p, b_p = os.path.join(td, "p.c"), os.path.join(td, "p_bin")
            compile_nir_to_binary(nir, c_p, b_p)
            n_out = subprocess.run([b_p], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(i_out, n_out)
        energy_val = float(n_out.splitlines()[0].split()[-1])
        self.assertAlmostEqual(energy_val, 9.81, places=3)

    def test_02_generic_struct_with_dimensions_and_frames(self):
        out, tc, _ = run_both("""
            frame World; frame Body;
            struct VecBox<D, F> {
                origin: Vec3<D, F>,
                span: Quantity<D>
            }
            fn box_reach<D, F>(b: VecBox<D, F>) -> Quantity<D> {
                return norm(b.origin) + b.span;
            }
            let bw: VecBox<m, World> = VecBox { origin: vec3(3.0, 4.0, 0.0) [m @ World], span: 2.0 [m] };
            let bb: VecBox<m/s, Body> = VecBox { origin: vec3(0.0, 3.0, 4.0) [m/s @ Body], span: 1.5 [m/s] };
            print(box_reach(bw), box_reach(bb));
        """)
        self.assertEqual(out, "7.000000 6.500000")
        self.assertTrue(any("VecBox__" in s for s in tc.structs))

    def test_03_reject_generic_struct_dimension_conflict(self):
        expect_err("""
            struct Phase1D<D> { pos: Quantity<D>, vel: Quantity<D/s> }
            let bad = Phase1D { pos: 1.0 [m], vel: 2.0 [rad/s] };
        """, "GenericUnificationError")

    def test_04_reject_generic_struct_wrong_frame_arg(self):
        expect_err("""
            frame World; frame Sensor;
            struct VecBox<D, F> { origin: Vec3<D, F>, span: Quantity<D> }
            let bw: VecBox<m, World> = VecBox { origin: vec3(1.0, 0.0, 0.0) [m @ Sensor], span: 1.0 [m] };
        """, "TypeError")

    def test_05_adaptive_rk45_matches_analytical_and_reduces_steps(self):
        out, _, interp = run_both("""
            hybrid Osc {
                param m: kg = 1.0 [kg];
                param k: N/m = 4.0 [N/m];
                state x: m = 1.0 [m];
                state v: m/s = 0.0 [m/s];
                der x = v;
                der v = -(k * x) / m;
                energy = 0.5 * m * v * v + 0.5 * k * x * x;
            }
            let e = simulate(Osc, 20.0 [s], 0.05 [s], "rk45");
            print(e);
        """)
        self.assertAlmostEqual(float(out), 2.0, places=4)
        self.assertLess(interp.rk45_accepted_steps, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
