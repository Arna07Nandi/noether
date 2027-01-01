"""P1-1 — Index-1 Differential-Algebraic Equation (DAE) Structural Verifier & Solver for Noether v0.5.

Given `alg z_1, ..., z_m` and algebraic equations `eq lhs_j == rhs_j`:
1. Checks squareness (len(alg) == len(eq)).
2. Computes exact symbolic Jacobian J_z = d(lhs - rhs)/dz via SymPy.
3. Checks det(J_z) != 0 (Index-1 Pantelides structural nonsingularity; rejects Index >= 2 or singular DAEs!).
4. Attempts closed-form symbolic elimination z = g_sol(x, u) for zero-cost C99 lowering,
   or falls back to runtime Newton-Raphson algebraic solving for nonlinear Index-1 DAEs.
"""
from __future__ import annotations
import time
from dataclasses import dataclass
from typing import Dict, List, Optional
import sympy as sp
from . import ast_nodes as ast
from .conservation import _NonSymbolicError, _ast_to_sympy


@dataclass
class DAEAnalysisResult:
    status: str  # "RESOLVED_CLOSED_FORM" | "INDEX1_NEWTON" | "SINGULAR"
    detail: str
    closed_form_c: Dict[str, str]
    closed_form_py: Dict[str, str]
    elapsed_ms: float = 0.0


def analyze_hybrid_dae(h: ast.HybridDecl, unit_scales: Dict[int, float]) -> Optional[DAEAnalysisResult]:
    if not h.algs and not h.alg_eqs:
        return None
    t0 = time.perf_counter()
    if len(h.algs) != len(h.alg_eqs):
        return DAEAnalysisResult(
            status="SINGULAR",
            detail=f"DAE under/over-determined in '{h.name}': {len(h.algs)} algebraic variable(s) vs {len(h.alg_eqs)} algebraic equation(s).",
            closed_form_c={}, closed_form_py={},
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    sym_env: Dict[str, sp.Expr] = {"t": sp.Symbol("t", real=True)}
    alg_syms: List[sp.Symbol] = []
    for v in h.vars:
        if v.kind in ("state", "input"):
            sym_env[v.name] = sp.Symbol(v.name, real=True)
    for a in h.algs:
        s = sp.Symbol(a.name, real=True)
        sym_env[a.name] = s
        alg_syms.append(s)
    for v in h.vars:
        if v.kind == "param":
            try:
                sym_env[v.name] = _ast_to_sympy(v.init, sym_env, unit_scales)
            except _NonSymbolicError:
                sym_env[v.name] = sp.Symbol(v.name, real=True)

    try:
        residuals = []
        for eq in h.alg_eqs:
            ls = _ast_to_sympy(eq.lhs, sym_env, unit_scales)
            rs = _ast_to_sympy(eq.rhs, sym_env, unit_scales)
            residuals.append(sp.simplify(ls - rs))

        J = sp.Matrix(residuals).jacobian(alg_syms)
        det_J = sp.simplify(J.det())
        if det_J == 0:
            return DAEAnalysisResult(
                status="SINGULAR",
                detail=f"Structurally singular / high-index (Index >= 2) DAE in '{h.name}': det(dG/dz) == 0 identically.",
                closed_form_c={}, closed_form_py={},
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        # Attempt exact closed-form linear/algebraic elimination
        sol = sp.solve(residuals, alg_syms, dict=True)
        if sol and len(sol) == 1:
            sol_map = sol[0]
            if all(s in sol_map for s in alg_syms):
                cf_c = {str(s): sp.ccode(sp.simplify(sol_map[s])) for s in alg_syms}
                cf_py = {str(s): str(sp.simplify(sol_map[s])) for s in alg_syms}
                return DAEAnalysisResult(
                    status="RESOLVED_CLOSED_FORM",
                    detail=f"Index-1 DAE verified (det(dG/dz) = {det_J} != 0) and algebraically eliminated in closed form.",
                    closed_form_c=cf_c,
                    closed_form_py=cf_py,
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )

        return DAEAnalysisResult(
            status="INDEX1_NEWTON",
            detail=f"Nonlinear Index-1 DAE verified (det(dG/dz) = {det_J} != 0); lowered to runtime Newton-Raphson solver.",
            closed_form_c={}, closed_form_py={},
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
    except _NonSymbolicError as e:
        return DAEAnalysisResult(
            status="INDEX1_NEWTON",
            detail=f"Non-symbolic DAE ({e}); lowered to runtime Newton-Raphson solver.",
            closed_form_c={}, closed_form_py={},
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
