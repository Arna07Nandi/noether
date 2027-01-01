"""v0.6 — Pantelides Symbolic Index-Reduction & DAE Structural Verifier.

Handles Index-1, Index-2, and Index-3 Differential-Algebraic Equations (DAEs):
1. Checks squareness (len(alg) == len(eq)).
2. Computes symbolic Jacobian J_z = dG/dz.
3. If det(J_z) == 0, performs Pantelides-style iterative Lie differentiation along the
   ODE vector field d/dt = sum_i (d/dx_i) * der(x_i) on algebraic-free equations
   until det(dG^(k)/dz) != 0 (up to Index 3, e.g., Cartesian pendulum x^2+y^2=L^2).
4. Rejects genuinely singular / unreduced systems (`DAESingularityError`).
5. Eliminates algebraic variables in closed form for zero-cost scalarized C99 lowering.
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
    status: str  # "RESOLVED_CLOSED_FORM" | "INDEX_REDUCED_CLOSED_FORM" | "INDEX1_NEWTON" | "SINGULAR"
    dae_index: int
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
            status="SINGULAR", dae_index=0,
            detail=f"DAE under/over-determined in '{h.name}': {len(h.algs)} algebraic variable(s) vs {len(h.alg_eqs)} algebraic equation(s).",
            closed_form_c={}, closed_form_py={},
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    sym_env: Dict[str, sp.Expr] = {"t": sp.Symbol("t", real=True)}
    state_syms: Dict[str, sp.Symbol] = {}
    alg_syms: List[sp.Symbol] = []
    for v in h.vars:
        if v.kind == "state":
            s = sp.Symbol(v.name, real=True)
            sym_env[v.name] = s
            state_syms[v.name] = s
        elif v.kind == "input":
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
        der_map = {d.state_name: _ast_to_sympy(d.rhs, sym_env, unit_scales) for d in h.ders}
        residuals = []
        for eq in h.alg_eqs:
            ls = _ast_to_sympy(eq.lhs, sym_env, unit_scales)
            rs = _ast_to_sympy(eq.rhs, sym_env, unit_scales)
            residuals.append(sp.simplify(ls - rs))

        dae_index = 1
        max_index = 3
        while dae_index <= max_index:
            J = sp.Matrix(residuals).jacobian(alg_syms)
            det_J = sp.simplify(J.det())
            if det_J != 0:
                break
            if dae_index == max_index:
                return DAEAnalysisResult(
                    status="SINGULAR", dae_index=dae_index,
                    detail=f"Structurally singular DAE in '{h.name}': det(dG/dz) == 0 even after {max_index - 1} Pantelides differentiations.",
                    closed_form_c={}, closed_form_py={},
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
            # Differentiate any equation whose row in J is identically zero along the ODE vector field
            new_residuals = []
            progressed = False
            for r_idx, res_expr in enumerate(residuals):
                row_has_alg = any(sp.simplify(J[r_idx, c_idx]) != 0 for c_idx in range(len(alg_syms)))
                if row_has_alg:
                    new_residuals.append(res_expr)
                else:
                    d_dt = sp.Integer(0)
                    for sname, ssym in state_syms.items():
                        if sname in der_map:
                            d_dt += sp.diff(res_expr, ssym) * der_map[sname]
                    d_dt = sp.simplify(sp.expand(d_dt))
                    if d_dt != 0:
                        progressed = True
                    new_residuals.append(d_dt)
            if not progressed:
                return DAEAnalysisResult(
                    status="SINGULAR", dae_index=dae_index,
                    detail=f"Structurally singular DAE in '{h.name}': algebraic variable(s) decoupled and constraint derivative vanishes.",
                    closed_form_c={}, closed_form_py={},
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
            residuals = new_residuals
            dae_index += 1

        sol = sp.solve(residuals, alg_syms, dict=True)
        if sol and len(sol) == 1 and all(s in sol[0] for s in alg_syms):
            sol_map = sol[0]
            cf_c = {str(s): sp.ccode(sp.simplify(sol_map[s])) for s in alg_syms}
            cf_py = {str(s): str(sp.simplify(sol_map[s])) for s in alg_syms}
            status = "INDEX_REDUCED_CLOSED_FORM" if dae_index > 1 else "RESOLVED_CLOSED_FORM"
            idx_note = f"Pantelides Index-{dae_index} -> Index-1 reduced" if dae_index > 1 else "Index-1 verified"
            return DAEAnalysisResult(
                status=status, dae_index=dae_index,
                detail=f"{idx_note} (det(dG/dz) = {det_J} != 0) and eliminated in closed form.",
                closed_form_c=cf_c, closed_form_py=cf_py,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        return DAEAnalysisResult(
            status="INDEX1_NEWTON", dae_index=dae_index,
            detail=f"Nonlinear Index-{dae_index} DAE verified (det(dG/dz) = {det_J} != 0); lowered to runtime Newton-Raphson.",
            closed_form_c={}, closed_form_py={},
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
    except _NonSymbolicError as e:
        return DAEAnalysisResult(
            status="INDEX1_NEWTON", dae_index=1,
            detail=f"Non-symbolic DAE ({e}); lowered to runtime Newton-Raphson.",
            closed_form_c={}, closed_form_py={},
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
