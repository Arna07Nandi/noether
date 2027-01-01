"""Module resolution & noether.toml package manifest loader for Noether v1.3.0."""
from __future__ import annotations
import os
from pathlib import Path
import tomllib
from typing import Dict, List, Optional, Set, Tuple
from . import ast_nodes as ast
from .diagnostics import NoetherError
from .parser import parse_source

STDLIB_DIR = Path(__file__).resolve().parent.parent.parent / "stdlib"


def discover_manifest_paths(start_dir: str) -> List[str]:
    """Walk upward from start_dir looking for `noether.toml` and return declared search paths."""
    cur = Path(start_dir).resolve()
    for parent in [cur] + list(cur.parents):
        manifest = parent / "noether.toml"
        if manifest.is_file():
            try:
                with open(manifest, "rb") as mf:
                    data = tomllib.load(mf)
            except Exception as exc:
                raise NoetherError("ManifestError", f"Invalid noether.toml at '{manifest}': {exc}")
            out: List[str] = [str(parent)]
            src_dir = parent / "src"
            if src_dir.is_dir():
                out.append(str(src_dir))
            paths_cfg = data.get("paths", {})
            if isinstance(paths_cfg, dict):
                for rel in paths_cfg.get("include", []):
                    p = (parent / str(rel)).resolve()
                    if p.is_dir():
                        out.append(str(p))
            deps_cfg = data.get("dependencies", {})
            if isinstance(deps_cfg, dict):
                for _dep_name, dep_val in deps_cfg.items():
                    if isinstance(dep_val, dict) and "path" in dep_val:
                        p = (parent / str(dep_val["path"])).resolve()
                        if p.is_dir():
                            out.append(str(p))
                    elif isinstance(dep_val, str):
                        p = (parent / dep_val).resolve()
                        if p.is_dir():
                            out.append(str(p))
            return out
    return []


def load_program_with_imports(
    entry_path: str,
    extra_search_paths: Optional[List[str]] = None,
) -> Tuple[ast.Program, Dict[str, str]]:
    """Parse entry file and recursively resolve all `import` declarations (with noether.toml support)."""
    entry_abs = os.path.abspath(entry_path)
    base_dir = os.path.dirname(entry_abs)
    manifest_dirs = discover_manifest_paths(base_dir)
    search_dirs: List[str] = []
    for d in [base_dir] + manifest_dirs + [str(STDLIB_DIR)] + (extra_search_paths or []):
        if d not in search_dirs:
            search_dirs.append(d)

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

    def visit(file_path: str, is_entry: bool, mod_prefix: Optional[str] = None) -> None:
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
            if is_entry or not isinstance(item, ast.Stmt):
                if not is_entry and mod_prefix and isinstance(item, ast.FnDecl):
                    item.module_path = mod_prefix
                merged_items.append(item)

        visiting.remove(file_path)
        visited.add(file_path)

    visit(entry_abs, is_entry=True)
    return ast.Program(items=merged_items, file=entry_abs), sources
