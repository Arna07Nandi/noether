"""Phase 2 — Symbolic Lie-Derivative Physical Conservation Verifier for Noether v0.2.

Distinguishes:
  A. Linear Resource Ownership (`conserved<Dim>` checked in typechecker.py)
  B. Physical Conservation Laws (`balance` contracts inside `hybrid` blocks)

Given a hybrid system with Hamiltonian/storage function H(x) and dynamics dx/dt = f(x, u):
  dH/dt = L_f(H) = sum_i (dH / dx_i) * f_i(x, u)
Given a balance contract:
  in_power - out_power - loss_power == dH/dt
We compute the exact symbolic residual:
  R_sym = simplify(L_f(H) - (in_power - out_power - loss_power))
Outcomes:
  - PROVEN_STATIC:    R_sym == 0 identically (exact algebraic proof!)
  - DISPROVEN_STATIC: R_sym simplifies to a provably non-zero expression (compile-time error!)
  - RUNTIME_MONITORED: expression contains opaque calls or cannot be symbolically decided ->
                       compiler emits runtime residual monitoring!
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, Optional
import sympy as sp
from . import ast_nodes as ast


@dataclass
class ConservationProofResult:
    status: str  # "PROVEN_STATIC" | "DISPROVEN_STATIC" | "RUNTIME_MONITORED"
    residual_str: str
    detail: str


class _NonSymbolicError(Exception):
    pass


def _ast_to_sympy(
    expr: ast.Expr,
    symbols: Dict[str, sp.Expr],
    unit_scales: Dict[int, float],
) -> sp.Expr:
    if isinstance(expr, ast.IntLit):
        return sp.Integer(expr.value)
    if isinstance(expr, ast.FloatLit):
        return sp.nsimplify(expr.value, rational=True, tolerance=1e-12)
    if isinstance(expr, ast.VarExpr):
        if expr.name in symbols:
            return symbols[expr.name]
        raise _NonSymbolicError(f"Unknown symbolic variable '{expr.name}'")
    if isinstance(expr, ast.UnitAnnotExpr):
        inner = _ast_to_sympy(expr.expr, symbols, unit_scales)
        scale = unit_scales.get(id(expr), 1.0)
        if scale == 1.0:
            return inner
        return inner * sp.nsimplify(scale, rational=True, tolerance=1e-12)
    if isinstance(expr, ast.UnaryOp):
        if expr.op == "-":
            return -_ast_to_sympy(expr.operand, symbols, unit_scales)
        raise _NonSymbolicError(f"Unsupported unary op '{expr.op}'")
    if isinstance(expr, ast.BinOp):
        l = _ast_to_sympy(expr.left, symbols, unit_scales)
        r = _ast_to_sympy(expr.right, symbols, unit_scales)
        if expr.op == "+": return l + r
        if expr.op == "-": return l - r
        if expr.op == "*": return l * r
        if expr.op == "/": return l / r
        raise _NonSymbolicError(f"Unsupported binary op '{expr.op}'")
    if isinstance(expr, ast.CallExpr):
        if len(expr.args) == 1:
            a = _ast_to_sympy(expr.args[0], symbols, unit_scales)
            if expr.callee == "sin": return sp.sin(a)
            if expr.callee == "exp": return sp.exp(a)
            if expr.callee == "cos": return sp.cos(a)
            if expr.callee == "tan": return sp.tan(a)
            if expr.callee == "sqrt": return sp.sqrt(a)
        raise _NonSymbolicError(f"Opaque function call '{expr.callee}()' cannot be symbolically differentiated")
    raise _NonSymbolicError(f"Non-symbolic AST node {type(expr).__name__}")


def verify_hybrid_balance(
    h: ast.HybridDecl,
    bal: ast.BalanceContract,
    unit_scales: Dict[int, float],
) -> ConservationProofResult:
    """Attempt exact symbolic Lie-derivative proof of `d(energy)/dt == in - out - loss`."""
    if h.energy_expr is None:
        return ConservationProofResult(
            status="RUNTIME_MONITORED",
            residual_str="unknown",
            detail="No `energy` Hamiltonian declared; cannot compute symbolic Lie derivative.",
        )

    # Build symbolic environment:
    # - States and inputs are free symbolic variables (proof must hold for ALL x, u!)
    # - Params are substituted with their exact rational initial values so identities like Kt == Ke simplify!
    sym_env: Dict[str, sp.Expr] = {"t": sp.Symbol("t", real=True)}
    state_syms: Dict[str, sp.Symbol] = {}

    for v in h.vars:
        if v.kind == "state":
            s = sp.Symbol(v.name, real=True)
            sym_env[v.name] = s
            state_syms[v.name] = s
        elif v.kind == "input":
            sym_env[v.name] = sp.Symbol(v.name, real=True)

    for v in h.vars:
        if v.kind == "param":
            try:
                sym_env[v.name] = _ast_to_sympy(v.init, sym_env, unit_scales)
            except _NonSymbolicError:
                sym_env[v.name] = sp.Symbol(v.name, real=True)

    try:
        H_sym = _ast_to_sympy(h.energy_expr, sym_env, unit_scales)
        der_map = {d.state_name: _ast_to_sympy(d.rhs, sym_env, unit_scales) for d in h.ders}
        # Exact Lie derivative: L_f(H) = sum_i (dH/dx_i) * der(x_i)
        dH_dt = sp.Integer(0)
        for sname, ssym in state_syms.items():
            if sname in der_map:
                dH_dt += sp.diff(H_sym, ssym) * der_map[sname]

        p_in = _ast_to_sympy(bal.in_expr, sym_env, unit_scales)
        p_out = _ast_to_sympy(bal.out_expr, sym_env, unit_scales)
        p_loss = _ast_to_sympy(bal.loss_expr, sym_env, unit_scales)

        residual = sp.simplify(sp.expand(dH_dt - (p_in - p_out - p_loss)))
        # Also try trigsimp for mechanical pendulums/rotors
        if residual != 0:
            residual = sp.trigsimp(residual)

        if residual == 0:
            return ConservationProofResult(
                status="PROVEN_STATIC",
                residual_str="0",
                detail=f"Exact symbolic Lie-derivative proof succeeded: dH/dt - (in - out - loss) == 0 for all states/inputs.",
            )

        # Residual is algebraically non-zero!
        return ConservationProofResult(
            status="DISPROVEN_STATIC",
            residual_str=str(residual),
            detail=f"Physical conservation violated! Symbolic Lie-derivative residual dH/dt - (in - out - loss) = {residual} != 0.",
        )

    except _NonSymbolicError as e:
        return ConservationProofResult(
            status="RUNTIME_MONITORED",
            residual_str="non-symbolic",
            detail=f"Fallback to runtime residual monitoring: {e}.",
        )
