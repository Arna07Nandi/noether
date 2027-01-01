"""Noether v1.5.0 Audit-Fix, FMI 3.0.2 ABI & Independent-Review Hardening Suite."""
from __future__ import annotations
import ctypes
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
NOETHER_BIN = str(REPO_ROOT / "bin" / "noether")
sys.path.insert(0, str(REPO_ROOT / "src"))

from noether import __version__
from noether.lsp_server import NoetherLSP

REQUIRED_FMI3_SYMBOLS = (
    "fmi3GetVersion",
    "fmi3SetDebugLogging",
    "fmi3InstantiateCoSimulation",
    "fmi3EnterInitializationMode",
    "fmi3ExitInitializationMode",
    "fmi3EnterConfigurationMode",
    "fmi3ExitConfigurationMode",
    "fmi3EnterEventMode",
    "fmi3UpdateDiscreteStates",
    "fmi3DoStep",
    "fmi3GetFloat64",
    "fmi3SetFloat64",
    "fmi3GetFloat32",
    "fmi3SetFloat32",
    "fmi3GetInt32",
    "fmi3Reset",
    "fmi3Terminate",
    "fmi3FreeInstance",
)


class TestNoetherV15AuditFixes(unittest.TestCase):
    def test_01_fmi302_fmu_zip_abi_state_machine_and_isolation(self):
        ex = str(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth")
        with tempfile.TemporaryDirectory() as td:
            fmu_dir = os.path.join(td, "stiff_fmu")
            r = subprocess.run(
                [NOETHER_BIN, "build", ex, "--target", "fmu", "--hil-integrator", "radau", "-o", fmu_dir],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, r.stderr)

            fmu_zip = Path(fmu_dir) / "StiffThermalDamper.fmu"
            self.assertTrue(fmu_zip.is_file(), "Expected packaged .fmu ZIP archive")

            with zipfile.ZipFile(fmu_zip, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("modelDescription.xml", names)
                self.assertIn("sources/fmi3_noether.h", names)
                self.assertIn("sources/fmi3_wrapper.c", names)
                bin_entries = [n for n in names if n.startswith("binaries/") and n.endswith(".so")]
                self.assertEqual(len(bin_entries), 1, f"Expected compiled .so in binaries/, got {names}")
                extract_dir = Path(td) / "unpacked"
                zf.extractall(extract_dir)

            # H2: Mandatory `start` attributes on all parameters & inputs in modelDescription.xml
            root = ET.parse(extract_dir / "modelDescription.xml").getroot()
            self.assertEqual(root.attrib.get("fmiVersion"), "3.0")
            for mv in root.findall("./ModelVariables/*"):
                if mv.attrib.get("causality") in ("parameter", "input"):
                    self.assertIsNotNone(mv.attrib.get("start"), f"Missing start attribute on {mv.attrib.get('name')}")
            token = root.attrib["instantiationToken"].encode("utf-8")

            lib = ctypes.CDLL(str(extract_dir / bin_entries[0]))

            # H4: All mandatory FMI 3.0.2 C API symbols exported
            for sym in REQUIRED_FMI3_SYMBOLS:
                self.assertTrue(hasattr(lib, sym), f"Missing exported FMI 3.0.2 symbol: {sym}")

            lib.fmi3GetVersion.restype = ctypes.c_char_p
            self.assertEqual(lib.fmi3GetVersion(), b"3.0.2")

            lib.fmi3InstantiateCoSimulation.argtypes = [
                ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
                ctypes.c_bool, ctypes.c_bool, ctypes.c_bool, ctypes.c_bool,
                ctypes.POINTER(ctypes.c_uint32), ctypes.c_size_t,
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ]
            lib.fmi3InstantiateCoSimulation.restype = ctypes.c_void_p
            lib.fmi3EnterInitializationMode.argtypes = [
                ctypes.c_void_p, ctypes.c_bool, ctypes.c_double, ctypes.c_double, ctypes.c_bool, ctypes.c_double
            ]
            lib.fmi3EnterInitializationMode.restype = ctypes.c_int
            lib.fmi3ExitInitializationMode.argtypes = [ctypes.c_void_p]
            lib.fmi3ExitInitializationMode.restype = ctypes.c_int
            lib.fmi3DoStep.argtypes = [
                ctypes.c_void_p, ctypes.c_double, ctypes.c_double, ctypes.c_bool,
                ctypes.POINTER(ctypes.c_bool), ctypes.POINTER(ctypes.c_bool),
                ctypes.POINTER(ctypes.c_bool), ctypes.POINTER(ctypes.c_double),
            ]
            lib.fmi3DoStep.restype = ctypes.c_int
            lib.fmi3GetFloat64.argtypes = [
                ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
            ]
            lib.fmi3GetFloat64.restype = ctypes.c_int
            lib.fmi3SetFloat64.argtypes = [
                ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
            ]
            lib.fmi3SetFloat64.restype = ctypes.c_int
            lib.fmi3GetInt32.argtypes = [
                ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t,
            ]
            lib.fmi3GetInt32.restype = ctypes.c_int
            lib.fmi3Reset.argtypes = [ctypes.c_void_p]
            lib.fmi3Reset.restype = ctypes.c_int
            lib.fmi3Terminate.argtypes = [ctypes.c_void_p]
            lib.fmi3Terminate.restype = ctypes.c_int
            lib.fmi3FreeInstance.argtypes = [ctypes.c_void_p]

            # Bad token rejected
            self.assertFalse(lib.fmi3InstantiateCoSimulation(
                b"inst", b"{wrong-token}", None, False, False, False, False, None, 0, None, None, None
            ))

            instA = lib.fmi3InstantiateCoSimulation(
                b"instA", token, None, False, False, False, False, None, 0, None, None, None
            )
            instB = lib.fmi3InstantiateCoSimulation(
                b"instB", token, None, False, False, False, False, None, 0, None, None, None
            )
            self.assertTrue(instA and instB)

            ev = ctypes.c_bool(False)
            term = ctypes.c_bool(False)
            early = ctypes.c_bool(False)
            last_t = ctypes.c_double(0.0)

            # H3: DoStep before initialization MUST be rejected
            self.assertEqual(lib.fmi3DoStep(instA, 0.0, 0.02, True, ctypes.byref(ev), ctypes.byref(term), ctypes.byref(early), ctypes.byref(last_t)), 3)

            # M1: Atomic SetFloat64 — invalid VR in batch must NOT mutate VR=1
            bad_vrs = (ctypes.c_uint32 * 2)(1, 999)
            bad_vals = (ctypes.c_double * 2)(42.0, 1.0)
            self.assertEqual(lib.fmi3SetFloat64(instA, bad_vrs, 2, bad_vals, 2), 3)
            vr1 = (ctypes.c_uint32 * 1)(1)
            val1 = (ctypes.c_double * 1)(0.0)
            self.assertEqual(lib.fmi3GetFloat64(instA, vr1, 1, val1, 1), 0)
            self.assertAlmostEqual(val1[0], 1.0, places=6)

            # Initialize both instances
            for inst in (instA, instB):
                self.assertEqual(lib.fmi3EnterInitializationMode(inst, False, 0.0, 0.0, True, 0.5), 0)
                self.assertEqual(lib.fmi3ExitInitializationMode(inst), 0)

            # H3: Mutating fixed parameter (VR=1) during STEP_MODE must be rejected
            p_vals = (ctypes.c_double * 1)(99.0)
            self.assertEqual(lib.fmi3SetFloat64(instA, vr1, 1, p_vals, 1), 3)

            # M2: NaN dt must be rejected WITHOUT latching permanent fault_code
            self.assertEqual(lib.fmi3DoStep(instA, 0.0, math.nan, True, ctypes.byref(ev), ctypes.byref(term), ctypes.byref(early), ctypes.byref(last_t)), 3)
            fvr = (ctypes.c_uint32 * 1)(8)
            fval = (ctypes.c_int32 * 1)(-1)
            self.assertEqual(lib.fmi3GetInt32(instA, fvr, 1, fval, 1), 0)
            self.assertEqual(fval[0], 0)

            # Normal stepping on instA & H1 multi-instance isolation with instB
            for i in range(25):
                self.assertEqual(lib.fmi3DoStep(instA, i * 0.02, 0.02, True, ctypes.byref(ev), ctypes.byref(term), ctypes.byref(early), ctypes.byref(last_t)), 0)
            self.assertAlmostEqual(last_t.value, 0.5, places=4)

            # instB time must still be 0.0 (uncontaminated by instA)
            vr0 = (ctypes.c_uint32 * 1)(0)
            tB = (ctypes.c_double * 1)(-1.0)
            self.assertEqual(lib.fmi3GetFloat64(instB, vr0, 1, tB, 1), 0)
            self.assertAlmostEqual(tB[0], 0.0, places=6)

            # H3: Terminate rejects subsequent DoStep/Get/Set
            self.assertEqual(lib.fmi3Terminate(instA), 0)
            self.assertEqual(lib.fmi3GetFloat64(instA, vr0, 1, tB, 1), 3)
            self.assertEqual(lib.fmi3SetFloat64(instA, vr1, 1, p_vals, 1), 3)
            self.assertEqual(lib.fmi3DoStep(instA, 0.5, 0.02, True, ctypes.byref(ev), ctypes.byref(term), ctypes.byref(early), ctypes.byref(last_t)), 3)

            lib.fmi3FreeInstance(instA)
            lib.fmi3FreeInstance(instB)

    def test_02_invariant_violation_diagnostic_parity(self):
        src = """
hybrid BadInv {
    param k: Quantity<1/s> = 1.0 [1/s];
    state x: f64 = 1.0;
    energy = 0.5 * x * x * 1.0 [J];
    invariant x < 0.5;
    der x = -k * x;
}
fn main() {
    let e: f64 = simulate(BadInv, 0.5 [s], 0.1 [s], "rk4");
    print(e);
}
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "inv_parity.nth"
            f.write_text(src, encoding="utf-8")
            r_interp = subprocess.run([NOETHER_BIN, "run", str(f)], capture_output=True, text=True)
            r_native = subprocess.run([NOETHER_BIN, "run", "--native", str(f)], capture_output=True, text=True)
            self.assertEqual(r_interp.returncode, 1)
            self.assertEqual(r_native.returncode, 1)
            self.assertEqual(r_interp.stderr.strip(), r_native.stderr.strip())
            self.assertIn("error[InvariantViolation]: Hybrid 'BadInv' invariant violated at t=", r_native.stderr)

    def test_03_lsp_version_parity_and_malformed_input_hardening(self):
        lsp = NoetherLSP()
        init = lsp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["serverInfo"]["version"], __version__)

        diags = lsp.analyze("file:///bad.nth", "fn main() { let x: m = 1.0 [m] + 2.0 [s]; }")
        self.assertGreaterEqual(len(diags), 1)
        self.assertEqual(diags[0]["source"], f"noether-v{__version__}")

        # Hover version parity
        lsp.analyze("file:///ok.nth", "fn main() { let dist: m = 10.0 [m]; print(dist); }")
        hov = lsp.handle_hover("file:///ok.nth", 0, 17)
        self.assertIsNotNone(hov)
        self.assertIn(f"v{__version__}", hov["contents"]["value"])

        # M7: Empty contentChanges and didClose eviction
        self.assertIsNone(lsp.handle_request({
            "jsonrpc": "2.0", "method": "textDocument/didChange",
            "params": {"textDocument": {"uri": "file:///ok.nth"}, "contentChanges": []},
        }))
        lsp.handle_request({"jsonrpc": "2.0", "method": "textDocument/didClose", "params": {"textDocument": {"uri": "file:///ok.nth"}}})
        self.assertNotIn("file:///ok.nth", lsp.documents)

        # H5: Malformed / oversized Content-Length must not crash stdio LSP
        p = subprocess.run(
            [NOETHER_BIN, "lsp"],
            input=b"Content-Length: notanint\r\n\r\nContent-Length: 999999999999\r\n\r\nContent-Length: 17\r\n\r\n{\"method\":\"exit\"}",
            capture_output=True,
        )
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_04_embedded_target_creates_parent_directory(self):
        ex = str(REPO_ROOT / "examples" / "v13_embedded_hil_stiff_plant.nth")
        with tempfile.TemporaryDirectory() as td:
            out_c = Path(td) / "nested" / "build" / "stiff_hil.c"
            r = subprocess.run([NOETHER_BIN, "build", ex, "--target", "embedded", "-o", str(out_c)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(out_c.is_file())
            self.assertTrue(out_c.with_suffix(".h").is_file())

    def test_05_readme_and_tutorial_noether_snippets_pass_check(self):
        doc_files = [REPO_ROOT / "README.md", REPO_ROOT / "TUTORIAL_README.md"]
        pattern = re.compile(r"```noether\n(.*?)```", re.DOTALL)
        checked = 0
        with tempfile.TemporaryDirectory() as td:
            for doc in doc_files:
                self.assertTrue(doc.is_file(), f"Missing doc file: {doc}")
                blocks = pattern.findall(doc.read_text(encoding="utf-8"))
                self.assertGreaterEqual(len(blocks), 1, f"No ```noether blocks found in {doc.name}")
                for idx, code in enumerate(blocks):
                    checked += 1
                    f = Path(td) / f"{doc.stem}_{idx}.nth"
                    f.write_text(code, encoding="utf-8")
                    r = subprocess.run([NOETHER_BIN, "check", str(f)], capture_output=True, text=True)
                    m = re.search(r"//\s*expect-error:\s*(\w+)", code)
                    if m:
                        expected_err = m.group(1)
                        self.assertNotEqual(r.returncode, 0, f"{doc.name} block {idx} unexpectedly passed")
                        self.assertIn(expected_err, r.stderr, f"{doc.name} block {idx} missing {expected_err}")
                    else:
                        self.assertEqual(
                            r.returncode, 0,
                            f"{doc.name} block {idx} failed `noether check`:\n{r.stderr}\n---CODE---\n{code}",
                        )
        self.assertGreaterEqual(checked, 6)


if __name__ == "__main__":
    unittest.main()
