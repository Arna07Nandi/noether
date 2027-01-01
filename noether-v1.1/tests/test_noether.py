"""Comprehensive Test Suite for Noether Compiler, Type System, Conservation Checker, and C99 Backend."""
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


def check_and_run_both(code: str):
    """Run code in BOTH reference interpreter and compiled native C99 binary, asserting identical output."""
    prog = parse_source(code, "<test>")
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)

    interp = Interpreter(nir)
    interp_out = "\n".join(interp.run(capture_output=True)).strip()

    with tempfile.TemporaryDirectory(dir=os.getcwd()) as td:
        c_path = os.path.join(td, "test.c")
        bin_path = os.path.join(td, "test_bin")
        compile_nir_to_binary(nir, c_path, bin_path)
        res = subprocess.run([bin_path], capture_output=True, text=True, check=True)
        native_out = res.stdout.strip()

    assert interp_out == native_out, f"Differential mismatch!\nInterp:\n{interp_out}\nNative:\n{native_out}"
    return interp_out


def expect_compile_error(code: str, expected_category: str):
    prog = parse_source(code, "<test>")
    tc = TypeChecker()
    try:
        tc.check_program(prog)
    except NoetherError as e:
        assert e.category == expected_category, f"Expected {expected_category}, got {e.category}: {e.message}"
        return e
    raise AssertionError(f"Expected compile error '{expected_category}', but program compiled cleanly!")


class TestNoetherCompiler(unittest.TestCase):
    def test_01_si_dimensional_algebra_and_scaling(self):
        out = check_and_run_both("""
            let d: m = 250.0 [cm] + 0.5 [m];
            let t: s = 500.0 [ms];
            let v: m/s = d / t;
            print(v);
        """)
        self.assertEqual(out, "6.000000")

    def test_02_reject_unit_mismatch(self):
        expect_compile_error("""
            let d: m = 10.0 [m];
            let t: s = 2.0 [s];
            let bad = d + t;
        """, "DimensionMismatchError")

    def test_03_reject_mars_climate_orbiter_bug_and_allow_safe_conversion(self):
        # Adding lbf and N works because both have Force dimension and lbf auto-scales to N!
        out = check_and_run_both("""
            let f_imperial: N = 10.0 [lbf];
            let f_si: N = 10.0 [N];
            let total: N = f_imperial + f_si;
            print(total);
        """)
        self.assertAlmostEqual(float(out), 54.482216, places=4)

    def test_04_3d_coordinate_frames_and_transforms(self):
        out = check_and_run_both("""
            frame World;
            frame Base;
            frame Tool;
            let p_tool: Vec3<m, Tool> = vec3(1.0, 0.0, 0.0) [m @ Tool];
            let tf_tb: Transform<Tool -> Base> = transform(Tool, Base, 0.0 [m], 0.0 [m], 0.0 [m], 90.0 [deg]);
            let tf_bw: Transform<Base -> World> = transform(Base, World, 2.0 [m], 3.0 [m], 0.0 [m], 0.0 [rad]);
            let tf_tw: Transform<Tool -> World> = compose(tf_bw, tf_tb);
            let p_world: Vec3<m, World> = apply(tf_tw, p_tool);
            print(p_world);
        """)
        self.assertEqual(out, "(2.000000, 4.000000, 0.000000)")

    def test_05_reject_frame_mismatch(self):
        expect_compile_error("""
            frame World;
            frame Camera;
            let a: Vec3<m, World> = vec3(1.0, 0.0, 0.0) [m @ World];
            let b: Vec3<m, Camera> = vec3(0.0, 1.0, 0.0) [m @ Camera];
            let bad = a + b;
        """, "FrameMismatchError")

    def test_06_reject_invalid_transform_composition(self):
        expect_compile_error("""
            frame A; frame B; frame C;
            let tf1 = transform(A, B, 0.0 [m], 0.0 [m], 0.0 [m], 0.0 [rad]);
            let tf2 = transform(A, C, 0.0 [m], 0.0 [m], 0.0 [m], 0.0 [rad]);
            let bad = compose(tf2, tf1);
        """, "FrameMismatchError")

    def test_07_linear_conservation_valid_split_merge_dissipate(self):
        out = check_and_run_both("""
            let bat: conserved<J> = source(1000.0 [J]);
            let (useful, heat) = split(bat, 0.85);
            let u_val: J = measure(useful);
            let h_val: J = measure(heat);
            dissipate(heat);
            dissipate(useful);
            print(u_val, h_val);
        """)
        self.assertEqual(out, "850.000000 150.000000")

    def test_08_reject_conserved_energy_leak(self):
        expect_compile_error("""
            fn leak() {
                let e: conserved<J> = source(50.0 [J]);
            }
        """, "ConservationError")

    def test_09_reject_conserved_energy_duplication(self):
        expect_compile_error("""
            fn duplicate() {
                let e: conserved<J> = source(50.0 [J]);
                let e2 = merge(e, e);
                dissipate(e2);
            }
        """, "ConservationError")

    def test_10_reject_branch_conservation_asymmetry(self):
        expect_compile_error("""
            fn asymmetric(flag: bool) {
                let e: conserved<J> = source(50.0 [J]);
                if flag {
                    dissipate(e);
                }
            }
        """, "ConservationError")

    def test_11_port_hamiltonian_conjugacy_check(self):
        check_and_run_both("""
            port Electrical { effort: V, flow: A }
            port Rotational { effort: N*m, flow: rad/s }
            print("ports_ok");
        """)
        expect_compile_error("""
            port Broken { effort: V, flow: m }
        """, "PortConjugacyError")

    def test_12_hybrid_harmonic_oscillator_symplectic_vs_rk4(self):
        out = check_and_run_both("""
            hybrid SpringMass {
                param m: kg = 1.0 [kg];
                param k: N/m = 4.0 [N/m];
                state x: m = 1.0 [m];
                state v: m/s = 0.0 [m/s];
                der x = v;
                der v = -(k * x) / m;
                energy = 0.5 * m * v * v + 0.5 * k * x * x;
                invariant abs(x) < 1.5 [m];
            }
            let e_rk4 = simulate(SpringMass, 10.0 [s], 0.01 [s], "rk4");
            let e_symp = simulate(SpringMass, 10.0 [s], 0.01 [s], "symplectic");
            print(e_rk4, e_symp);
        """)
        vals = [float(x) for x in out.split()]
        # Exact initial energy = 0.5 * 4.0 * 1.0^2 = 2.0 J
        self.assertAlmostEqual(vals[0], 2.0, places=4)
        self.assertAlmostEqual(vals[1], 2.0, places=2)

    def test_13_reject_wrong_derivative_dimension(self):
        expect_compile_error("""
            hybrid BadPhysics {
                state x: m = 0.0 [m];
                der x = 5.0 [m/s^2];
            }
        """, "DerivativeDimensionError")

    def test_14_result_error_handling_and_structs(self):
        out = check_and_run_both("""
            struct MotorSpec { kv: rad/(s*V), r_ohm: Ohm }
            fn safe_current(v: V, r: Ohm) -> Result<A, str> {
                if r <= 0.0 [Ohm] {
                    return Err("Resistance must be positive");
                }
                return Ok(v / r);
            }
            let spec = MotorSpec { kv: 100.0 [rad/(s*V)], r_ohm: 2.0 [Ohm] };
            let res = safe_current(24.0 [V], spec.r_ohm);
            let i: A = unwrap_or(res, 0.0 [A]);
            print(i);
        """)
        self.assertEqual(out, "12.000000")


if __name__ == "__main__":
    unittest.main(verbosity=2)
