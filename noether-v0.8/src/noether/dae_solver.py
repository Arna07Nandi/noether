"""v0.7 — Pantelides Symbolic Index-Reduction, Baumgarte Stabilization, and Nonlinear Index-1 DAE Verifier.

Handles:
1. Index-1 linear/closed-form DAEs -> exact symbolic elimination.
2. Index-1 nonlinear/transcendental DAEs -> det(dG/dz) != 0 verified, lowered to runtime Newton-Raphson.
3. Index-2 / Index-3 holonomic DAEs -> Pantelides iterative Lie differentiation + Baumgarte
   manifold stabilization (G'' + 2*alpha*G' + beta^2*G = 0) to eliminate long-horizon drift.
4. Singular / unreduced DAEs -> rejected statically (`DAESingularityError`).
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
    baumgarte_stabilized: bool
    detail: str
    closed_form_c: Dict[str, str]
    closed_form_py: Dict[str, str]
    elapsed_ms: float = 0.0


def analyze_hybrid_dae(
    h: ast.HybridDecl,
    unit_scales: Dict[int, float],
    baumgarte_alpha: float = 5.0,
) -> Optional[DAEAnalysisResult]:
    if not h.algs and not h.alg_eqs:
        return None
    t0 = time.perf_counter()
    if len(h.algs) != len(h.alg_eqs):
        return DAEAnalysisResult(
            status="SINGULAR", dae_index=0, baumgarte_stabilized=False,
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

        history: List[List[sp.Expr]] = [list(residuals)]
        dae_index = 1
        max_index = 3
        while dae_index <= max_index:
            J = sp.Matrix(residuals).jacobian(alg_syms)
            det_J = sp.simplify(J.det())
            if det_J != 0:
                break
            if dae_index == max_index:
                return DAEAnalysisResult(
                    status="SINGULAR", dae_index=dae_index, baumgarte_stabilized=False,
                    detail=f"Structurally singular DAE in '{h.name}': det(dG/dz) == 0 even after {max_index - 1} Pantelides differentiations.",
                    closed_form_c={}, closed_form_py={},
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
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
                    status="SINGULAR", dae_index=dae_index, baumgarte_stabilized=False,
                    detail=f"Structurally singular DAE in '{h.name}': algebraic variable(s) decoupled and constraint derivative vanishes.",
                    closed_form_c={}, closed_form_py={},
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
            residuals = new_residuals
            history.append(list(residuals))
            dae_index += 1

        # Baumgarte Stabilization for Index-3 (G'' + 2*a*G' + a^2*G = 0) and Index-2 (G' + a*G = 0)
        baumgarte_used = False
        solve_residuals = list(residuals)
        if dae_index == 3 and baumgarte_alpha > 0.0 and len(history) == 3:
            a_sym = sp.Rational(int(round(baumgarte_alpha)), 1)
            solve_residuals = [
                sp.simplify(history[2][i] + 2 * a_sym * history[1][i] + (a_sym ** 2) * history[0][i])
                for i in range(len(residuals))
            ]
            baumgarte_used = True
        elif dae_index == 2 and baumgarte_alpha > 0.0 and len(history) == 2:
            a_sym = sp.Rational(int(round(baumgarte_alpha)), 1)
            solve_residuals = [
                sp.simplify(history[1][i] + a_sym * history[0][i])
                for i in range(len(residuals))
            ]
            baumgarte_used = True

        # Attempt exact closed-form symbolic elimination (skip if transcendental in alg_syms!)
        has_transc_alg = any(
            res.has(sp.sin, sp.cos, sp.tan, sp.exp) and any(s in res.free_symbols for s in alg_syms)
            for res in solve_residuals
        )
        sol = []
        if not has_transc_alg:
            try:
                sol = sp.solve(solve_residuals, alg_syms, dict=True)
            except NotImplementedError:
                sol = []

        if sol and len(sol) == 1 and all(s in sol[0] for s in alg_syms):
            sol_map = sol[0]
            # Reject complex/RootOf non-elementary solutions
            if not any(sol_map[s].has(sp.I, sp.CRootOf) for s in alg_syms):
                cf_c = {str(s): sp.ccode(sp.simplify(sol_map[s])) for s in alg_syms}
                cf_py = {str(s): str(sp.simplify(sol_map[s])) for s in alg_syms}
                status = "INDEX_REDUCED_CLOSED_FORM" if dae_index > 1 else "RESOLVED_CLOSED_FORM"
                bg = f" + Baumgarte(alpha={baumgarte_alpha})" if baumgarte_used else ""
                idx_note = f"Pantelides Index-{dae_index} -> Index-1 reduced{bg}" if dae_index > 1 else "Index-1 verified"
                return DAEAnalysisResult(
                    status=status, dae_index=dae_index, baumgarte_stabilized=baumgarte_used,
                    detail=f"{idx_note} (det(dG/dz) = {det_J} != 0) and eliminated in closed form.",
                    closed_form_c=cf_c, closed_form_py=cf_py,
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )

        return DAEAnalysisResult(
            status="INDEX1_NEWTON", dae_index=dae_index, baumgarte_stabilized=baumgarte_used,
            detail=f"Nonlinear Index-{dae_index} DAE verified (det(dG/dz) = {det_J} != 0); lowered to runtime Newton-Raphson solver.",
            closed_form_c={}, closed_form_py={},
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
    except _NonSymbolicError as e:
        return DAEAnalysisResult(
            status="INDEX1_NEWTON", dae_index=1, baumgarte_stabilized=False,
            detail=f"Non-symbolic DAE ({e}); lowered to runtime Newton-Raphson solver.",
            closed_form_c={}, closed_form_py={},
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
