"""Phase 4 — Integrator Structural Compatibility Analyzer for Noether v0.2.

Prevents silent misuse of numerical integrators (e.g., applying Störmer-Verlet
symplectic splitting to non-separable or velocity-damped systems).
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, List, Set
from . import ast_nodes as ast

SUPPORTED_INTEGRATORS = ("rk4", "rk45", "symplectic", "implicit_midpoint", "radau", "radau_adaptive")


def collect_free_vars(expr: ast.Expr) -> Set[str]:
    out: Set[str] = set()
    if isinstance(expr, ast.VarExpr):
        out.add(expr.name)
    elif isinstance(expr, ast.UnitAnnotExpr):
        out |= collect_free_vars(expr.expr)
    elif isinstance(expr, ast.UnaryOp):
        out |= collect_free_vars(expr.operand)
    elif isinstance(expr, ast.BinOp):
        out |= collect_free_vars(expr.left) | collect_free_vars(expr.right)
    elif isinstance(expr, ast.CallExpr):
        for a in expr.args:
            out |= collect_free_vars(a)
    elif isinstance(expr, ast.FieldAccess):
        out |= collect_free_vars(expr.obj)
    return out


@dataclass
class IntegratorCheckResult:
    compatible: bool
    classification: str  # "SEPARABLE_HAMILTONIAN" | "DISSIPATIVE_OR_CONTROLLED" | "GENERAL"
    message: str
    warning: str | None = None


def analyze_integrator_compatibility(h: ast.HybridDecl, method: str) -> IntegratorCheckResult:
    states = [v.name for v in h.vars if v.kind == "state"]
    inputs = {v.name for v in h.vars if v.kind == "input"}
    der_vars: Dict[str, Set[str]] = {d.state_name: collect_free_vars(d.rhs) for d in h.ders}

    # Determine if separable Hamiltonian: even states (q_1..q_k, p_1..p_k),
    # der(q_i) depends only on p (no q), der(p_i) depends only on q (no p, i.e. no velocity damping!)
    is_separable = False
    sep_reason = ""
    if len(states) >= 2 and len(states) % 2 == 0:
        half = len(states) // 2
        q_set = set(states[:half])
        p_set = set(states[half:])
        q_ok = all(len(der_vars.get(q, set()) & q_set) == 0 for q in q_set)
        p_ok = all(len(der_vars.get(p, set()) & p_set) == 0 for p in p_set)
        if q_ok and p_ok:
            is_separable = True
        else:
            if not p_ok:
                sep_reason = f"momentum/velocity derivatives depend on velocity states {sorted(p_set)} (dissipative or non-separable coupling)"
            else:
                sep_reason = f"position derivatives depend on position states {sorted(q_set)} (non-separable)"
    else:
        sep_reason = f"state count is {len(states)} (Störmer-Verlet requires 2k canonical (q, p) state pairs)"

    has_inputs_in_ders = any(len(vs & inputs) > 0 for vs in der_vars.values())
    if is_separable and not has_inputs_in_ders:
        classification = "SEPARABLE_HAMILTONIAN"
    elif has_inputs_in_ders or not is_separable:
        classification = "DISSIPATIVE_OR_CONTROLLED"
    else:
        classification = "GENERAL"

    if method == "symplectic":
        if not is_separable:
            return IntegratorCheckResult(
                compatible=False,
                classification=classification,
                message=f"Integrator 'symplectic' (Störmer-Verlet) is incompatible with hybrid '{h.name}': {sep_reason}. Use 'rk4' or 'implicit_midpoint' instead.",
            )
        warn = None
        if has_inputs_in_ders or h.tick is not None:
            warn = f"Hybrid '{h.name}' has external inputs/discrete ticks; Störmer-Verlet is symplectic between ticks, but total energy changes at discrete control updates."
        return IntegratorCheckResult(
            compatible=True,
            classification=classification,
            message=f"Statically verified separable (q, p) structure for Störmer-Verlet symplectic integration on '{h.name}'.",
            warning=warn,
        )

    if method == "implicit_midpoint":
        return IntegratorCheckResult(
            compatible=True,
            classification=classification,
            message=f"A-stable 2nd-order Implicit Midpoint integrator selected for '{h.name}' (safe for stiff ODEs and quadratic Hamiltonians).",
        )

    if method == "radau":
        return IntegratorCheckResult(
            compatible=True,
            classification=classification,
            message=f"L-stable 2-stage 3rd-order Radau IIA integrator selected for '{h.name}' (stiffly accurate, R(-inf)=0; damps ultra-stiff modes in ODEs and DAEs).",
        )

    if method == "radau_adaptive":
        return IntegratorCheckResult(
            compatible=True,
            classification=classification,
            message=f"Adaptive L-stable Radau IIA(3,2) integrator selected for '{h.name}' (stiffly accurate, L-damped error filter, rtol=1e-6, atol=1e-9).",
        )

    if method == "rk45":
        return IntegratorCheckResult(
            compatible=True,
            classification=classification,
            message=f"Adaptive 5(4) Dormand-Prince (RK45) selected for '{h.name}' (automatic step-size control rtol=1e-6, atol=1e-9).",
        )

    if method == "rk4":
        return IntegratorCheckResult(
            compatible=True,
            classification=classification,
            message=f"4th-order Runge-Kutta (RK4) selected for '{h.name}' (explicit; requires step size dt inside absolute stability region).",
        )

    return IntegratorCheckResult(
        compatible=False,
        classification=classification,
        message=f"Unknown integrator '{method}'. Supported integrators: {', '.join(SUPPORTED_INTEGRATORS)}.",
    )
