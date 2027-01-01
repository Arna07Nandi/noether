#!/usr/bin/env python3
"""Noether v1.0 Automated Test Suite (5 tests).

Covers:
1. SymPy CSE reduces analytical Jacobian expression size and executes identically in C99 & interpreter.
2. Standard library imports `std::mechanics` and `std::circuits` compile and run natively.
3. Standard library parametric dimensional generics `std::control` monomorphize cleanly.
4. Standard library enforces dimensional type safety (rejects wrong unit to `kinetic_energy`).
5. Unified CLI `noether version` and `noether verify` subcommands work end-to-end.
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
from noether.codegen_c import CCodeGen


def run_file_both(src: str):
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        nth_path = os.path.join(td, "main.nth")
        with open(nth_path, "w") as f:
            f.write(src)
        prog, _ = load_program_with_imports(nth_path)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)

        interp = Interpreter(nir)
        out_py = "\n".join(interp.run()).strip()

        c_code = CCodeGen(nir).generate()
        c_path = os.path.join(td, "main.c")
        exe = os.path.join(td, "main")
        with open(c_path, "w") as f:
            f.write(c_code)
        subprocess.run(["gcc", "-std=c99", "-O2", c_path, "-lm", "-o", exe], check=True)
        out_c = subprocess.run([exe], capture_output=True, text=True, check=True).stdout.strip()

    assert out_py == out_c, f"Interpreter vs C99 mismatch:\nPY: {out_py}\nC99: {out_c}"
    return out_c, tc, c_code


class TestNoetherV10(unittest.TestCase):
    def test_01_sympy_cse_reduces_jacobian_code_size_and_matches_exact(self):
        src = """
            hybrid PendCSE {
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
            let e = simulate(PendCSE, 2.0 [s], 0.01 [s], "radau");
            print(e);
        """
        out, tc, c_code = run_file_both(src)
        j = tc.jacobians["PendCSE"]
        self.assertGreater(len(j.cse_defs_c), 0)
        self.assertLess(j.cse_c_chars, j.raw_c_chars)
        self.assertIn("double _jc0 =", c_code)
        self.assertAlmostEqual(float(out), 9.81, places=1)

    def test_02_stdlib_mechanics_and_circuits_import_and_execute(self):
        src = """
            import std::mechanics;
            import std::circuits;
            let ke: J = kinetic_energy(2.0 [kg], 3.0 [m/s]);
            let pe: J = gravitational_potential(2.0 [kg], 9.81 [m/s^2], 1.0 [m]);
            let ec: J = capacitor_energy(0.01 [F], 10.0 [V]);
            let p: W = resistor_power(10.0 [V], 5.0 [Ohm]);
            print(ke, pe, ec, p);
        """
        out, _, _ = run_file_both(src)
        self.assertEqual(out, "9.000000 19.620000 0.500000 20.000000")

    def test_03_stdlib_control_dimensional_generics_import_and_monomorphize(self):
        src = """
            import std::control;
            let x1: m = euler_step(1.0 [m], 2.5 [m/s], 0.4 [s]);
            let v1: m/s = euler_step(0.0 [m/s], 9.81 [m/s^2], 1.0 [s]);
            let err: V = tracking_error(5.0 [V], 3.2 [V]);
            print(x1, v1, err);
        """
        out, _, _ = run_file_both(src)
        self.assertEqual(out, "2.000000 9.810000 1.800000")

    def test_04_stdlib_rejects_wrong_unit_passed_to_mechanics_fn(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            p = os.path.join(td, "bad.nth")
            with open(p, "w") as f:
                f.write("import std::mechanics;\nlet bad = kinetic_energy(2.0 [m], 3.0 [m/s]);\n")
            prog, _ = load_program_with_imports(p)
            tc = TypeChecker()
            with self.assertRaises(NoetherError) as ctx:
                tc.check_program(prog)
            self.assertIn(ctx.exception.category, ("DimensionMismatchError", "TypeError"))

    def test_05_cli_version_and_verify_subcommands(self):
        r_ver = subprocess.run([os.path.join(ROOT, "bin", "noether"), "version"], capture_output=True, text=True, check=True)
        self.assertIn("Noether v1.0.0", r_ver.stdout)
        r_chk = subprocess.run(
            [os.path.join(ROOT, "bin", "noether"), "verify", os.path.join(ROOT, "examples", "v10_stdlib_and_cse_flagship.nth")],
            capture_output=True, text=True, check=True
        )
        self.assertIn("Noether v1.0 Verification Boundary Certificate", r_chk.stdout)
        self.assertIn("CSE temps", r_chk.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
