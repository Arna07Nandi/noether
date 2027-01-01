"""Compile-time SI Dimensional Algebra and Power-Conjugate Verification for Noether."""
from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Dict, Tuple

# 8-tuple exponent vector: (m, kg, s, A, K, mol, cd, rad)
BASE_NAMES = ("m", "kg", "s", "A", "K", "mol", "cd", "rad")


@dataclass(frozen=True)
class Dimension:
    exps: Tuple[int, int, int, int, int, int, int, int] = (0, 0, 0, 0, 0, 0, 0, 0)

    def __mul__(self, other: Dimension) -> Dimension:
        return Dimension(tuple(a + b for a, b in zip(self.exps, other.exps)))

    def __truediv__(self, other: Dimension) -> Dimension:
        return Dimension(tuple(a - b for a, b in zip(self.exps, other.exps)))

    def __pow__(self, n: int) -> Dimension:
        return Dimension(tuple(a * n for a in self.exps))

    def sqrt(self) -> Dimension | None:
        if any(e % 2 != 0 for e in self.exps):
            return None
        return Dimension(tuple(e // 2 for e in self.exps))

    def is_dimensionless(self) -> bool:
        return all(e == 0 for e in self.exps)

    def without_rad(self) -> Dimension:
        return Dimension(self.exps[:7] + (0,))

    def pretty(self) -> str:
        if self.is_dimensionless():
            return "1"
        if self in _PRETTY_ALIASES:
            return _PRETTY_ALIASES[self]
        num = []
        den = []
        for name, e in zip(BASE_NAMES, self.exps):
            if e > 0:
                num.append(name if e == 1 else f"{name}^{e}")
            elif e < 0:
                den.append(name if e == -1 else f"{name}^{-e}")
        num_str = "*".join(num) if num else "1"
        if not den:
            return num_str
        den_str = "*".join(den)
        if len(den) > 1:
            return f"{num_str}/({den_str})"
        return f"{num_str}/{den_str}"

    def __str__(self) -> str:
        return self.pretty()


DIM_ONE = Dimension((0, 0, 0, 0, 0, 0, 0, 0))
DIM_M   = Dimension((1, 0, 0, 0, 0, 0, 0, 0))
DIM_KG  = Dimension((0, 1, 0, 0, 0, 0, 0, 0))
DIM_S   = Dimension((0, 0, 1, 0, 0, 0, 0, 0))
DIM_A   = Dimension((0, 0, 0, 1, 0, 0, 0, 0))
DIM_K   = Dimension((0, 0, 0, 0, 1, 0, 0, 0))
DIM_MOL = Dimension((0, 0, 0, 0, 0, 1, 0, 0))
DIM_CD  = Dimension((0, 0, 0, 0, 0, 0, 1, 0))
DIM_RAD = Dimension((0, 0, 0, 0, 0, 0, 0, 1))

# Derived SI Dimensions
DIM_HZ  = DIM_ONE / DIM_S
DIM_VEL = DIM_M / DIM_S
DIM_ACC = DIM_M / (DIM_S ** 2)
DIM_N   = DIM_KG * DIM_M / (DIM_S ** 2)
DIM_J   = DIM_N * DIM_M
DIM_W   = DIM_J / DIM_S
DIM_C   = DIM_A * DIM_S
DIM_V   = DIM_W / DIM_A
DIM_OHM = DIM_V / DIM_A
DIM_PA  = DIM_N / (DIM_M ** 2)
DIM_F   = DIM_C / DIM_V
DIM_H   = DIM_V * DIM_S / DIM_A
DIM_OMEGA = DIM_RAD / DIM_S
DIM_ALPHA = DIM_RAD / (DIM_S ** 2)

_PRETTY_ALIASES: Dict[Dimension, str] = {
    DIM_N: "N (kg*m/s^2)",
    DIM_J: "J (kg*m^2/s^2)",
    DIM_W: "W (kg*m^2/s^3)",
    DIM_V: "V (kg*m^2/(s^3*A))",
    DIM_OHM: "Ohm (kg*m^2/(s^3*A^2))",
    DIM_C: "C (A*s)",
    DIM_PA: "Pa (kg/(m*s^2))",
    DIM_HZ: "Hz (1/s)",
    DIM_F: "F (s^4*A^2/(kg*m^2))",
    DIM_H: "H (kg*m^2/(s^2*A^2))",
}


@dataclass(frozen=True)
class UnitSpec:
    dim: Dimension
    scale: float = 1.0  # Multiplier to convert into canonical SI base units


UNIT_TABLE: Dict[str, UnitSpec] = {
    # Base SI
    "m":   UnitSpec(DIM_M, 1.0),
    "kg":  UnitSpec(DIM_KG, 1.0),
    "s":   UnitSpec(DIM_S, 1.0),
    "A":   UnitSpec(DIM_A, 1.0),
    "K":   UnitSpec(DIM_K, 1.0),
    "mol": UnitSpec(DIM_MOL, 1.0),
    "cd":  UnitSpec(DIM_CD, 1.0),
    "rad": UnitSpec(DIM_RAD, 1.0),
    # Scaled Length / Mass / Time / Angle
    "mm":  UnitSpec(DIM_M, 1e-3),
    "cm":  UnitSpec(DIM_M, 1e-2),
    "km":  UnitSpec(DIM_M, 1e3),
    "g":   UnitSpec(DIM_KG, 1e-3),
    "ms":  UnitSpec(DIM_S, 1e-3),
    "us":  UnitSpec(DIM_S, 1e-6),
    "min": UnitSpec(DIM_S, 60.0),
    "hr":  UnitSpec(DIM_S, 3600.0),
    "deg": UnitSpec(DIM_RAD, math.pi / 180.0),
    # Derived SI + Prefixes
    "Hz":  UnitSpec(DIM_HZ, 1.0),
    "kHz": UnitSpec(DIM_HZ, 1e3),
    "N":   UnitSpec(DIM_N, 1.0),
    "kN":  UnitSpec(DIM_N, 1e3),
    "J":   UnitSpec(DIM_J, 1.0),
    "kJ":  UnitSpec(DIM_J, 1e3),
    "W":   UnitSpec(DIM_W, 1.0),
    "mW":  UnitSpec(DIM_W, 1e-3),
    "kW":  UnitSpec(DIM_W, 1e3),
    "C":   UnitSpec(DIM_C, 1.0),
    "V":   UnitSpec(DIM_V, 1.0),
    "mV":  UnitSpec(DIM_V, 1e-3),
    "mA":  UnitSpec(DIM_A, 1e-3),
    "Ohm": UnitSpec(DIM_OHM, 1.0),
    "kOhm": UnitSpec(DIM_OHM, 1e3),
    "Pa":  UnitSpec(DIM_PA, 1.0),
    "kPa": UnitSpec(DIM_PA, 1e3),
    "MPa": UnitSpec(DIM_PA, 1e6),
    "F":   UnitSpec(DIM_F, 1.0),
    "uF":  UnitSpec(DIM_F, 1e-6),
    "H":   UnitSpec(DIM_H, 1.0),
    "mH":  UnitSpec(DIM_H, 1e-3),
    # Imperial (explicitly scaled to SI at compile time to prevent Mars Climate Orbiter bugs!)
    "ft":  UnitSpec(DIM_M, 0.3048),
    "in":  UnitSpec(DIM_M, 0.0254),
    "lbf": UnitSpec(DIM_N, 4.4482216152605),
}


def is_power_conjugate(effort: Dimension, flow: Dimension) -> bool:
    """Port-Hamiltonian check: effort * flow must equal Power (W = kg*m^2/s^3).
    Treats `rad` as dimensionless angle so Rotational (N*m, rad/s) -> W is valid!
    """
    prod = (effort * flow).without_rad()
    return prod == DIM_W
