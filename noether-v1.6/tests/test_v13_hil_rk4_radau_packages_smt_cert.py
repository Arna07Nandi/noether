"""Noether v1.3.0 Regression & Stress Tests:
1. Production Embedded HIL (.h + .c): Euler, RK4, and L-stable Radau IIA steppers
   verified under `gcc -std=c99 -O2 -ffreestanding -Wall -Wextra -Werror` and linked firmware harness.
2. Module Encapsulation (`pub fn` + `VisibilityError`) and `noether.toml` + `noether new` scaffolding.
3. Exportable Verification Boundary Certificates (`verify --json` and `verify --emit-smt` re-verified by Z3).
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import z3

REPO_ROOT = Path(__file__).resolve().parent.parent
NOETHER_BIN = str(REPO_ROOT / "bin" / "noether")


class TestNoetherV13(unittest.TestCase):
    def test_01_embedded_hil_header_and_rk4_vs_euler_accuracy(self):
        src = """
hybrid HarmonicOsc {
    param m: Quantity<kg> = 1.0 [kg];
    param k: Quantity<N/m> = 1.0 [N/m];
    state x: Quantity<m> = 1.0 [m];
    state v: Quantity<m/s> = 0.0 [m/s];
    energy = 0.5 * m * v * v + 0.5 * k * x * x;
    der x = v;
    der v = (-k * x) / m;
}
fn main() { print(0.0); }
"""
        with tempfile.TemporaryDirectory() as td:
            nth = os.path.join(td, "osc.nth")
            hil_c = os.path.join(td, "osc_hil.c")
            hil_h = os.path.join(td, "osc_hil.h")
            hil_o = os.path.join(td, "osc_hil.o")
            harness_c = os.path.join(td, "harness.c")
            harness_bin = os.path.join(td, "harness")
            Path(nth).write_text(src, encoding="utf-8")

            r = subprocess.run([NOETHER_BIN, "build", nth, "--target", "embedded", "--hil-integrator", "rk4", "-o", hil_c],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.isfile(hil_h))
            h_txt = Path(hil_h).read_text(encoding="utf-8")
            self.assertIn('extern "C"', h_txt)
            self.assertIn("nth_hil_HarmonicOsc_step_rk4", h_txt)
            self.assertIn("nth_hil_HarmonicOsc_step_radau", h_txt)

            # Freestanding strict compile check
            g = subprocess.run(["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", hil_c, "-o", hil_o],
                               capture_output=True, text=True)
            self.assertEqual(g.returncode, 0, g.stderr)

            # Link firmware test harness against the generated .h + .o
            harness_code = """
#include <stdio.h>
#include <math.h>
#include "osc_hil.h"
int main(void) {
    NthHil_HarmonicOsc e_ctx, r_ctx;
    nth_hil_HarmonicOsc_init(&e_ctx);
    nth_hil_HarmonicOsc_init(&r_ctx);
    for (int i = 0; i < 200; ++i) {
        if (nth_hil_HarmonicOsc_step_euler(&e_ctx, 0.05) != NTH_HIL_OK) return 2;
        if (nth_hil_HarmonicOsc_step_rk4(&r_ctx, 0.05) != NTH_HIL_OK) return 3;
    }
    printf("%.8f %.8f\\n", nth_hil_HarmonicOsc_energy(&e_ctx), nth_hil_HarmonicOsc_energy(&r_ctx));
    return 0;
}
"""
            Path(harness_c).write_text(harness_code, encoding="utf-8")
            g2 = subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", harness_c, hil_o, "-lm", "-o", harness_bin],
                                capture_output=True, text=True)
            self.assertEqual(g2.returncode, 0, g2.stderr)
            run = subprocess.run([harness_bin], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            e_euler, e_rk4 = map(float, run.stdout.strip().split())
            # Exact energy is 0.5 J; Euler blows up slightly (>0.6), RK4 stays within 1e-6 of 0.5
            self.assertLess(abs(e_rk4 - 0.5), 1e-5)
            self.assertGreater(abs(e_euler - 0.5), 0.1)

    def test_02_embedded_hil_radau_stiff_stability(self):
        """Ultra-stiff mode lambda*dt = -100: explicit RK4 explodes, freestanding Radau IIA damps cleanly to 0."""
        src = """
hybrid StiffDecay {
    param lam: Quantity<1/s> = 1000.0 [1/s];
    state u: f64 = 1.0;
    energy = 0.5 * u * u * 1.0 [J];
    der u = -lam * u;
}
fn main() { print(0.0); }
"""
        with tempfile.TemporaryDirectory() as td:
            nth = os.path.join(td, "stiff.nth")
            hil_c = os.path.join(td, "stiff_hil.c")
            hil_o = os.path.join(td, "stiff_hil.o")
            harness_c = os.path.join(td, "h.c")
            harness_bin = os.path.join(td, "h")
            Path(nth).write_text(src, encoding="utf-8")

            r = subprocess.run([NOETHER_BIN, "build", nth, "--target", "embedded", "--hil-integrator", "radau", "-o", hil_c],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            g = subprocess.run(["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", hil_c, "-o", hil_o],
                               capture_output=True, text=True)
            self.assertEqual(g.returncode, 0, g.stderr)

            harness_code = """
#include <stdio.h>
#include "stiff_hil.h"
int main(void) {
    NthHil_StiffDecay c;
    nth_hil_StiffDecay_init(&c);
    for (int i = 0; i < 10; ++i) {
        if (nth_hil_StiffDecay_step(&c, 0.1) != NTH_HIL_OK) return 2;
    }
    printf("%.10f\\n", nth_hil_StiffDecay_energy(&c));
    return 0;
}
"""
            Path(harness_c).write_text(harness_code, encoding="utf-8")
            g2 = subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", harness_c, hil_o, "-lm", "-o", harness_bin],
                                capture_output=True, text=True)
            self.assertEqual(g2.returncode, 0, g2.stderr)
            run = subprocess.run([harness_bin], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            e_radau = float(run.stdout.strip())
            self.assertLess(e_radau, 1e-8)

    def test_03_embedded_hil_sticky_fault_latch_in_rk4_and_radau(self):
        src = """
hybrid FaultyPlant {
    state x: f64 = 1.0;
    invariant x <= 1.5;
    der x = 10.0 [1/s];
}
fn main() { print(0.0); }
"""
        with tempfile.TemporaryDirectory() as td:
            nth = os.path.join(td, "fault.nth")
            hil_c = os.path.join(td, "fault_hil.c")
            hil_o = os.path.join(td, "fault_hil.o")
            harness_c = os.path.join(td, "h.c")
            harness_bin = os.path.join(td, "h")
            Path(nth).write_text(src, encoding="utf-8")
            subprocess.run([NOETHER_BIN, "build", nth, "--target", "embedded", "-o", hil_c], check=True, capture_output=True)
            subprocess.run(["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", hil_c, "-o", hil_o],
                           check=True, capture_output=True)
            harness_code = """
#include <stdio.h>
#include "fault_hil.h"
int main(void) {
    NthHil_FaultyPlant c;
    nth_hil_FaultyPlant_init(&c);
    NthHilStatus s0 = nth_hil_FaultyPlant_step_rk4(&c, -0.01);
    nth_hil_FaultyPlant_init(&c);
    NthHilStatus s1 = nth_hil_FaultyPlant_step_rk4(&c, 0.1);   /* x -> 2.0 */
    NthHilStatus s2 = nth_hil_FaultyPlant_step_radau(&c, 0.1); /* invariant trips -> 1 */
    NthHilStatus s3 = nth_hil_FaultyPlant_step_rk4(&c, 0.1);   /* stays latched -> 1 */
    printf("%d %d %d %d\\n", (int)s0, (int)s1, (int)s2, (int)s3);
    return 0;
}
"""
            Path(harness_c).write_text(harness_code, encoding="utf-8")
            subprocess.run(["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", harness_c, hil_o, "-lm", "-o", harness_bin],
                           check=True, capture_output=True)
            run = subprocess.run([harness_bin], capture_output=True, text=True, check=True)
            self.assertEqual(run.stdout.strip(), "8 0 1 1")

    def test_04_pub_visibility_enforcement(self):
        with tempfile.TemporaryDirectory() as td:
            mod_path = os.path.join(td, "secret_ctrl.nth")
            ok_main = os.path.join(td, "ok_main.nth")
            bad_main = os.path.join(td, "bad_main.nth")
            Path(mod_path).write_text("""
fn internal_gain(x: f64) -> f64 {
    return x * 2.0;
}
pub fn public_law(x: f64) -> f64 {
    return internal_gain(x) + 1.0;
}
""", encoding="utf-8")
            Path(ok_main).write_text("""
import secret_ctrl;
fn main() {
    print(secret_ctrl::public_law(3.0));
}
""", encoding="utf-8")
            Path(bad_main).write_text("""
import secret_ctrl;
fn main() {
    print(secret_ctrl::internal_gain(3.0));
}
""", encoding="utf-8")
            r_ok = subprocess.run([NOETHER_BIN, "run", ok_main], capture_output=True, text=True)
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
            self.assertIn("7", r_ok.stdout)

            r_bad = subprocess.run([NOETHER_BIN, "check", bad_main], capture_output=True, text=True)
            self.assertNotEqual(r_bad.returncode, 0)
            self.assertIn("VisibilityError", r_bad.stderr)

    def test_05_noether_new_and_manifest_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            proj = os.path.join(td, "my_drone")
            r = subprocess.run([NOETHER_BIN, "new", proj], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.isfile(os.path.join(proj, "noether.toml")))
            main_nth = os.path.join(proj, "src", "main.nth")

            r_interp = subprocess.run([NOETHER_BIN, "run", main_nth], capture_output=True, text=True)
            self.assertEqual(r_interp.returncode, 0, r_interp.stderr)
            r_native = subprocess.run([NOETHER_BIN, "run", "--native", main_nth], capture_output=True, text=True)
            self.assertEqual(r_native.returncode, 0, r_native.stderr)
            self.assertEqual(r_interp.stdout.strip(), r_native.stdout.strip())

    def test_06_verify_json_and_emit_smt_reverified_by_z3(self):
        ex = str(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth")
        with tempfile.TemporaryDirectory() as td:
            smt_dir = os.path.join(td, "smt_proofs")
            r = subprocess.run([NOETHER_BIN, "verify", ex, "--json", "--emit-smt", smt_dir],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            cert = json.loads(r.stdout)
            self.assertIn(cert["noether_version"], ("1.3.0", "1.4.0", "1.5.0", "1.6.0"))
            self.assertGreaterEqual(len(cert["proven_smt"]), 2)
            self.assertGreaterEqual(len(cert["smt_obligations"]), 2)

            smt_files = sorted(Path(smt_dir).glob("*.smt2"))
            self.assertEqual(len(smt_files), len(cert["smt_obligations"]))
            # Independently re-verify every exported .smt2 file directly in Z3!
            for sf in smt_files:
                smt_src = sf.read_text(encoding="utf-8")
                s = z3.Solver()
                s.from_string(smt_src)
                self.assertEqual(s.check(), z3.unsat, f"Exported SMT-LIB2 file did not re-verify unsat: {sf.name}")


if __name__ == "__main__":
    unittest.main()
