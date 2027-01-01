"""Noether v1.2 Hardening, Differential Fuzzing, UBSan, -Werror & Embedded HIL Fault Tests."""
from __future__ import annotations
import glob
import os
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from noether.codegen_c import CCodeGen, compile_nir_to_binary, generate_embedded_hil
from noether.diagnostics import NoetherError
from noether.interpreter import Interpreter
from noether.ir import lower_to_nir
from noether.modules import load_program_with_imports
from noether.parser import parse_source
from noether.typechecker import TypeChecker

CLI = os.path.join(ROOT, "bin", "noether")


def _run_both(src: str):
    prog = parse_source(src, "<test>")
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)
    interp_out = "\n".join(Interpreter(nir).run(capture_output=True))
    with tempfile.TemporaryDirectory() as td:
        c_p = os.path.join(td, "t.c")
        b_p = os.path.join(td, "t_bin")
        compile_nir_to_binary(nir, c_p, b_p)
        res = subprocess.run([b_p], capture_output=True, text=True, timeout=10)
        assert res.returncode == 0, f"Native failed: {res.stderr}"
        native_out = res.stdout.strip()
    return interp_out.strip(), native_out


def _run_cli(args, src_text=None, timeout=10):
    with tempfile.TemporaryDirectory() as td:
        if src_text is not None:
            p = os.path.join(td, "prog.nth")
            with open(p, "w", encoding="utf-8") as f:
                f.write(src_text)
            full_args = [CLI] + args + [p]
        else:
            full_args = [CLI] + args
        return subprocess.run(full_args, capture_output=True, text=True, timeout=timeout)


class TestNoetherV12Hardening(unittest.TestCase):
    def test_01_integer_div_mod_truncation_parity_and_random_fuzz(self):
        rng = random.Random(20261209)
        pairs = [(-7, 30), (50, -20), (-50, 20), (-50, -20), (7, 3), (-7, 3), (7, -3), (-7, -3)]
        for _ in range(30):
            a = rng.randint(-1000, 1000)
            b = rng.choice([x for x in range(-100, 101) if x != 0])
            pairs.append((a, b))
        lines = ["fn main() {"]
        for idx, (a, b) in enumerate(pairs):
            lines.append(f"    let a{idx}: i64 = {a};")
            lines.append(f"    let b{idx}: i64 = {b};")
            lines.append(f"    print(a{idx} / b{idx}, a{idx} % b{idx});")
        lines.append("}")
        interp_out, native_out = _run_both("\n".join(lines))
        self.assertEqual(interp_out, native_out)
        first_lines = interp_out.splitlines()
        self.assertEqual(first_lines[0], "0 -7")
        self.assertEqual(first_lines[1], "-2 10")
        self.assertEqual(first_lines[2], "-2 -10")
        self.assertEqual(first_lines[3], "2 -10")

    def test_02_i64_signed_overflow_parity_and_ubsan_clean(self):
        cases = [
            "fn main() { let a: i64 = 9223372036854775807; let b: i64 = 1; print(a + b); }",
            "fn main() { let a: i64 = -9223372036854775808; let b: i64 = 1; print(a - b); }",
            "fn main() { let a: i64 = -9223372036854775808; print(-a); }",
            "fn main() { let a: i64 = 3037000500; print(a * a); }",
            "fn main() { let a: i64 = -9223372036854775808; let b: i64 = -1; print(a / b); }",
            "fn main() { let a: i64 = -9223372036854775808; let b: i64 = -1; print(a % b); }",
        ]
        for src in cases:
            r_int = _run_cli(["run"], src)
            self.assertNotEqual(r_int.returncode, 0)
            self.assertIn("IntegerOverflowError", r_int.stderr)
            self.assertNotIn("Traceback", r_int.stderr)

            # Compile with UBSan (-fsanitize=undefined -fno-sanitize-recover=all)
            prog = parse_source(src, "<ubsan>")
            tc = TypeChecker(); tc.check_program(prog)
            nir = lower_to_nir(prog, tc)
            c_src = CCodeGen(nir).generate()
            with tempfile.TemporaryDirectory() as td:
                cp = os.path.join(td, "u.c")
                bp = os.path.join(td, "u_bin")
                with open(cp, "w", encoding="utf-8") as _f: _f.write(c_src)
                cc_res = subprocess.run(
                    ["gcc", "-std=c99", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", cp, "-o", bp, "-lm"],
                    capture_output=True, text=True,
                )
                if cc_res.returncode == 0:
                    run_res = subprocess.run([bp], capture_output=True, text=True, timeout=10)
                    self.assertNotEqual(run_res.returncode, 0)
                    self.assertIn("IntegerOverflowError", run_res.stderr)
                    self.assertNotIn("runtime error:", run_res.stderr)
                else:
                    # Fallback if libubsan is absent on host
                    r_nat = _run_cli(["run", "--native"], src)
                    self.assertNotEqual(r_nat.returncode, 0)
                    self.assertIn("IntegerOverflowError", r_nat.stderr)

    def test_03_sqrt_negative_and_exp_overflow_no_traceback(self):
        for src in [
            "fn main() { let x = -4.0; print(sqrt(x)); }",
            "fn main() { let x = 1000.0; print(exp(x)); }",
        ]:
            for flags in [["run"], ["run", "--native"]]:
                r = _run_cli(flags, src)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("MathDomainError", r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_04_deep_expressions_500_term_sum_and_nested_parens(self):
        # 500-term sum succeeds cleanly in both interpreter and native
        sum_expr = " + ".join(["1"] * 500)
        src_sum = f"fn main() {{ let s: i64 = {sum_expr}; print(s); }}"
        io, no = _run_both(src_sum)
        self.assertEqual(io, "500")
        self.assertEqual(no, "500")

        # 300 nested parens fails with clean SyntaxError (zero RecursionError traceback)
        nested = "(" * 300 + "1" + ")" * 300
        src_nest = f"fn main() {{ let x: i64 = {nested}; print(x); }}"
        r = _run_cli(["check"], src_nest)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SyntaxError", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("RecursionError", r.stderr)

    def test_05_unbounded_recursion_traps_in_interp_and_native(self):
        src = """
        fn boom(n: i64) -> i64 {
            return boom(n + 1);
        }
        fn main() {
            print(boom(0));
        }
        """
        for flags in [["run"], ["run", "--native"]]:
            r = _run_cli(flags, src, timeout=8)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("StackOverflowError", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_06_simulate_dt_zero_negative_and_duration_negative(self):
        base = """
        hybrid H {
            state x: Quantity<m> = 1.0 [m];
            der x = 0.0 [m/s];
            energy = 0.5 * 1.0 [kg] * 0.0 [m/s] * 0.0 [m/s];
        }
        """
        # Static constant rejections
        for call in [
            "simulate(H, 1.0 [s], 0.0 [s], \"rk4\")",
            "simulate(H, 1.0 [s], -0.01 [s], \"rk4\")",
            "simulate(H, -1.0 [s], 0.01 [s], \"rk4\")",
        ]:
            r = _run_cli(["check"], base + f"fn main() {{ print({call}); }}")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("SimulationConfigError", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

        # Runtime variable rejections (both interp & native)
        rt_src = base + """
        fn main() {
            let dt = 0.0 [s];
            print(simulate(H, 1.0 [s], dt, "rk4"));
        }
        """
        for flags in [["run"], ["run", "--native"]]:
            r = _run_cli(flags, rt_src)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("SimulationConfigError", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_07_float_literal_overflow_1e309_rejected(self):
        src = "fn main() { let a = 1.0e309; print(a); }"
        r = _run_cli(["check"], src)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FloatOverflowError", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_08_embedded_hil_fault_latch_div_zero_and_oob(self):
        src = """
        hybrid FaultyPlant {
            param k: Quantity<1/s> = 1.0 [1/s];
            state x: Quantity<m> = 1.0 [m];
            input denom: Quantity<1> = 0.0;
            der x = -k * x / denom;
            energy = 0.5 * 1.0 [kg/s^2] * x * x;
        }
        fn main() { print(0.0); }
        """
        prog = parse_source(src, "<hil_fault>")
        tc = TypeChecker(); tc.check_program(prog)
        nir = lower_to_nir(prog, tc)
        hil_c = generate_embedded_hil(nir)
        harness = hil_c + """
        #include <stdio.h>
        int main(void) {
            NthHil_FaultyPlant st;
            nth_hil_FaultyPlant_init(&st);
            NthHilStatus s1 = nth_hil_FaultyPlant_step(&st, 0.01);
            NthHilStatus s2 = nth_hil_FaultyPlant_step(&st, 0.01);
            printf("%d %d %d\\n", (int)s1, (int)s2, (int)st.fault_code);
            return 0;
        }
        """
        with tempfile.TemporaryDirectory() as td:
            cp = os.path.join(td, "hil_test.c")
            bp = os.path.join(td, "hil_test")
            with open(cp, "w", encoding="utf-8") as _f: _f.write(harness)
            r_cc = subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", cp, "-o", bp, "-lm"], capture_output=True, text=True)
            self.assertEqual(r_cc.returncode, 0, r_cc.stderr)
            r_run = subprocess.run([bp], capture_output=True, text=True, timeout=5)
            self.assertEqual(r_run.returncode, 0)
            # NTH_HIL_DIV_ZERO_ERR == 3, latched on step 1 and stays latched on step 2
            self.assertEqual(r_run.stdout.strip(), "3 3 3")

    def test_09_all_22_examples_werror_native_noscalarize_and_embedded(self):
        ex_files = sorted(glob.glob(os.path.join(ROOT, "examples", "*.nth")))
        self.assertGreaterEqual(len(ex_files), 22)
        with tempfile.TemporaryDirectory() as td:
            for path in ex_files:
                name = os.path.basename(path)
                prog, _ = load_program_with_imports(path)
                tc = TypeChecker(); tc.check_program(prog)
                nir = lower_to_nir(prog, tc)
                for label, scal in [("native", True), ("noscal", False)]:
                    cp = os.path.join(td, f"{name}_{label}.c")
                    op = os.path.join(td, f"{name}_{label}.o")
                    with open(cp, "w", encoding="utf-8") as _f: _f.write(CCodeGen(nir, scalarize=scal).generate())
                    r = subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-c", cp, "-o", op], capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, f"{name} ({label}) failed -Werror:\n{r.stderr}")
                ecp = os.path.join(td, f"{name}_emb.c")
                eop = os.path.join(td, f"{name}_emb.o")
                with open(ecp, "w", encoding="utf-8") as _f: _f.write(generate_embedded_hil(nir))
                r2 = subprocess.run(["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", ecp, "-o", eop], capture_output=True, text=True)
                self.assertEqual(r2.returncode, 0, f"{name} (embedded) failed -Werror:\n{r2.stderr}")

    def test_10_all_22_examples_bit_exact_interp_vs_native_parity(self):
        ex_files = sorted(glob.glob(os.path.join(ROOT, "examples", "*.nth")))
        for path in ex_files:
            name = os.path.basename(path)
            r_i = subprocess.run([CLI, "run", path], capture_output=True, text=True, timeout=15)
            r_n = subprocess.run([CLI, "run", "--native", path], capture_output=True, text=True, timeout=15)
            self.assertEqual(r_i.returncode, 0, f"{name} interp failed: {r_i.stderr}")
            self.assertEqual(r_n.returncode, 0, f"{name} native failed: {r_n.stderr}")
            self.assertEqual(r_i.stdout, r_n.stdout, f"{name} parity mismatch")


if __name__ == "__main__":
    unittest.main()
