"""Noether Command-Line Interface (noether check | run | build | ir | test)."""
from __future__ import annotations
import argparse
import os
import subprocess
import sys
import tempfile
from .codegen_c import compile_nir_to_binary
from .diagnostics import NoetherError
from .interpreter import Interpreter
from .ir import lower_to_nir
from .modules import load_program_with_imports
from .typechecker import TypeChecker


def compile_file(path: str):
    prog, sources = load_program_with_imports(path)
    tc = TypeChecker()
    tc.check_program(prog)
    nir = lower_to_nir(prog, tc)
    return prog, tc, nir, sources


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="noether",
        description="Noether v0.1 — Conservation- & Frame-Typed Cyber-Physical Programming Language",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="Type-check SI dimensions, 3D frames, ports, and linear conservation")
    p_check.add_argument("file", help="Path to .nth source file")

    p_run = sub.add_parser("run", help="Check and execute a .nth program")
    p_run.add_argument("file", help="Path to .nth source file")
    p_run.add_argument("--native", action="store_true", help="Compile to native C99 binary via gcc -O2 and run")

    p_build = sub.add_parser("build", help="Compile .nth to a standalone native binary via C99/gcc")
    p_build.add_argument("file", help="Path to .nth source file")
    p_build.add_argument("-o", "--output", required=True, help="Output native binary path")
    p_build.add_argument("--emit-c", help="Optional path to save generated C99 source")

    p_ir = sub.add_parser("ir", help="Dump physics-erased Noether Intermediate Representation (NIR)")
    p_ir.add_argument("file", help="Path to .nth source file")

    args = parser.parse_args(argv)
    sources = {}
    try:
        prog, sources = load_program_with_imports(args.file)
        tc = TypeChecker()
        tc.check_program(prog)
        nir = lower_to_nir(prog, tc)

        if args.cmd == "check":
            print(f"OK: '{args.file}' passed SI dimensional, 3D frame, port-conjugacy, and linear conservation checks.")
            return 0

        if args.cmd == "ir":
            print(nir.format_ir())
            return 0

        if args.cmd == "run":
            if args.native:
                with tempfile.TemporaryDirectory(dir=os.getcwd()) as td:
                    c_path = os.path.join(td, "out.c")
                    bin_path = os.path.join(td, "out_bin")
                    compile_nir_to_binary(nir, c_path, bin_path)
                    res = subprocess.run([bin_path])
                    return res.returncode
            else:
                interp = Interpreter(nir)
                interp.run()
                return 0

        if args.cmd == "build":
            c_path = args.emit_c or (args.output + ".c")
            compile_nir_to_binary(nir, c_path, args.output)
            print(f"Built native binary: {args.output} (C99 source: {c_path})")
            return 0

    except NoetherError as err:
        print(err.format(sources), file=sys.stderr)
        return 1
    except FileNotFoundError as err:
        print(f"error[IOError]: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
