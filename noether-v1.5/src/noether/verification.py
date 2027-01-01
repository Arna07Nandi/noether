"""Phase 3, 4 & v1.5 — Formal Verification Boundary Certificate & Exportable SMT-LIB2 Proofs.

Explicitly separates:
  1. [STATIC-TYPE/SYMBOLIC] — Compile-time type, linear, dimensional, frame & Lie-derivative proofs
  2. [STATIC-SMT]           — Z3 QF_NRA nonlinear algebraic & differential-barrier proofs
  3. [MONITORED-RUNTIME]    — Dynamic assertions, balance residuals, and UNKNOWN/UNSUPPORTED fallbacks
  4. [ASSUMED]              — Explicit modeling/floating-point assumptions
  5. [OUT OF SCOPE]         — Properties outside Noether v1.5's verification boundary
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class VerificationReport:
    file: str
    proven_static: List[str] = field(default_factory=list)
    proven_smt: List[str] = field(default_factory=list)
    monitored_runtime: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    smt_obligations: List[Dict[str, Any]] = field(default_factory=list)
    assumed: List[str] = field(default_factory=lambda: [
        "IEEE-754 binary64 floating-point arithmetic without -ffast-math.",
        "Physical parameters (`param`) accurately model real hardware.",
        "SMT proofs hold over ideal mathematical reals R (not finite-precision rounding).",
        "Explicit step size `dt` lies inside integrator stability region (unless using A-stable `implicit_midpoint` or L-stable `radau` / `radau_adaptive`).",
    ])
    out_of_scope: List[str] = field(default_factory=lambda: [
        "Automatic Zeno-behavior detection for arbitrary nonlinear/event-driven hybrid systems (undecidable).",
        "Hardware worst-case execution time (WCET) on speculative out-of-order CPUs.",
        "Continuous inter-sample excursions strictly between discrete integration steps.",
    ])

    def to_dict(self) -> Dict[str, Any]:
        return {
            "noether_version": "1.5.0",
            "file": self.file,
            "proven_static": list(self.proven_static),
            "proven_smt": list(self.proven_smt),
            "monitored_runtime": list(self.monitored_runtime),
            "warnings": list(self.warnings),
            "assumed": list(self.assumed),
            "out_of_scope": list(self.out_of_scope),
            "smt_obligations": [
                {
                    "id": ob.get("id", f"obligation_{i + 1:02d}"),
                    "property": ob.get("property", ""),
                    "status": ob.get("status", ""),
                    "logic": ob.get("logic", "QF_NRA"),
                    "solver": ob.get("solver", ""),
                    "elapsed_ms": ob.get("elapsed_ms", 0.0),
                    "smt2_bytes": len(ob.get("smt2", "").encode("utf-8")),
                }
                for i, ob in enumerate(self.smt_obligations)
            ],
        }

    def format_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    def format_text(self) -> str:
        lines = [f"=== Noether v1.5.0 Verification Boundary Certificate :: {self.file} ==="]
        lines.append("\n[1] PROVEN STATICALLY (Type System & Exact Symbolic Algebra):")
        for item in self.proven_static:
            lines.append(f"  [PASS-SYM] {item}")
        lines.append("\n[2] PROVEN VIA SMT (Z3 QF_NRA Nonlinear Reals / Differential Barriers):")
        if self.proven_smt:
            for item in self.proven_smt:
                lines.append(f"  [PASS-SMT] {item}")
        else:
            lines.append("  (none)")
        lines.append("\n[3] MONITORED AT RUNTIME (Dynamic Checks Emitted in Binary):")
        if self.monitored_runtime:
            for item in self.monitored_runtime:
                lines.append(f"  [MON-RT]   {item}")
        else:
            lines.append("  (none)")
        if self.warnings:
            lines.append("\n[!] COMPILER WARNINGS:")
            for w in self.warnings:
                lines.append(f"  [WARN]     {w}")
        lines.append("\n[4] ASSUMED (Not Verified by Compiler):")
        for item in self.assumed:
            lines.append(f"  [ASM]      {item}")
        lines.append("\n[5] OUT OF SCOPE (Outside Noether v1.5.0 Verification Boundary):")
        for item in self.out_of_scope:
            lines.append(f"  [N/A]      {item}")
        return "\n".join(lines)
