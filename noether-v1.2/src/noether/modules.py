"""Module resolution for Noether (.nth) files and standard library."""
from __future__ import annotations
import os
from pathlib import Path
from typing import Dict, List, Set, Tuple
from . import ast_nodes as ast
from .diagnostics import NoetherError
from .parser import parse_source

STDLIB_DIR = Path(__file__).resolve().parent.parent.parent / "stdlib"


def load_program_with_imports(
    entry_path: str,
    extra_search_paths: List[str] | None = None,
) -> Tuple[ast.Program, Dict[str, str]]:
    """Parse entry file and recursively resolve all `import` declarations."""
    entry_abs = os.path.abspath(entry_path)
    base_dir = os.path.dirname(entry_abs)
    search_dirs = [base_dir, str(STDLIB_DIR)] + (extra_search_paths or [])

    sources: Dict[str, str] = {}
    visited: Set[str] = set()
    visiting: Set[str] = set()
    merged_items: List = []

    def resolve_module_file(mod_path: List[str], span) -> str:
        rel = os.path.join(*mod_path) + ".nth"
        for d in search_dirs:
            cand = os.path.join(d, rel)
            if os.path.isfile(cand):
                return os.path.abspath(cand)
        raise NoetherError(
            "ImportError",
            f"Cannot resolve module '{'::'.join(mod_path)}' (searched: {', '.join(search_dirs)})",
            span,
        )

    def visit(file_path: str, is_entry: bool, mod_prefix: str | None = None) -> None:
        if file_path in visited:
            return
        if file_path in visiting:
            raise NoetherError("ImportError", f"Circular import detected involving '{file_path}'")
        visiting.add(file_path)
        with open(file_path, "r", encoding="utf-8") as f:
            src = f.read()
        sources[file_path] = src
        prog = parse_source(src, filename=file_path)

        for item in prog.items:
            if isinstance(item, ast.ImportDecl):
                dep = resolve_module_file(item.path, item.span)
                visit(dep, is_entry=False, mod_prefix="::".join(item.path))

        for item in prog.items:
            if isinstance(item, ast.ImportDecl):
                continue
            # Only include declarations from imported modules (skip top-level loose stmts unless entry)
            if is_entry or not isinstance(item, ast.Stmt):
                if not is_entry and mod_prefix and isinstance(item, ast.FnDecl):
                    item.module_path = mod_prefix
                merged_items.append(item)

        visiting.remove(file_path)
        visited.add(file_path)

    visit(entry_abs, is_entry=True)
    return ast.Program(items=merged_items, file=entry_abs), sources
