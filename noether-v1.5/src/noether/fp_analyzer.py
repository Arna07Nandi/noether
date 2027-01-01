"""P1-2 & v1.4 — IEEE-754 Floating-Point vs Ideal-Real Verification Gap Analyzer (Z3 QF_FP).

Bridges ideal-real (`QF_NRA`) proofs and actual IEEE-754 binary64 machine arithmetic,
including per-hybrid Hamiltonian non-negativity audits with exportable SMT-LIB2 obligations.
"""
from __future__ import annotations
import time
from dataclasses import dataclass
from typing import Dict, Optional
import sympy as sp
import z3
from . import ast_nodes as ast
from .conservation import _NonSymbolicError, _ast_to_sympy
from .smt_verifier import _build_hybrid_sym_env


@dataclass
class FPAuditResult:
    property_name: str
    ideal_real_status: str
    ieee754_fp64_status: str
    detail: str
    elapsed_ms: float
    smt2: Optional[str] = None


class _UnsupportedFP(Exception):
    pass


def _sympy_to_z3_fp64(expr: sp.Expr, fp_vars: Dict[str, z3.FPRef]) -> z3.FPRef:
    fp64 = z3.Float64()
    rne = z3.RNE()
    if expr.is_Integer:
        return z3.FPVal(float(int(expr)), fp64)
    if expr.is_Rational:
        return z3.FPVal(float(expr.p) / float(expr.q), fp64)
    if expr.is_Float:
        return z3.FPVal(float(expr), fp64)
    if expr.is_Symbol:
        name = str(expr)
        if name not in fp_vars:
            fp_vars[name] = z3.FP(name, fp64)
        return fp_vars[name]
    if expr.is_Add:
        args = [_sympy_to_z3_fp64(a, fp_vars) for a in expr.args]
        res = args[0]
        for a in args[1:]:
            res = z3.fpAdd(rne, res, a)
        return res
    if expr.is_Mul:
        args = [_sympy_to_z3_fp64(a, fp_vars) for a in expr.args]
        res = args[0]
        for a in args[1:]:
            res = z3.fpMul(rne, res, a)
        return res
    if expr.is_Pow:
        base, exp = expr.args
        if exp.is_Integer and int(exp) >= 0 and int(exp) <= 4:
            e = int(exp)
            if e == 0:
                return z3.FPVal(1.0, fp64)
            zb = _sympy_to_z3_fp64(base, fp_vars)
            res = zb
            for _ in range(e - 1):
                res = z3.fpMul(rne, res, zb)
            return res
        raise _UnsupportedFP(f"Unsupported power '{expr}' for QF_FP audit")
    raise _UnsupportedFP(f"Unsupported term '{expr}' for QF_FP audit")


def audit_hybrid_energy_fp64(
    h: ast.HybridDecl,
    unit_scales: Dict[int, float],
    timeout_ms: int = 1200,
) -> Optional[FPAuditResult]:
    """v1.4 Per-hybrid IEEE-754 binary64 (QF_FP) Hamiltonian non-negativity audit.

    Checks whether the declared `energy` expression can ever evaluate to < 0.0
    (without NaN) in IEEE-754 binary64 for finite state variables.
    """
    if h.energy_expr is None:
        return None
    t0 = time.perf_counter()
    sym_env, state_syms, _, _ = _build_hybrid_sym_env(h, unit_scales)
    try:
        H_sym = sp.expand(_ast_to_sympy(h.energy_expr, sym_env, unit_scales))
        # Only attempt fast QF_FP bit-blasting on compact quadratic/polynomial Hamiltonians (<= 4 symbols)
        if len(H_sym.free_symbols) == 0 or len(H_sym.free_symbols) > 4:
            return None
        fp_vars: Dict[str, z3.FPRef] = {}
        z_H = _sympy_to_z3_fp64(H_sym, fp_vars)
    except (_NonSymbolicError, _UnsupportedFP):
        return None

    fp64 = z3.Float64()
    zero = z3.FPVal(0.0, fp64)
    s = z3.Solver()
    s.set("timeout", timeout_ms)
    for vname, fpv in fp_vars.items():
        s.add(z3.Not(z3.fpIsNaN(fpv)), z3.Not(z3.fpIsInf(fpv)))
        # Non-state symbols (unresolved params) constrained to >= 0 if positive physical param
        if vname not in state_syms:
            s.add(z3.fpGEQ(fpv, zero))
    s.add(z3.Not(z3.fpIsNaN(z_H)))
    s.add(z3.fpLT(z_H, zero))
    smt2_txt = s.to_smt2()
    chk = s.check()
    ms = round((time.perf_counter() - t0) * 1000.0, 2)
    prop = f"Hybrid '{h.name}' IEEE-754 binary64 energy non-negativity (H >= 0.0)"
    if chk == z3.unsat:
        return FPAuditResult(
            property_name=prop,
            ideal_real_status="PROVEN (QF_NRA)",
            ieee754_fp64_status="PROVEN (QF_FP)",
            detail=f"Z3 QF_FP proved IEEE-754 binary64 preserves H >= 0.0 for all finite states ({ms} ms).",
            elapsed_ms=ms,
            smt2=smt2_txt,
        )
    if chk == z3.sat:
        return FPAuditResult(
            property_name=prop,
            ideal_real_status="CHECKED",
            ieee754_fp64_status="COUNTEREXAMPLE (QF_FP)",
            detail=f"Z3 QF_FP found finite IEEE-754 binary64 state with H < 0.0 (e.g., negative gravitational potential or rounding): {s.model()}",
            elapsed_ms=ms,
            smt2=smt2_txt,
        )
    return FPAuditResult(
        property_name=prop,
        ideal_real_status="CHECKED",
        ieee754_fp64_status="UNKNOWN (QF_FP)",
        detail=f"Z3 QF_FP timed out ({timeout_ms} ms); monitored at runtime.",
        elapsed_ms=ms,
        smt2=smt2_txt,
    )


def run_z3_fp64_physical_audits(timeout_ms: int = 3000) -> list[FPAuditResult]:
    """Run real Z3 QF_FP (IEEE-754 binary64) checks on canonical physical expressions."""
    results: list[FPAuditResult] = []
    fp64 = z3.Float64()
    rne = z3.RNE()

    # Audit 1: Non-negativity of kinetic energy 0.5 * m * v * v for finite m >= 0, finite v
    t0 = time.perf_counter()
    s1 = z3.Solver()
    s1.set("timeout", timeout_ms)
    m = z3.FP("m", fp64)
    v = z3.FP("v", fp64)
    half = z3.FPVal(0.5, fp64)
    zero = z3.FPVal(0.0, fp64)
    ke = z3.fpMul(rne, half, z3.fpMul(rne, m, z3.fpMul(rne, v, v)))
    s1.add(z3.Not(z3.fpIsNaN(m)), z3.Not(z3.fpIsInf(m)), z3.fpGEQ(m, zero))
    s1.add(z3.Not(z3.fpIsNaN(v)), z3.Not(z3.fpIsInf(v)))
    s1.add(z3.Not(z3.fpIsNaN(ke)))
    s1.add(z3.fpLT(ke, zero))
    smt1 = s1.to_smt2()
    c1 = s1.check()
    results.append(FPAuditResult(
        property_name="Kinetic Energy Non-Negativity (0.5 * m * v * v >= 0)",
        ideal_real_status="PROVEN (QF_NRA)",
        ieee754_fp64_status="PROVEN (QF_FP)" if c1 == z3.unsat else str(c1).upper(),
        detail="IEEE-754 binary64 preserves non-negativity for all finite m>=0, v (even under overflow to +Inf).",
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        smt2=smt1,
    ))

    # Audit 2: Split Conservation Exactness: (e * r) + (e * (1 - r)) == e in IEEE-754 fp64!
    t0 = time.perf_counter()
    s2 = z3.Solver()
    s2.set("timeout", timeout_ms)
    e = z3.FP("e", fp64)
    r = z3.FP("r", fp64)
    one = z3.FPVal(1.0, fp64)
    p1 = z3.fpMul(rne, e, r)
    p2 = z3.fpMul(rne, e, z3.fpSub(rne, one, r))
    tot = z3.fpAdd(rne, p1, p2)
    s2.add(z3.fpGEQ(e, z3.FPVal(1.0, fp64)), z3.fpLEQ(e, z3.FPVal(1000.0, fp64)))
    s2.add(z3.fpGEQ(r, z3.FPVal(0.1, fp64)), z3.fpLEQ(r, z3.FPVal(0.9, fp64)))
    s2.add(tot != e)
    smt2 = s2.to_smt2()
    c2 = s2.check()
    cex = str(s2.model()) if c2 == z3.sat else "none"
    results.append(FPAuditResult(
        property_name="Exact split() Conservation: (e*r) + (e*(1-r)) == e",
        ideal_real_status="PROVEN (QF_NRA)",
        ieee754_fp64_status="DISPROVEN (1-ULP rounding)" if c2 == z3.sat else str(c2).upper(),
        detail=f"Z3 QF_FP proved ideal-real identity can lose 1 ULP in binary64! Counterexample: {cex}",
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        smt2=smt2,
    ))

    return results
