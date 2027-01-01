"""Noether v1.2.0 CLI (check | verify | run | build | ir | lsp | test | bench | version)."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from .codegen_c import compile_nir_to_binary, generate_embedded_hil
from .diagnostics import NoetherError
from .interpreter import Interpreter
from .ir import lower_to_nir
from .modules import load_program_with_imports
from .typechecker import TypeChecker

NOETHER_VERSION = "1.2.0"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="noether",
        description=f"Noether v{NOETHER_VERSION} — Formally Defensible Cyber-Physical Programming Language",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="Type-check dimensions, SO(3) frames, ports, conservation, DAEs & integrators")
    p_check.add_argument("file")

    p_verify = sub.add_parser("verify", help="Emit Formal Verification Boundary Certificate (Static vs SMT vs Runtime vs Assumed)")
    p_verify.add_argument("file")

    p_run = sub.add_parser("run", help="Check and execute a .nth program")
    p_run.add_argument("file")
    p_run.add_argument("--native", action="store_true")
    p_run.add_argument("--no-monitor", action="store_true", help="Disable runtime power-balance residual monitoring")
    p_run.add_argument("--no-scalarize", action="store_true", help="Use legacy v0.2 struct-based C99 lowering")

    p_build = sub.add_parser("build", help="Compile .nth to a standalone native binary or freestanding embedded C99")
    p_build.add_argument("file")
    p_build.add_argument("-o", "--output", required=True)
    p_build.add_argument("--emit-c")
    p_build.add_argument("--no-monitor", action="store_true")
    p_build.add_argument("--no-scalarize", action="store_true")
    p_build.add_argument("--target", choices=["native", "embedded"], default="native")

    p_ir = sub.add_parser("ir", help="Dump physics-erased Noether Intermediate Representation (NIR)")
    p_ir.add_argument("file")

    sub.add_parser("lsp", help="Start JSON-RPC 2.0 Language Server Protocol (stdio)")
    sub.add_parser("test", help="Run the complete Noether v1.2 automated regression test suite")
    sub.add_parser("bench", help="Run the reproducible Noether v1.2 benchmark suite")
    sub.add_parser("version", help="Print Noether compiler version")

    args = parser.parse_args(argv)
    if args.cmd == "version":
        print(f"Noether v{NOETHER_VERSION} (Physical-Contract Typing + Zero-Cost Hybrid C99 Lowering)")
        return 0

    if args.cmd == "test":
        res = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
            cwd=str(REPO_ROOT),
        )
        return res.returncode

    if args.cmd == "bench":
        bench_script = REPO_ROOT / "benchmarks" / "run_v12_benchmarks.py"
        if not bench_script.is_file():
            print(f"error[IOError]: Benchmark script not found: {bench_script}", file=sys.stderr)
            return 1
        res = subprocess.run([sys.executable, str(bench_script)], cwd=str(REPO_ROOT))
        return res.returncode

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
            print(tc.report.format_text())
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
                c_src = generate_embedded_hil(nir)
                with open(args.output, "w", encoding="utf-8") as f:
                    f.write(c_src)
                print(f"Generated freestanding embedded HIL C99: {args.output}")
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
