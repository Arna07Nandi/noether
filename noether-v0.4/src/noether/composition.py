"""P0-B — Compositional Physical Contract Verification Engine for Noether v0.4.

Verifies `system` compositions of independently developed `component`s:
1. Port-Hamiltonian effort/flow dimensional compatibility across every `connect a.p1 <-> b.p2`.
2. Port-Hamiltonian Compositional Passivity Theorem: if every part guarantees `passive`,
   their power-conserving Dirac interconnection (e1 = e2, f1 + f2 = 0) is certified passive.
3. Z3 SMT Assume-Guarantee Entailment: for each connection, verifies that upstream guarantees
   entail downstream assumptions over shared interface variables (rejecting invalid compositions
   with a concrete Z3 counterexample BEFORE execution!).
"""
from __future__ import annotations
import time
from dataclasses import dataclass
from typing import Dict, List, Set, Tuple
import sympy as sp
import z3
from . import ast_nodes as ast
from .diagnostics import NoetherError
from .dimensions import Dimension
from .numerics import collect_free_vars
from .smt_verifier import _UnsupportedSMT, _sympy_to_z3


def _eval_contract_expr_to_sympy(expr: ast.Expr, unit_scales: Dict[int, float]) -> sp.Expr:
    if isinstance(expr, ast.IntLit):
        return sp.Integer(expr.value)
    if isinstance(expr, ast.FloatLit):
        return sp.nsimplify(expr.value, rational=True, tolerance=1e-12)
    if isinstance(expr, ast.VarExpr):
        return sp.Symbol(expr.name, real=True)
    if isinstance(expr, ast.UnitAnnotExpr):
        inner = _eval_contract_expr_to_sympy(expr.expr, unit_scales)
        sc = unit_scales.get(id(expr), 1.0)
        return inner if sc == 1.0 else inner * sp.nsimplify(sc, rational=True, tolerance=1e-12)
    if isinstance(expr, ast.UnaryOp) and expr.op == "-":
        return -_eval_contract_expr_to_sympy(expr.operand, unit_scales)
    if isinstance(expr, ast.BinOp):
        l = _eval_contract_expr_to_sympy(expr.left, unit_scales)
        r = _eval_contract_expr_to_sympy(expr.right, unit_scales)
        if expr.op == "+": return l + r
        if expr.op == "-": return l - r
        if expr.op == "*": return l * r
        if expr.op == "/": return l / r
    raise _UnsupportedSMT(f"Unsupported contract term {type(expr).__name__}")


def _pred_to_z3(expr: ast.Expr, z3_vars: Dict[str, z3.ArithRef], unit_scales: Dict[int, float]) -> z3.BoolRef:
    if isinstance(expr, ast.BinOp):
        if expr.op == "&&":
            return z3.And(_pred_to_z3(expr.left, z3_vars, unit_scales), _pred_to_z3(expr.right, z3_vars, unit_scales))
        if expr.op == "||":
            return z3.Or(_pred_to_z3(expr.left, z3_vars, unit_scales), _pred_to_z3(expr.right, z3_vars, unit_scales))
        if expr.op in ("<=", "<", ">=", ">", "==", "!="):
            ls = _eval_contract_expr_to_sympy(expr.left, unit_scales)
            rs = _eval_contract_expr_to_sympy(expr.right, unit_scales)
            zl = _sympy_to_z3(ls, z3_vars)
            zr = _sympy_to_z3(rs, z3_vars)
            if expr.op == "<=": return zl <= zr
            if expr.op == "<":  return zl < zr
            if expr.op == ">=": return zl >= zr
            if expr.op == ">":  return zl > zr
            if expr.op == "==": return zl == zr
            if expr.op == "!=": return zl != zr
    raise _UnsupportedSMT("Contract predicate must be a polynomial comparison or boolean conjunction")


@dataclass
class CompositionReport:
    system_name: str
    port_checks_passed: int
    compositional_passivity: bool
    assume_guarantee_proven: List[str]
    warnings: List[str]
    elapsed_ms: float


def verify_system_composition(
    sys_decl: ast.SystemDecl,
    components: Dict[str, ast.ComponentDecl],
    ports: Dict[str, Tuple[Dimension, Dimension]],
    unit_scales: Dict[int, float],
    timeout_ms: int = 2000,
) -> CompositionReport:
    t0 = time.perf_counter()
    part_map: Dict[str, ast.ComponentDecl] = {}
    for pt in sys_decl.parts:
        if pt.component_type not in components:
            raise NoetherError("CompositionError", f"System '{sys_decl.name}' part '{pt.name}' refers to undeclared component '{pt.component_type}'", pt.span)
        part_map[pt.name] = components[pt.component_type]

    port_checks = 0
    ag_proven: List[str] = []
    warnings: List[str] = []

    for conn in sys_decl.connections:
        if conn.src_part not in part_map:
            raise NoetherError("CompositionError", f"Undeclared part '{conn.src_part}' in system '{sys_decl.name}'", conn.span)
        if conn.dst_part not in part_map:
            raise NoetherError("CompositionError", f"Undeclared part '{conn.dst_part}' in system '{sys_decl.name}'", conn.span)
        c_src = part_map[conn.src_part]
        c_dst = part_map[conn.dst_part]

        p_src = next((p for p in c_src.ports if p.name == conn.src_port), None)
        p_dst = next((p for p in c_dst.ports if p.name == conn.dst_port), None)
        if p_src is None:
            raise NoetherError("CompositionPortError", f"Component '{c_src.name}' does not expose port '{conn.src_port}'", conn.span)
        if p_dst is None:
            raise NoetherError("CompositionPortError", f"Component '{c_dst.name}' does not expose port '{conn.dst_port}'", conn.span)

        # 1. Power-Conjugate Effort/Flow Compatibility Check
        ed1, fd1 = ports[p_src.port_type]
        ed2, fd2 = ports[p_dst.port_type]
        if ed1 != ed2 or fd1 != fd2:
            raise NoetherError(
                "CompositionPortError",
                f"Incompatible port connection in system '{sys_decl.name}': '{conn.src_part}.{conn.src_port}' ({p_src.port_type}: effort={ed1}, flow={fd1}) <-> '{conn.dst_part}.{conn.dst_port}' ({p_dst.port_type}: effort={ed2}, flow={fd2})",
                conn.span,
                hint="Connected ports must share identical effort and flow dimensions (or be coupled via a transducer/gyrator component).",
            )
        port_checks += 1

        # 2. Z3 SMT Assume-Guarantee Entailment Check (src guarantees |= dst assumptions on shared variables)
        src_g_vars: Set[str] = set()
        for g in c_src.guarantees:
            src_g_vars |= collect_free_vars(g)

        for a_idx, dst_a in enumerate(c_dst.assumptions):
            a_vars = collect_free_vars(dst_a)
            if not (a_vars & src_g_vars):
                continue  # Assumption is internal to dst (e.g., internal param), not constrained by src's interface
            try:
                z3_vars: Dict[str, z3.ArithRef] = {}
                z_guarantees = [_pred_to_z3(g, z3_vars, unit_scales) for g in c_src.guarantees if (collect_free_vars(g) & a_vars)]
                z_assume = _pred_to_z3(dst_a, z3_vars, unit_scales)
                solver = z3.Solver()
                solver.set("timeout", timeout_ms)
                for zg in z_guarantees:
                    solver.add(zg)
                solver.add(z3.Not(z_assume))
                chk = solver.check()
                if chk == z3.unsat:
                    ag_proven.append(
                        f"{conn.src_part}.{conn.src_port} <-> {conn.dst_part}.{conn.dst_port}: '{c_src.name}' guarantees entail '{c_dst.name}' assumption #{a_idx + 1} (Z3 {z3.get_version_string()})"
                    )
                elif chk == z3.sat:
                    cex = str(solver.model())
                    raise NoetherError(
                        "AssumeGuaranteeError",
                        f"Compositional contract violation on '{conn.src_part}.{conn.src_port} <-> {conn.dst_part}.{conn.dst_port}': '{c_src.name}' guarantees do NOT satisfy '{c_dst.name}' assumption #{a_idx + 1}! Z3 counterexample: {cex}",
                        conn.span,
                        hint=f"Tighten '{c_src.name}' guarantees or widen '{c_dst.name}' operating assumptions before connecting.",
                    )
                else:
                    warnings.append(f"Z3 returned UNKNOWN on Assume-Guarantee check for '{conn.src_part} <-> {conn.dst_part}'; NOT certified statically.")
            except _UnsupportedSMT as e:
                warnings.append(f"Assume-Guarantee check skipped ({e}); NOT certified statically.")

    # 3. Port-Hamiltonian Compositional Passivity Theorem
    all_passive = all(c.guarantees_passive for c in part_map.values()) and len(part_map) > 0
    if not all_passive:
        non_p = [f"{pn}:{c.name}" for pn, c in part_map.items() if not c.guarantees_passive]
        warnings.append(f"System '{sys_decl.name}' is NOT certified compositionally passive because parts {non_p} do not guarantee passivity.")

    return CompositionReport(
        system_name=sys_decl.name,
        port_checks_passed=port_checks,
        compositional_passivity=all_passive,
        assume_guarantee_proven=ag_proven,
        warnings=warnings,
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
    )
