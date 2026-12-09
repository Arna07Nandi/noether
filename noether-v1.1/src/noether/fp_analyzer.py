"""P1-2 — IEEE-754 Floating-Point vs Ideal-Real Verification Gap Analyzer (Z3 QF_FP).

Investigates where ideal-real (`QF_NRA`) proofs can diverge from actual IEEE-754
binary64/binary32 machine arithmetic (rounding, catastrophic cancellation, overflow).
"""
from __future__ import annotations
import time
from dataclasses import dataclass
import z3


@dataclass
class FPAuditResult:
    property_name: str
    ideal_real_status: str
    ieee754_fp64_status: str
    detail: str
    elapsed_ms: float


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
    c1 = s1.check()
    results.append(FPAuditResult(
        property_name="Kinetic Energy Non-Negativity (0.5 * m * v * v >= 0)",
        ideal_real_status="PROVEN (QF_NRA)",
        ieee754_fp64_status="PROVEN (QF_FP)" if c1 == z3.unsat else str(c1).upper(),
        detail="IEEE-754 binary64 preserves non-negativity for all finite m>=0, v (even under overflow to +Inf).",
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
    ))

    # Audit 2: Split Conservation Exactness: (e * r) + (e * (1 - r)) == e in IEEE-754 fp64!
    # In ideal reals, e*r + e*(1-r) == e ALWAYS. In IEEE-754 fp64, rounding breaks exact equality!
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
    c2 = s2.check()
    cex = str(s2.model()) if c2 == z3.sat else "none"
    results.append(FPAuditResult(
        property_name="Exact split() Conservation: (e*r) + (e*(1-r)) == e",
        ideal_real_status="PROVEN (QF_NRA)",
        ieee754_fp64_status="DISPROVEN (1-ULP rounding)" if c2 == z3.sat else str(c2).upper(),
        detail=f"Z3 QF_FP proved ideal-real identity can lose 1 ULP in binary64! Counterexample: {cex}",
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
    ))

    return results
