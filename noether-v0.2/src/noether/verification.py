"""Phase 3 — Formal Verification Boundary Report for Noether v0.2.

Explicitly separates:
  1. [PROVEN STATICALLY]    — Compile-time decidable type/algebraic/symbolic proofs
  2. [MONITORED AT RUNTIME] — Dynamic assertions, residual checks, bounds checks
  3. [ASSUMED]              — Explicit modeling/hardware assumptions
  4. [OUT OF SCOPE]         — Properties Noether does NOT verify
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import List


@dataclass
class VerificationReport:
    file: str
    proven_static: List[str] = field(default_factory=list)
    monitored_runtime: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    assumed: List[str] = field(default_factory=lambda: [
        "IEEE-754 double-precision floating-point arithmetic without -ffast-math.",
        "Physical parameters (`param`) accurately model the real hardware.",
        "Explicit step size `dt` lies within integrator stability region (unless using A-stable `implicit_midpoint`).",
    ])
    out_of_scope: List[str] = field(default_factory=lambda: [
        "Automatic Zeno-behavior detection for arbitrary nonlinear hybrid systems (undecidable).",
        "Hardware worst-case execution time (WCET) on speculative out-of-order CPUs.",
        "Continuous inter-sample excursions strictly between discrete integration steps.",
    ])

    def format_text(self) -> str:
        lines = [f"=== Noether v0.2 Verification Boundary Certificate :: {self.file} ==="]
        lines.append("\n[1] PROVEN STATICALLY (Compile-Time Guarantees):")
        for item in self.proven_static:
            lines.append(f"  [PASS] {item}")
        lines.append("\n[2] MONITORED AT RUNTIME (Dynamic Checks Emitted in Binary):")
        if self.monitored_runtime:
            for item in self.monitored_runtime:
                lines.append(f"  [MON]  {item}")
        else:
            lines.append("  (none)")
        if self.warnings:
            lines.append("\n[!] COMPILER WARNINGS:")
            for w in self.warnings:
                lines.append(f"  [WARN] {w}")
        lines.append("\n[3] ASSUMED (Not Verified by Compiler):")
        for item in self.assumed:
            lines.append(f"  [ASM]  {item}")
        lines.append("\n[4] OUT OF SCOPE (Outside Noether v0.2 Verification Boundary):")
        for item in self.out_of_scope:
            lines.append(f"  [N/A]  {item}")
        return "\n".join(lines)
