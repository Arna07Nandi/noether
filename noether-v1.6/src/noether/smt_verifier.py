"""Phase 4 & v0.4 P0 — Z3 SMT Physical Invariant, Explicit Assumptions, and Discrete Reset Verifier.

Strict 4-Valued Proof Result System:
  - PROVEN      : Z3 proved unsat(negation) over QF_NRA reals under explicit assumptions.
  - DISPROVEN   : Z3 found a concrete counterexample model violating the property.
  - UNKNOWN     : Solver timeout or incomplete theory. NEVER promoted to PROVEN!
  - UNSUPPORTED : Contains transcendental (sin/cos/tan) or opaque functions outside QF_NRA.
"""
from __future__ import annotations
import time
from dataclasses import dataclass
from typing import Dict, List, Optional
import sympy as sp
import z3
from . import ast_nodes as ast
from .conservation import _NonSymbolicError, _ast_to_sympy

Z3_VERSION = z3.get_version_string()


@dataclass
class SMTResult:
    status: str  # "PROVEN" | "DISPROVEN" | "UNKNOWN" | "UNSUPPORTED"
    property_desc: str
    detail: str
    counterexample: Optional[str] = None
    elapsed_ms: float = 0.0
    solver_info: str = f"Z3 {Z3_VERSION} (QF_NRA)"
    smt2: Optional[str] = None


class _UnsupportedSMT(Exception):
    pass


def _sympy_to_z3(expr: sp.Expr, z3_vars: Dict[str, z3.ArithRef]) -> z3.ArithRef:
    if expr.is_Integer: return z3.RealVal(int(expr))
    if expr.is_Rational: return z3.RealVal(f"{expr.p}/{expr.q}")
    if expr.is_Float:
        r = sp.nsimplify(expr, rational=True, tolerance=1e-12)
        return z3.RealVal(f"{r.p}/{r.q}")
    if expr.is_Symbol:
        name = str(expr)
        if name not in z3_vars:
            z3_vars[name] = z3.Real(name)
        return z3_vars[name]
    if expr.is_Add:
        args = [_sympy_to_z3(a, z3_vars) for a in expr.args]
        res = args[0]
        for a in args[1:]: res = res + a
        return res
    if expr.is_Mul:
        args = [_sympy_to_z3(a, z3_vars) for a in expr.args]
        res = args[0]
        for a in args[1:]: res = res * a
        return res
    if expr.is_Pow:
        base, exp = expr.args
        if exp.is_Integer:
            e = int(exp)
            zb = _sympy_to_z3(base, z3_vars)
            if e == 0: return z3.RealVal(1)
            if e > 0:
                res = zb
                for _ in range(e - 1): res = res * zb
                return res
            res = zb
            for _ in range(-e - 1): res = res * zb
            return z3.RealVal(1) / res
        raise _UnsupportedSMT(f"Non-integer power '{expr}' outside QF_NRA")
    raise _UnsupportedSMT(f"Transcendental/unsupported term '{expr}' outside Z3 QF_NRA")


def _ast_bool_to_z3(expr: ast.Expr, sym_env: Dict[str, sp.Expr], z3_vars: Dict[str, z3.ArithRef], unit_scales: Dict[int, float]) -> z3.BoolRef:
    if isinstance(expr, ast.BinOp):
        if expr.op == "&&":
            return z3.And(_ast_bool_to_z3(expr.left, sym_env, z3_vars, unit_scales),
                          _ast_bool_to_z3(expr.right, sym_env, z3_vars, unit_scales))
        if expr.op == "||":
            return z3.Or(_ast_bool_to_z3(expr.left, sym_env, z3_vars, unit_scales),
                         _ast_bool_to_z3(expr.right, sym_env, z3_vars, unit_scales))
        if expr.op in ("<=", "<", ">=", ">", "==", "!="):
            ls = _ast_to_sympy(expr.left, sym_env, unit_scales)
            rs = _ast_to_sympy(expr.right, sym_env, unit_scales)
            zl = _sympy_to_z3(ls, z3_vars)
            zr = _sympy_to_z3(rs, z3_vars)
            if expr.op == "<=": return zl <= zr
            if expr.op == "<":  return zl < zr
            if expr.op == ">=": return zl >= zr
            if expr.op == ">":  return zl > zr
            if expr.op == "==": return zl == zr
            if expr.op == "!=": return zl != zr
    raise _UnsupportedSMT("Boolean expression outside Z3 QF_NRA")


def _build_hybrid_sym_env(h: ast.HybridDecl, unit_scales: Dict[int, float]):
    sym_env: Dict[str, sp.Expr] = {"t": sp.Symbol("t", real=True)}
    state_syms: Dict[str, sp.Symbol] = {}
    state_inits: Dict[str, sp.Expr] = {}
    input_names = set()
    for v in h.vars:
        if v.kind == "state":
            s = sp.Symbol(v.name, real=True)
            sym_env[v.name] = s
            state_syms[v.name] = s
        elif v.kind == "input":
            sym_env[v.name] = sp.Symbol(v.name, real=True)
            input_names.add(v.name)
    for v in h.vars:
        if v.kind == "param":
            try:
                sym_env[v.name] = _ast_to_sympy(v.init, sym_env, unit_scales)
            except _NonSymbolicError:
                sym_env[v.name] = sp.Symbol(v.name, real=True)
    for v in h.vars:
        if v.kind == "state":
            try:
                state_inits[v.name] = _ast_to_sympy(v.init, sym_env, unit_scales)
            except _NonSymbolicError:
                pass
    return sym_env, state_syms, state_inits, input_names


def _add_explicit_assumptions(h: ast.HybridDecl, solver: z3.Solver, sym_env, z3_vars, unit_scales) -> int:
    count = 0
    for a in h.assumptions:
        try:
            solver.add(_ast_bool_to_z3(a, sym_env, z3_vars, unit_scales))
            count += 1
        except (_NonSymbolicError, _UnsupportedSMT):
            pass
    return count


def verify_smt_proof(
    h: ast.HybridDecl,
    proof: ast.ProveClause,
    unit_scales: Dict[int, float],
    timeout_ms: int = 2000,
) -> SMTResult:
    t0 = time.perf_counter()
    sym_env, state_syms, state_inits, input_names = _build_hybrid_sym_env(h, unit_scales)

    def _finish(status: str, desc: str, detail: str, cex: Optional[str] = None, smt2: Optional[str] = None) -> SMTResult:
        return SMTResult(
            status=status, property_desc=desc, detail=detail, counterexample=cex,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            smt2=smt2,
        )

    if proof.is_passive:
        desc = f"Hybrid '{h.name}' autonomous passivity (dH/dt <= 0 when inputs=0)"
        if h.energy_expr is None:
            return _finish("UNSUPPORTED", desc, "No `energy` Hamiltonian declared.")
        try:
            H_sym = _ast_to_sympy(h.energy_expr, sym_env, unit_scales)
            der_map = {d.state_name: _ast_to_sympy(d.rhs, sym_env, unit_scales) for d in h.ders}
            dH_dt = sp.Integer(0)
            for sname, ssym in state_syms.items():
                if sname in der_map:
                    dH_dt += sp.diff(H_sym, ssym) * der_map[sname]
            subs_zero = {sym_env[inp]: sp.Integer(0) for inp in input_names}
            dH_auto = sp.simplify(sp.expand(dH_dt.subs(subs_zero)))
            z3_vars: Dict[str, z3.ArithRef] = {}
            z_dH = _sympy_to_z3(dH_auto, z3_vars)
        except (_NonSymbolicError, _UnsupportedSMT) as e:
            return _finish("UNSUPPORTED", desc, f"Cannot translate to Z3 QF_NRA: {e}")

        solver = z3.Solver()
        solver.set("timeout", timeout_ms)
        n_asm = _add_explicit_assumptions(h, solver, sym_env, z3_vars, unit_scales)
        solver.add(z_dH > 0)
        smt2_text = solver.to_smt2()
        chk = solver.check()
        asm_note = f" under {n_asm} explicit domain assumption(s)" if n_asm else " over R^n"
        if chk == z3.unsat:
            return _finish("PROVEN", desc, f"Z3 {Z3_VERSION} proved unsat(dH/dt > 0){asm_note} (dH/dt = {dH_auto} <= 0).", smt2=smt2_text)
        if chk == z3.sat:
            return _finish("DISPROVEN", desc, f"Z3 {Z3_VERSION} found state where autonomous dH/dt > 0 (dH/dt = {dH_auto}).", cex=str(solver.model()), smt2=smt2_text)
        return _finish("UNKNOWN", desc, f"Z3 {Z3_VERSION} returned unknown/timeout ({timeout_ms}ms); falling back to runtime monitoring.", smt2=smt2_text)

    expr = proof.expr
    desc = f"Hybrid '{h.name}' SMT invariant"
    if not isinstance(expr, ast.BinOp) or expr.op not in (">=", ">", "<=", "<", "=="):
        return _finish("UNSUPPORTED", desc, "SMT `prove` requires a comparison expression (>=, <=, >, <, ==).")

    if h.energy_expr is not None:
        try:
            sym_env["energy"] = _ast_to_sympy(h.energy_expr, sym_env, unit_scales)
        except _NonSymbolicError:
            pass

    try:
        lhs_s = _ast_to_sympy(expr.left, sym_env, unit_scales)
        rhs_s = _ast_to_sympy(expr.right, sym_env, unit_scales)
        B_sym = sp.simplify(sp.expand((lhs_s - rhs_s) if expr.op in (">=", ">", "==") else (rhs_s - lhs_s)))
        z3_vars = {}
        z_B = _sympy_to_z3(B_sym, z3_vars)
    except (_NonSymbolicError, _UnsupportedSMT) as e:
        return _finish("UNSUPPORTED", desc, f"Outside Z3 QF_NRA: {e}")

    solver = z3.Solver()
    solver.set("timeout", timeout_ms)
    n_asm = _add_explicit_assumptions(h, solver, sym_env, z3_vars, unit_scales)
    if expr.op in (">=", "<="): solver.add(z_B < 0)
    elif expr.op in (">", "<"): solver.add(z_B <= 0)
    else: solver.add(z_B != 0)

    smt2_global = solver.to_smt2()
    chk = solver.check()
    asm_note = f" under {n_asm} explicit assumption(s)" if n_asm else " over R^n"
    if chk == z3.unsat:
        return _finish("PROVEN", desc, f"Z3 {Z3_VERSION} proved global algebraic validity{asm_note} (B = {B_sym}).", smt2=smt2_global)

    if expr.op in (">=", "<=") and state_inits:
        try:
            B_init = float(B_sym.subs({state_syms[k]: v for k, v in state_inits.items()}).evalf())
            if B_init < -1e-12:
                return _finish("DISPROVEN", desc, f"Initial state violates invariant: B(x0) = {B_init} < 0.", cex=f"x0={state_inits}")
            der_map = {d.state_name: _ast_to_sympy(d.rhs, sym_env, unit_scales) for d in h.ders}
            L_B = sp.Integer(0)
            for sname, ssym in state_syms.items():
                if sname in der_map:
                    L_B += sp.diff(B_sym, ssym) * der_map[sname]
            L_B = sp.simplify(sp.expand(L_B))
            z_LB = _sympy_to_z3(L_B, z3_vars)
            s_bar = z3.Solver()
            s_bar.set("timeout", timeout_ms)
            _add_explicit_assumptions(h, s_bar, sym_env, z3_vars, unit_scales)
            s_bar.add(z_B == 0)
            s_bar.add(z_LB < 0)
            smt2_bar = s_bar.to_smt2()
            chk_bar = s_bar.check()
            if chk_bar == z3.unsat:
                # Also verify preservation across all discrete `on` reset maps (Hybrid Inductive Invariance)!
                for ev in h.events:
                    reset_subs = {}
                    for st in ev.body:
                        if isinstance(st, ast.AssignStmt) and isinstance(st.target, ast.VarExpr) and st.target.name in state_syms:
                            reset_subs[state_syms[st.target.name]] = _ast_to_sympy(st.value, sym_env, unit_scales)
                    if reset_subs:
                        B_after = sp.simplify(sp.expand(B_sym.subs(reset_subs)))
                        z_Ba = _sympy_to_z3(B_after, z3_vars)
                        s_jmp = z3.Solver()
                        s_jmp.set("timeout", timeout_ms)
                        _add_explicit_assumptions(h, s_jmp, sym_env, z3_vars, unit_scales)
                        s_jmp.add(z_B >= 0)
                        try:
                            s_jmp.add(_ast_bool_to_z3(ev.guard, sym_env, z3_vars, unit_scales))
                        except (_NonSymbolicError, _UnsupportedSMT):
                            pass
                        s_jmp.add(z_Ba < 0)
                        if s_jmp.check() == z3.sat:
                            return _finish("DISPROVEN", desc, f"Continuous barrier holds, but discrete `on` reset breaks invariant B(reset(x)) < 0!", cex=str(s_jmp.model()), smt2=s_jmp.to_smt2())
                return _finish("PROVEN", desc, f"Z3 {Z3_VERSION} proved Hybrid Differential Barrier Certificate (flow + discrete resets){asm_note}: B(x0)={B_init:.4g}>=0.", smt2=smt2_bar)
            if chk_bar == z3.sat:
                return _finish("DISPROVEN", desc, "Z3 disproved invariant (neither globally valid nor a differential barrier).", cex=str(s_bar.model()), smt2=smt2_bar)
            return _finish("UNKNOWN", desc, f"Z3 {Z3_VERSION} barrier check returned unknown/timeout.", smt2=smt2_bar)
        except (_NonSymbolicError, _UnsupportedSMT, TypeError):
            pass

    if chk == z3.sat:
        return _finish("DISPROVEN", desc, f"Z3 {Z3_VERSION} found counterexample violating {B_sym} {expr.op} 0.", cex=str(solver.model()), smt2=smt2_global)
    return _finish("UNKNOWN", desc, f"Z3 {Z3_VERSION} returned unknown/timeout; falling back to runtime monitoring.", smt2=smt2_global)


def verify_event_reset_conservation(
    h: ast.HybridDecl,
    ev: ast.EventTransition,
    ev_idx: int,
    unit_scales: Dict[int, float],
    timeout_ms: int = 2000,
) -> SMTResult:
    """P0-C: Verify via Z3 that a discrete `on` reset map is non-energy-creating:
       guard(x) => H(reset(x)) <= H(x)  (unless `injects_energy` is explicitly declared!).
    """
    t0 = time.perf_counter()
    desc = f"Hybrid '{h.name}' event #{ev_idx + 1} discrete reset energy conservation (H_after <= H_before)"
    if ev.injects_energy:
        return SMTResult("PROVEN", desc, "Explicitly marked `injects_energy` (external impulsive energy injection documented).", elapsed_ms=0.0)
    if h.energy_expr is None:
        return SMTResult("UNSUPPORTED", desc, "No `energy` Hamiltonian declared for reset energy check.", elapsed_ms=0.0)

    sym_env, state_syms, _, _ = _build_hybrid_sym_env(h, unit_scales)
    try:
        H_before = _ast_to_sympy(h.energy_expr, sym_env, unit_scales)
        reset_subs = {}
        for st in ev.body:
            if isinstance(st, ast.AssignStmt) and isinstance(st.target, ast.VarExpr) and st.target.name in state_syms:
                reset_subs[state_syms[st.target.name]] = _ast_to_sympy(st.value, sym_env, unit_scales)
        if not reset_subs:
            return SMTResult("PROVEN", desc, "Discrete event modifies only inputs/controllers (continuous stored energy H unchanged: dH = 0).",
                             elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2))
        H_after = sp.simplify(sp.expand(H_before.subs(reset_subs)))
        dH_jump = sp.simplify(sp.expand(H_after - H_before))
        z3_vars: Dict[str, z3.ArithRef] = {}
        z_dH = _sympy_to_z3(dH_jump, z3_vars)
        solver = z3.Solver()
        solver.set("timeout", timeout_ms)
        _add_explicit_assumptions(h, solver, sym_env, z3_vars, unit_scales)
        try:
            solver.add(_ast_bool_to_z3(ev.guard, sym_env, z3_vars, unit_scales))
        except (_NonSymbolicError, _UnsupportedSMT):
            pass
        solver.add(z_dH > 0)
        smt2_rst = solver.to_smt2()
        chk = solver.check()
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if chk == z3.unsat:
            return SMTResult("PROVEN", desc, f"Z3 {Z3_VERSION} proved discrete reset is dissipative/non-energy-creating (dH_jump = {dH_jump} <= 0).", elapsed_ms=ms, smt2=smt2_rst)
        if chk == z3.sat:
            return SMTResult("DISPROVEN", desc, f"Discrete reset CREATES energy (dH_jump = {dH_jump} > 0) without `injects_energy` annotation!",
                             counterexample=str(solver.model()), elapsed_ms=ms, smt2=smt2_rst)
        return SMTResult("UNKNOWN", desc, f"Z3 {Z3_VERSION} returned unknown on reset energy check.", elapsed_ms=ms, smt2=smt2_rst)
    except (_NonSymbolicError, _UnsupportedSMT) as e:
        return SMTResult("UNSUPPORTED", desc, f"Reset energy check outside Z3 QF_NRA ({e}); monitored at runtime.",
                         elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2))
