"""Noether v1.6.0 CLI (new | check | verify | run | build | ir | lsp | test | bench | version)."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from .codegen_c import (
    compile_nir_to_binary,
    generate_embedded_hil,
    generate_embedded_hil_header,
)
from .diagnostics import NoetherError
from .fmi3 import build_fmu_package, validate_fmu_archive
from .interpreter import Interpreter
from .ir import lower_to_nir
from .modules import load_program_with_imports
from .typechecker import TypeChecker

NOETHER_VERSION = "1.6.0"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _scaffold_project(target_dir: Path) -> None:
    proj_name = target_dir.name
    src_dir = target_dir / "src"
    src_dir.mkdir(parents=True, exist_ok=True)

    toml_text = (
        "[package]\n"
        f'name = "{proj_name}"\n'
        'version = "0.1.0"\n'
        'edition = "noether-1.6"\n\n'
        "[paths]\n"
        'include = ["src"]\n\n'
        "[dependencies]\n"
    )
    ctrl_text = (
        "// Module encapsulation: private helper + exported `pub fn` controller law\n"
        "fn clamp_torque(tau: Quantity<N*m>, limit: Quantity<N*m>) -> Quantity<N*m> {\n"
        "    if tau > limit { return limit; }\n"
        "    if tau < -limit { return -limit; }\n"
        "    return tau;\n"
        "}\n\n"
        "pub fn pd_torque(err: f64, omega: Quantity<1/s>) -> Quantity<N*m> {\n"
        "    let raw: Quantity<N*m> = (4.0 * err) [N*m] - (0.2 [N*m*s] * omega);\n"
        "    return clamp_torque(raw, 2.5 [N*m]);\n"
        "}\n"
    )
    main_text = (
        "import controller;\n\n"
        "hybrid RotorPlant {\n"
        "    param J: Quantity<kg*m^2> = 0.05 [kg*m^2];\n"
        "    param b: Quantity<N*m*s> = 0.02 [N*m*s];\n"
        "    state theta: f64 = 1.0;\n"
        "    state omega: Quantity<1/s> = 0.0 [1/s];\n"
        "    input tau: Quantity<N*m> = 0.0 [N*m];\n\n"
        "    energy = 0.5 * J * omega * omega;\n"
        "    assume J > 0.0 [kg*m^2] && b >= 0.0 [N*m*s];\n"
        "    prove passive;\n"
        "    prove energy >= 0.0 [J];\n\n"
        "    der theta = omega;\n"
        "    der omega = (tau - b * omega) / J;\n\n"
        "    tick every 0.001 [s] {\n"
        "        tau = controller::pd_torque(-theta, omega);\n"
        "    }\n"
        "}\n\n"
        "fn main() {\n"
        '    let e_end: f64 = simulate(RotorPlant, 0.2 [s], 0.001 [s], "rk4");\n'
        '    print("Rotor final kinetic energy (J):", e_end);\n'
        "}\n"
    )
    (target_dir / "noether.toml").write_text(toml_text, encoding="utf-8")
    (src_dir / "controller.nth").write_text(ctrl_text, encoding="utf-8")
    (src_dir / "main.nth").write_text(main_text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="noether",
        description=f"Noether v{NOETHER_VERSION} — Formally Defensible Cyber-Physical Programming Language",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="Create a new Noether v1.6 project with noether.toml and encapsulated modules")
    p_new.add_argument("name", help="Directory/package name to scaffold")

    p_check = sub.add_parser("check", help="Type-check dimensions, SO(3) frames, ports, conservation, DAEs & integrators")
    p_check.add_argument("file")

    p_verify = sub.add_parser("verify", help="Emit Formal Verification Boundary Certificate (Static + QF_NRA + QF_FP + Runtime)")
    p_verify.add_argument("file")
    p_verify.add_argument("--json", action="store_true", help="Emit machine-readable JSON Verification Boundary Certificate")
    p_verify.add_argument("--emit-smt", metavar="DIR", help="Export reproducible SMT-LIB2 (.smt2) proof obligation files into DIR")

    p_run = sub.add_parser("run", help="Check and execute a .nth program")
    p_run.add_argument("file")
    p_run.add_argument("--native", action="store_true")
    p_run.add_argument("--no-monitor", action="store_true", help="Disable runtime power-balance residual monitoring")
    p_run.add_argument("--no-scalarize", action="store_true", help="Use legacy v0.2 struct-based C99 lowering")

    p_build = sub.add_parser("build", help="Compile .nth to a native binary, freestanding embedded C99 (.h+.c), or FMI 3.0 FMU package")
    p_build.add_argument("file")
    p_build.add_argument("-o", "--output", required=True)
    p_build.add_argument("--emit-c")
    p_build.add_argument("--no-monitor", action="store_true")
    p_build.add_argument("--no-scalarize", action="store_true")
    p_build.add_argument("--target", choices=["native", "embedded", "fmu"], default="native")
    p_build.add_argument("--hil-integrator", choices=["rk4", "radau", "euler"], default="rk4",
                         help="Default fixed-step integrator for embedded HIL / FMU step() dispatcher (default: rk4)")
    p_build.add_argument("--fp32", action="store_true",
                         help="Emit single-precision IEEE-754 float (nth_real_t = float) for Cortex-M4F embedded HIL")

    p_vfmu = sub.add_parser("validate-fmu", help="Validate an FMI 3.0.2 .fmu archive (static ZIP/XML by default; --exec for live dlopen ABI)")
    p_vfmu.add_argument("fmu", help="Path to .fmu archive")
    p_vfmu.add_argument("--exec", dest="exec_native", action="store_true",
                        help="Load and execute the FMU native binary via dlopen for ABI/DoStep smoke checks (WARNING: executes native code; trusted FMUs only)")
    p_vfmu.add_argument("--json", action="store_true", help="Emit JSON validation report")

    p_ir = sub.add_parser("ir", help="Dump physics-erased Noether Intermediate Representation (NIR)")
    p_ir.add_argument("file")

    sub.add_parser("lsp", help="Start JSON-RPC 2.0 Language Server Protocol (stdio)")
    sub.add_parser("test", help="Run the complete Noether v1.6 automated regression test suite")
    sub.add_parser("bench", help="Run the reproducible Noether v1.6 benchmark suite")
    sub.add_parser("version", help="Print Noether compiler version")

    args = parser.parse_args(argv)
    if args.cmd == "version":
        print(f"Noether v{NOETHER_VERSION} (Physical-Contract Typing + Analytical-CSE Embedded HIL + FMI 3.0.2)")
        return 0

    if args.cmd == "new":
        target = Path(args.name).resolve()
        if (target / "noether.toml").exists():
            print(f"error[IOError]: Project already exists at {target}", file=sys.stderr)
            return 1
        _scaffold_project(target)
        print(f"Created Noether v{NOETHER_VERSION} project at {target}")
        print(f"  - {target / 'noether.toml'}")
        print(f"  - {target / 'src' / 'controller.nth'}")
        print(f"  - {target / 'src' / 'main.nth'}")
        return 0

    if args.cmd == "test":
        res = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
            cwd=str(REPO_ROOT),
        )
        return res.returncode

    if args.cmd == "bench":
        bench_script = REPO_ROOT / "benchmarks" / "run_v16_benchmarks.py"
        if not bench_script.is_file():
            bench_script = REPO_ROOT / "benchmarks" / "run_v13_benchmarks.py"
        if not bench_script.is_file():
            print(f"error[IOError]: Benchmark script not found: {bench_script}", file=sys.stderr)
            return 1
        res = subprocess.run([sys.executable, str(bench_script)], cwd=str(REPO_ROOT))
        return res.returncode

    if args.cmd == "validate-fmu":
        rep = validate_fmu_archive(Path(args.fmu), load_native=args.exec_native)
        if args.json:
            print(json.dumps(rep, indent=2))
        else:
            if rep["valid"]:
                mode = f"static + live dlopen ABI ({rep['symbols_checked']} symbols)" if args.exec_native else "static ZIP/XML (pass --exec for live dlopen ABI)"
                print(f"OK: '{args.fmu}' passed FMI 3.0.2 validation [{mode}].")
            else:
                print(f"FAIL: '{args.fmu}' failed FMI 3.0.2 validation:", file=sys.stderr)
                for err in rep["errors"]:
                    print(f"  - {err}", file=sys.stderr)
        return 0 if rep["valid"] else 1

    if args.cmd == "lsp":
        from .lsp_server import run_stdio_lsp
        run_stdio_lsp()
        return 0

    sources = {}
    try:
        prog, sources = load_program_with_imports(args.file)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)

        if args.cmd == "check":
            print(f"OK: '{args.file}' passed all Noether v{NOETHER_VERSION} physical-contract checks.")
            return 0

        if args.cmd == "verify":
            if args.emit_smt:
                smt_dir = Path(args.emit_smt)
                smt_dir.mkdir(parents=True, exist_ok=True)
                for i, ob in enumerate(tc.report.smt_obligations, 1):
                    fname = f"{ob.get('id', f'obligation_{i:02d}')}.smt2"
                    header = (
                        f"; Noether v{NOETHER_VERSION} Reproducible SMT-LIB2 Proof Obligation\n"
                        f"; Property : {ob.get('property', '')}\n"
                        f"; Status   : {ob.get('status', '')}\n"
                        f"; Logic    : {ob.get('logic', 'QF_NRA')}\n"
                        f"; Solver   : {ob.get('solver', '')}\n"
                    )
                    body = ob.get("smt2", "")
                    if "(check-sat)" not in body:
                        body = body.rstrip() + "\n(check-sat)\n"
                    (smt_dir / fname).write_text(header + body, encoding="utf-8")
            if args.json:
                print(tc.report.format_json())
            else:
                print(tc.report.format_text())
                if args.emit_smt:
                    print(f"\nExported {len(tc.report.smt_obligations)} SMT-LIB2 obligation(s) to: {args.emit_smt}")
            return 0

        if args.cmd == "ir":
            print(nir.format_ir())
            return 0

        if args.cmd == "run":
            mon = not args.no_monitor
            if args.native:
                with tempfile.TemporaryDirectory(dir=os.getcwd()) as td:
                    c_path = os.path.join(td, "out.c")
                    bin_path = os.path.join(td, "out_bin")
                    compile_nir_to_binary(nir, c_path, bin_path, monitor_balance=mon, scalarize=not args.no_scalarize)
                    res = subprocess.run([bin_path])
                    return res.returncode
            else:
                Interpreter(nir, monitor_balance=mon).run()
                return 0

        if args.cmd == "build":
            if args.target == "embedded":
                out_c = Path(args.output)
                out_c.parent.mkdir(parents=True, exist_ok=True)
                out_h = out_c.with_suffix(".h") if out_c.suffix == ".c" else Path(str(out_c) + ".h")
                h_src = generate_embedded_hil_header(nir, guard_name=out_h.name, fp32=args.fp32)
                c_src = generate_embedded_hil(nir, header_name=out_h.name, integrator=args.hil_integrator, fp32=args.fp32)
                out_h.write_text(h_src, encoding="utf-8")
                out_c.write_text(c_src, encoding="utf-8")
                prec = "fp32" if args.fp32 else "fp64"
                print(f"Generated freestanding embedded HIL C99 ({args.hil_integrator}, {prec}): {out_c} + {out_h}")
                return 0
            if args.target == "fmu":
                out_dir = Path(args.output)
                stem = Path(args.file).stem
                fmu_path = build_fmu_package(
                    nir, out_dir=out_dir, stem=stem, integrator=args.hil_integrator, fp32=args.fp32
                )
                print(f"Generated FMI 3.0.2 Co-Simulation FMU: {fmu_path} (modelDescription.xml + sources/ + binaries/)")
                return 0
            c_path = args.emit_c or (args.output + ".c")
            compile_nir_to_binary(nir, c_path, args.output, monitor_balance=not args.no_monitor, scalarize=not args.no_scalarize)
            print(f"Built native binary: {args.output} (C99 source: {c_path})")
            return 0

    except NoetherError as err:
        print(err.format(sources), file=sys.stderr)
        return 1
    except FileNotFoundError as err:
        print(f"error[IOError]: {err}", file=sys.stderr)
        return 1
    except RecursionError:
        print("error[StackOverflowError]: Maximum compiler or runtime recursion depth exceeded", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
