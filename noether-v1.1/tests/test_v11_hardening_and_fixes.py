#!/usr/bin/env python3
"""Noether v1.1 Hardening & External-Audit Regression Suite (8 tests).

Directly tests every bug & friction point reported by external stress testing:
1. Division / modulo by zero produces clean DivisionByZeroError (interpreter & C99), never raw traceback.
2. Dynamic out-of-bounds array/list index produces clean IndexBoundsError (interpreter & C99), never raw IndexError or UB.
3. Importing BOTH `physics` and `std::mechanics` works via module-qualified calls (`physics::kinetic_energy` & `std::mechanics::kinetic_energy`).
4. Ambiguous unqualified call across colliding modules raises clean AmbiguousCallError.
5. Duplicate function definition in same module raises clean DuplicateDefinitionError.
6. `let` derived constants inside `hybrid` blocks (inferred and typed) work in interp, C99, and SymPy Jacobian.
7. Full DC Servo electromechanical plant (`v11_dc_servo_plant.nth`) passes verify + bit-exact interp/C99 parity.
8. Freestanding embedded HIL C99 with checked helpers compiles cleanly under `-ffreestanding -Wall -Wextra -Werror`.
"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from noether.modules import load_program_with_imports
from noether.typechecker import TypeChecker
from noether.diagnostics import NoetherError
from noether.ir import lower_to_nir
from noether.interpreter import Interpreter
from noether.codegen_c import CCodeGen, generate_embedded_hil


def compile_and_run_file(src: str):
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        nth_p = os.path.join(td, "m.nth")
        with open(nth_p, "w") as f:
            f.write(src)
        prog, _ = load_program_with_imports(nth_p)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)

        interp_err = None
        out_py = None
        try:
            out_py = "\n".join(Interpreter(nir).run()).strip()
        except NoetherError as e:
            interp_err = e

        c_code = CCodeGen(nir).generate()
        c_p = os.path.join(td, "m.c")
        exe = os.path.join(td, "m")
        with open(c_p, "w") as f:
            f.write(c_code)
        subprocess.run(["gcc", "-std=c99", "-O2", c_p, "-lm", "-o", exe], check=True)
        res = subprocess.run([exe], capture_output=True, text=True)
        return out_py, interp_err, res.returncode, res.stdout.strip(), res.stderr.strip(), tc


class TestNoetherV11Hardening(unittest.TestCase):
    def test_01_division_by_zero_clean_diagnostic_in_interp_and_c99(self):
        for src in [
            "let z: s = 0.0 [s]; let v = 10.0 [m] / z; print(v);",
            "let d: i64 = 0; let q = 42 / d; print(q);",
            "let d: i64 = 0; let r = 42 % d; print(r);",
        ]:
            _, ierr, rc, _, stderr, _ = compile_and_run_file(src)
            self.assertIsNotNone(ierr, "Interpreter must raise NoetherError, not raw traceback")
            self.assertEqual(ierr.category, "DivisionByZeroError")
            self.assertNotEqual(rc, 0, "C99 binary must exit non-zero on division by zero")
            self.assertIn("DivisionByZeroError", stderr)

    def test_02_dynamic_oob_index_clean_diagnostic_in_interp_and_c99(self):
        for idx_expr in ["5", "-1"]:
            src = f"""
                let arr: [m; 3] = [1.0 [m], 2.0 [m], 3.0 [m]];
                let mut i: i64 = {idx_expr};
                print(arr[i]);
            """
            _, ierr, rc, _, stderr, _ = compile_and_run_file(src)
            self.assertIsNotNone(ierr, "Interpreter must raise NoetherError, not Python IndexError")
            self.assertEqual(ierr.category, "IndexBoundsError")
            self.assertNotEqual(rc, 0, "C99 binary must exit non-zero on runtime OOB index")
            self.assertIn("IndexBoundsError", stderr)

    def test_03_dual_import_physics_and_std_mechanics_qualified_calls_work(self):
        src = """
            import physics;
            import std::mechanics;
            let k1: J = physics::kinetic_energy(2.0 [kg], 3.0 [m/s]);
            let k2: J = std::mechanics::kinetic_energy(2.0 [kg], 3.0 [m/s]);
            print(k1, k2);
        """
        out_py, ierr, rc, out_c, stderr, _ = compile_and_run_file(src)
        self.assertIsNone(ierr)
        self.assertEqual(rc, 0, stderr)
        self.assertEqual(out_py, "9.000000 9.000000")
        self.assertEqual(out_c, "9.000000 9.000000")

    def test_04_ambiguous_unqualified_call_raises_AmbiguousCallError(self):
        src = """
            import physics;
            import std::mechanics;
            let k: J = kinetic_energy(2.0 [kg], 3.0 [m/s]);
        """
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            p = os.path.join(td, "amb.nth")
            with open(p, "w") as f:
                f.write(src)
            prog, _ = load_program_with_imports(p)
            tc = TypeChecker()
            with self.assertRaises(NoetherError) as ctx:
                tc.check_program(prog)
            self.assertEqual(ctx.exception.category, "AmbiguousCallError")

    def test_05_duplicate_local_function_raises_DuplicateDefinitionError(self):
        src = """
            fn f(x: m) -> m { return x; }
            fn f(y: m) -> m { return y; }
        """
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            p = os.path.join(td, "dup.nth")
            with open(p, "w") as f:
                f.write(src)
            prog, _ = load_program_with_imports(p)
            tc = TypeChecker()
            with self.assertRaises(NoetherError) as ctx:
                tc.check_program(prog)
            self.assertEqual(ctx.exception.category, "DuplicateDefinitionError")

    def test_06_let_derived_constants_inside_hybrid_inferred_and_typed(self):
        src = """
            hybrid DerivedRC {
                param R1: Ohm = 40.0 [Ohm];
                param R2: Ohm = 60.0 [Ohm];
                param C: F = 0.001 [F];
                let R_tot = R1 + R2;
                let tau: s = R_tot * C;
                state vc: V = 10.0 [V];
                der vc = -vc / tau;
                energy = 0.5 * C * vc * vc;
            }
            let e = simulate(DerivedRC, 0.1 [s], 0.001 [s], "radau");
            print(e);
        """
        out_py, ierr, rc, out_c, stderr, tc = compile_and_run_file(src)
        self.assertIsNone(ierr)
        self.assertEqual(rc, 0, stderr)
        self.assertEqual(out_py, out_c)
        self.assertIn("DerivedRC", tc.jacobians)
        # Exact: vc(0.1) = 10 * exp(-1) => E = 0.5 * 0.001 * 100 * exp(-2) = 0.05 * exp(-2) = 0.00676676
        self.assertAlmostEqual(float(out_c), 0.006767, places=5)

    def test_07_dc_servo_plant_example_end_to_end_native_and_interp_parity(self):
        ex_path = os.path.join(ROOT, "examples", "v11_dc_servo_plant.nth")
        r_ver = subprocess.run([os.path.join(ROOT, "bin", "noether"), "verify", ex_path], capture_output=True, text=True, check=True)
        self.assertIn("analytical Jacobian", r_ver.stdout)
        r_py = subprocess.run([os.path.join(ROOT, "bin", "noether"), "run", ex_path], capture_output=True, text=True, check=True)
        r_c = subprocess.run([os.path.join(ROOT, "bin", "noether"), "run", "--native", ex_path], capture_output=True, text=True, check=True)
        self.assertEqual(r_py.stdout.strip(), r_c.stdout.strip())
        self.assertIn("DC Servo final stored energy (J):", r_c.stdout)

    def test_08_embedded_freestanding_still_compiles_with_Werror_ffreestanding(self):
        ex_path = os.path.join(ROOT, "examples", "v11_dc_servo_plant.nth")
        prog, _ = load_program_with_imports(ex_path)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)
        c_src = generate_embedded_hil(nir)
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            c_p = os.path.join(td, "dc_servo_hil.c")
            o_p = os.path.join(td, "dc_servo_hil.o")
            with open(c_p, "w") as f:
                f.write(c_src)
            subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-c", c_p, "-o", o_p], check=True)
            self.assertGreater(os.path.getsize(o_p), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
