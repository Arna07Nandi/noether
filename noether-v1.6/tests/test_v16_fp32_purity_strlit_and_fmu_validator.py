"""Noether v1.6.0 Verification Suite:
1. True single-precision hard-float --fp32 symbol purity (`nm -u` confirms zero double libm refs).
2. Complete C99 string literal escaping (\\r, \\t, \\", \\\\, and C99 trigraphs ??=, ??/) with interpreter-vs-native parity.
3. Offline FMI 3.0.2 `.fmu` validator (`noether validate-fmu` static-by-default & `--exec` opt-in) +
   zip-slip, backslash-traversal, duplicate-entry, Unix symlink, XML DOCTYPE, and missing-`start` rejection.
4. Post-hardening ASan + UBSan FMI 3.0.2 lifecycle & multi-instance memory-safety check.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
NOETHER_BIN = str(REPO_ROOT / "bin" / "noether")


class TestNoetherV16(unittest.TestCase):
    def test_01_fp32_zero_double_libm_symbols(self):
        with tempfile.TemporaryDirectory() as td:
            for ex_name in ("v11_dc_servo_plant.nth", "v13_embedded_hil_stiff_plant.nth"):
                ex = str(REPO_ROOT / "examples" / ex_name)
                hil_c = os.path.join(td, Path(ex_name).stem + "_f32.c")
                hil_o = os.path.join(td, Path(ex_name).stem + "_f32.o")
                r = subprocess.run(
                    [NOETHER_BIN, "build", ex, "--target", "embedded", "--fp32", "--hil-integrator", "radau", "-o", hil_c],
                    capture_output=True, text=True,
                )
                self.assertEqual(r.returncode, 0, r.stderr)
                g = subprocess.run(
                    ["gcc", "-std=c99", "-O2", "-ffreestanding", "-Wall", "-Wextra", "-Werror", "-c", hil_c, "-o", hil_o],
                    capture_output=True, text=True,
                )
                self.assertEqual(g.returncode, 0, g.stderr)
                nm = subprocess.run(["nm", "-u", hil_o], capture_output=True, text=True, check=True)
                undef_syms = {line.strip().split()[-1] for line in nm.stdout.splitlines() if line.strip()}
                for forbidden in ("sqrt", "exp", "fabs", "sin", "cos", "tan", "log", "pow", "atan2", "floor", "ceil", "fmod"):
                    self.assertNotIn(forbidden, undef_syms, f"{ex_name} fp32 .o pulled double libm symbol '{forbidden}'")

    def test_02_complete_c99_strlit_escaping(self):
        src = 'fn main() {\n    print("col1\\tcol2\\r\\nquote:\\"ok\\"\\\\trigraph:??=??/end");\n}\n'
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "str_esc.nth"
            f.write_text(src, encoding="utf-8")
            r_interp = subprocess.run([NOETHER_BIN, "run", str(f)], capture_output=True, text=True)
            r_native = subprocess.run([NOETHER_BIN, "run", "--native", str(f)], capture_output=True, text=True)
            self.assertEqual(r_interp.returncode, 0, r_interp.stderr)
            self.assertEqual(r_native.returncode, 0, r_native.stderr)
            self.assertEqual(r_interp.stdout, r_native.stdout)
            self.assertIn("??=??/", r_native.stdout)

    def test_03_validate_fmu_cli_pass_and_tamper_rejection(self):
        ex = str(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth")
        with tempfile.TemporaryDirectory() as td:
            fmu_dir = Path(td) / "stiff_fmu"
            r = subprocess.run(
                [NOETHER_BIN, "build", ex, "--target", "fmu", "--hil-integrator", "radau", "-o", str(fmu_dir)],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            fmu_path = fmu_dir / "StiffThermalDamper.fmu"

            # Static-by-default mode does NOT execute native binary
            v_static = subprocess.run([NOETHER_BIN, "validate-fmu", str(fmu_path), "--json"], capture_output=True, text=True)
            self.assertEqual(v_static.returncode, 0, v_static.stderr)
            rep_static = json.loads(v_static.stdout)
            self.assertTrue(rep_static["valid"])
            self.assertFalse(rep_static["load_native"])
            self.assertFalse(rep_static["smoke_step_ok"])

            # Opt-in --exec mode validates 18 FMI 3.0.2 C API symbols + state machine + DoStep + Reset
            v = subprocess.run([NOETHER_BIN, "validate-fmu", str(fmu_path), "--exec", "--json"], capture_output=True, text=True)
            self.assertEqual(v.returncode, 0, v.stderr)
            rep = json.loads(v.stdout)
            self.assertTrue(rep["valid"])
            self.assertTrue(rep["load_native"])
            self.assertTrue(rep["smoke_step_ok"])
            self.assertEqual(rep["symbols_checked"], 18)

            # Tampered FMU with zip-slip entry MUST fail
            evil_fmu = Path(td) / "evil.fmu"
            with zipfile.ZipFile(evil_fmu, "w") as zf:
                zf.writestr("../escape.txt", "bad")
            v_evil = subprocess.run([NOETHER_BIN, "validate-fmu", str(evil_fmu)], capture_output=True, text=True)
            self.assertEqual(v_evil.returncode, 1)
            self.assertIn("Unsafe path", v_evil.stderr)

            # Tampered FMU with backslash traversal MUST fail
            bs_fmu = Path(td) / "bs.fmu"
            with zipfile.ZipFile(bs_fmu, "w") as zf:
                zf.writestr("..\\evil.txt", "bad")
            v_bs = subprocess.run([NOETHER_BIN, "validate-fmu", str(bs_fmu)], capture_output=True, text=True)
            self.assertEqual(v_bs.returncode, 1)
            self.assertIn("backslash", v_bs.stderr)

            # Tampered FMU with duplicate entries MUST fail
            dup_fmu = Path(td) / "dup.fmu"
            with zipfile.ZipFile(dup_fmu, "w") as zf:
                zf.writestr("modelDescription.xml", "<a/>")
                zf.writestr("modelDescription.xml", "<b/>")
            v_dup = subprocess.run([NOETHER_BIN, "validate-fmu", str(dup_fmu)], capture_output=True, text=True)
            self.assertEqual(v_dup.returncode, 1)
            self.assertIn("Duplicate", v_dup.stderr)

            # Tampered FMU with Unix symlink entry MUST fail
            sym_fmu = Path(td) / "sym.fmu"
            with zipfile.ZipFile(sym_fmu, "w") as zf:
                zi = zipfile.ZipInfo("link.so")
                zi.external_attr = (0o120777 << 16)
                zf.writestr(zi, "/etc/passwd")
            v_sym = subprocess.run([NOETHER_BIN, "validate-fmu", str(sym_fmu)], capture_output=True, text=True)
            self.assertEqual(v_sym.returncode, 1)
            self.assertIn("Symlink", v_sym.stderr)

            # Tampered FMU with XML DOCTYPE (billion-laughs defense) MUST fail
            dtd_fmu = Path(td) / "dtd.fmu"
            with zipfile.ZipFile(dtd_fmu, "w") as zf:
                zf.writestr("modelDescription.xml", '<!DOCTYPE x [<!ENTITY a "b">]><fmiModelDescription/>')
            v_dtd = subprocess.run([NOETHER_BIN, "validate-fmu", str(dtd_fmu)], capture_output=True, text=True)
            self.assertEqual(v_dtd.returncode, 1)
            self.assertIn("DOCTYPE", v_dtd.stderr)

            # Tampered FMU missing `start` attribute on parameter MUST fail
            bad_xml_fmu = Path(td) / "bad_xml.fmu"
            with zipfile.ZipFile(bad_xml_fmu, "w") as zf:
                zf.writestr(
                    "modelDescription.xml",
                    '<?xml version="1.0"?><fmiModelDescription fmiVersion="3.0" modelName="X" instantiationToken="t">'
                    '<CoSimulation modelIdentifier="X"/><ModelVariables>'
                    '<Float64 name="time" valueReference="0" causality="independent" variability="continuous"/>'
                    '<Float64 name="p" valueReference="1" causality="parameter" variability="fixed"/>'
                    '</ModelVariables><ModelStructure/></fmiModelDescription>',
                )
            v_bad = subprocess.run([NOETHER_BIN, "validate-fmu", str(bad_xml_fmu)], capture_output=True, text=True)
            self.assertEqual(v_bad.returncode, 1)
            self.assertIn("start", v_bad.stderr)

    def test_04_asan_ubsan_fmi302_hardened_lifecycle(self):
        ex = str(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth")
        with tempfile.TemporaryDirectory() as td:
            fmu_dir = Path(td) / "stiff_fmu"
            subprocess.run(
                [NOETHER_BIN, "build", ex, "--target", "fmu", "--hil-integrator", "radau", "-o", str(fmu_dir)],
                check=True, capture_output=True, text=True,
            )
            drv = fmu_dir / "asan_v16.c"
            drv.write_text('''
#include <assert.h>
#include <math.h>
#include <string.h>
#include "fmi3_noether.h"
int main(void) {
    assert(strcmp(fmi3GetVersion(), "3.0.2") == 0);
    assert(fmi3InstantiateCoSimulation("bad", "{wrong-token}", NULL, false, false, false, false, NULL, 0, NULL, NULL, NULL) == NULL);
    fmi3Instance a = fmi3InstantiateCoSimulation("a", "{noether-v1.6.0-stiffthermaldamper}", NULL, false, false, false, false, NULL, 0, NULL, NULL, NULL);
    fmi3Instance b = fmi3InstantiateCoSimulation("b", "{noether-v1.6.0-stiffthermaldamper}", NULL, false, false, false, false, NULL, 0, NULL, NULL, NULL);
    assert(a && b);
    assert(fmi3SetDebugLogging(a, true, 0, NULL) == fmi3OK);
    assert(fmi3EnterConfigurationMode(a) == fmi3OK);
    assert(fmi3ExitConfigurationMode(a) == fmi3OK);
    assert(fmi3EnterInitializationMode(a, false, 0.0, 0.0, true, 0.5) == fmi3OK);
    assert(fmi3ExitInitializationMode(a) == fmi3OK);
    assert(fmi3EnterEventMode(a) == fmi3OK);
    fmi3Boolean d=false, t=false, n=false, v=false, ne=false; fmi3Float64 nt=0.0;
    assert(fmi3UpdateDiscreteStates(a, &d, &t, &n, &v, &ne, &nt) == fmi3OK);
    fmi3Boolean ev=false, term=false, early=false; fmi3Float64 last_t=0.0;
    assert(fmi3DoStep(a, 0.0, NAN, true, &ev, &term, &early, &last_t) == fmi3Error);
    assert(fmi3DoStep(a, 0.0, 0.02, true, &ev, &term, &early, &last_t) == fmi3OK);
    fmi3ValueReference vr32[1] = {0u}; fmi3Float32 out32[1] = {0.0f};
    assert(fmi3GetFloat32(a, vr32, 1, out32, 1) == fmi3OK);
    assert(out32[0] > 0.01f);
    assert(fmi3Terminate(a) == fmi3OK);
    fmi3FreeInstance(a);
    fmi3FreeInstance(b);
    return 0;
}
''', encoding="utf-8")
            bin_p = fmu_dir / "asan_v16"
            g = subprocess.run([
                "gcc", "-std=c99", "-O1", "-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                "-Wall", "-Wextra", "-Werror", "-I", str(fmu_dir / "sources"),
                str(drv), str(fmu_dir / "sources" / "fmi3_wrapper.c"),
                str(fmu_dir / "sources" / "v13_embedded_hil_stiff_plant_hil.c"),
                "-lm", "-o", str(bin_p),
            ], capture_output=True, text=True)
            self.assertEqual(g.returncode, 0, g.stderr)
            rr = subprocess.run([str(bin_p)], capture_output=True, text=True)
            self.assertEqual(rr.returncode, 0, rr.stderr)


if __name__ == "__main__":
    unittest.main()
