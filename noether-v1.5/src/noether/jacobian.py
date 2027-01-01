"""Noether v0.9 — Compile-Time Symbolic Analytical Jacobian Synthesizer.

Computes exact partial derivatives J[i][j] = df_i / dy_j via SymPy for hybrid
ODEs and closed-form index-reduced DAEs, emitting inline C99 and Python
expressions to replace O(n) finite-difference perturbations inside implicit
Newton solvers (`implicit_midpoint`, `radau`, `radau_adaptive`).
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, List, Optional
import time
import sympy as sp
from sympy.printing.c import C99CodePrinter

class _FastC99Printer(C99CodePrinter):
    def _print_Pow(self, expr):
        if expr.exp.is_Integer and int(expr.exp) in (2, 3, 4):
            b = self._print(expr.base)
            e = int(expr.exp)
            if e == 2: return f"(({b})*({b}))"
            if e == 3: return f"(({b})*({b})*({b}))"
            if e == 4: return f"((({b})*({b}))*(({b})*({b})))"
        return super()._print_Pow(expr)

_FAST_C99 = _FastC99Printer()

from . import ast_nodes as ast
from .conservation import _ast_to_sympy
from .dae_solver import DAEAnalysisResult


@dataclass
class AnalyticalJacobianResult:
    n_states: int
    state_names: List[str]
    jac_c: List[List[str]]
    jac_py: List[List[str]]
    cse_defs_c: List[tuple]
    nonzeros: int
    elapsed_ms: float
    raw_c_chars: int = 0
    cse_c_chars: int = 0


def synthesize_analytical_jacobian(
    h: ast.HybridDecl,
    unit_scales: Dict[int, float],
    dae_res: Optional[DAEAnalysisResult] = None,
) -> Optional[AnalyticalJacobianResult]:
    t0 = time.perf_counter()
    states = [v.name for v in h.vars if v.kind == "state"]
    if not states:
        return None
    # Skip if implicit runtime Newton DAE (no closed-form z(y) substitution)
    if dae_res is not None and dae_res.status == "INDEX1_NEWTON":
        return None

    sym_map: Dict[str, sp.Symbol] = {"t": sp.Symbol("t", real=True)}
    for v in h.vars:
        sym_map[v.name] = sp.Symbol(v.name, real=True)
    for av in h.algs:
        sym_map[av.name] = sp.Symbol(av.name, real=True)

    # Parse any closed-form algebraic solutions so chain-rule d(alg)/dy is exact!
    alg_subs: Dict[sp.Symbol, sp.Expr] = {}
    if dae_res is not None and dae_res.closed_form_py:
        local_ns = dict(sym_map)
        local_ns.update({"sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "sqrt": sp.sqrt, "exp": sp.exp})
        for ak, py_s in dae_res.closed_form_py.items():
            try:
                alg_expr = sp.sympify(py_s, locals=local_ns)
                alg_subs[sym_map[ak]] = alg_expr
            except Exception:
                return None

    der_map = {d.state_name: d.rhs for d in h.ders}
    f_exprs: List[sp.Expr] = []
    for sk in states:
        if sk not in der_map:
            f_exprs.append(sp.Integer(0))
            continue
        sp_e = _ast_to_sympy(der_map[sk], sym_map, unit_scales)
        if sp_e is None:
            return None
        if alg_subs:
            sp_e = sp_e.subs(alg_subs)
        f_exprs.append(sp_e)

    n = len(states)
    raw_sp: List[sp.Expr] = []
    jac_py: List[List[str]] = []
    nonzeros = 0
    raw_c_chars = 0
    for i in range(n):
        row_py: List[str] = []
        for j in range(n):
            d_ij = sp.simplify(sp.diff(f_exprs[i], sym_map[states[j]]))
            if d_ij != 0:
                nonzeros += 1
            raw_sp.append(d_ij)
            raw_c_chars += len(_FAST_C99.doprint(d_ij))
            row_py.append(str(d_ij))
        jac_py.append(row_py)

    # v1.0 SymPy Common Subexpression Elimination (CSE) across all n*n Jacobian entries
    repls, reduced = sp.cse(raw_sp, symbols=sp.numbered_symbols("_jc"))
    cse_defs_c = [(str(sym), _FAST_C99.doprint(ex)) for sym, ex in repls]
    jac_c: List[List[str]] = []
    cse_c_chars = sum(len(ex_s) for _, ex_s in cse_defs_c)
    for i in range(n):
        row_c: List[str] = []
        for j in range(n):
            c_s = _FAST_C99.doprint(reduced[i * n + j])
            cse_c_chars += len(c_s)
            row_c.append(c_s)
        jac_c.append(row_c)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return AnalyticalJacobianResult(
        n_states=n,
        state_names=states,
        jac_c=jac_c,
        jac_py=jac_py,
        cse_defs_c=cse_defs_c,
        nonzeros=nonzeros,
        elapsed_ms=elapsed_ms,
        raw_c_chars=raw_c_chars,
        cse_c_chars=cse_c_chars,
    )
