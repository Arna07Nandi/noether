"""Static Type, Rational SI Dimensional, 3D SO(3) Frame, Port-Conjugacy,
Linear Conservation, Symbolic Lie-Derivative Balance, and Integrator Compatibility Checker (v0.2)."""
from __future__ import annotations
import copy
from dataclasses import dataclass
from fractions import Fraction
from typing import Dict, List, Optional, Set, Tuple
from . import ast_nodes as ast
from .conservation import ConservationProofResult, verify_hybrid_balance
from .diagnostics import NoetherError, Span
from .dimensions import (
    DIM_J, DIM_M, DIM_ONE, DIM_RAD, DIM_S, DIM_W,
    Dimension, UNIT_TABLE, is_power_conjugate,
)
from .numerics import analyze_integrator_compatibility
from .composition import CompositionReport, verify_system_composition
from .dae_solver import DAEAnalysisResult, analyze_hybrid_dae
from .jacobian import AnalyticalJacobianResult, synthesize_analytical_jacobian
from .smt_verifier import SMTResult, verify_event_reset_conservation, verify_smt_proof
from .fp_analyzer import audit_hybrid_energy_fp64
from .verification import VerificationReport


@dataclass(frozen=True)
class NType:
    pass

@dataclass(frozen=True)
class PrimType(NType):
    name: str
    def __str__(self) -> str: return self.name

@dataclass(frozen=True)
class QuantityType(NType):
    dim: Dimension
    def __str__(self) -> str: return f"Quantity<{self.dim}>"

@dataclass(frozen=True)
class Vec3Type(NType):
    dim: Dimension
    frame: str
    def __str__(self) -> str: return f"Vec3<{self.dim}, {self.frame}>"

@dataclass(frozen=True)
class TransformType(NType):
    from_frame: str
    to_frame: str
    def __str__(self) -> str: return f"Transform<{self.from_frame} -> {self.to_frame}>"

@dataclass(frozen=True)
class ConservedType(NType):
    dim: Dimension
    def __str__(self) -> str: return f"conserved<{self.dim}>"

@dataclass(frozen=True)
class Tuple2Type(NType):
    first: NType
    second: NType
    def __str__(self) -> str: return f"({self.first}, {self.second})"

@dataclass(frozen=True)
class ResultType(NType):
    ok_type: NType
    err_type: NType
    def __str__(self) -> str: return f"Result<{self.ok_type}, {self.err_type}>"

@dataclass(frozen=True)
class ListType(NType):
    elem_type: NType
    fixed_len: Optional[int] = None
    def __str__(self) -> str:
        if self.fixed_len is not None:
            return f"[{self.elem_type}; {self.fixed_len}]"
        return f"[{self.elem_type}]"

@dataclass(frozen=True)
class StructType(NType):
    name: str
    def __str__(self) -> str: return self.name

@dataclass(frozen=True)
class AnyType(NType):
    def __str__(self) -> str: return "any"


T_F64  = PrimType("f64")
T_I64  = PrimType("i64")
T_BOOL = PrimType("bool")
T_STR  = PrimType("str")
T_VOID = PrimType("void")
T_QUAT = PrimType("Quat")
T_ANY  = AnyType()


def types_compatible(expected: NType, actual: NType) -> bool:
    if expected == actual:
        return True
    if isinstance(expected, AnyType) or isinstance(actual, AnyType):
        return True
    if isinstance(expected, QuantityType) and expected.dim.is_dimensionless() and actual == T_F64:
        return True
    if isinstance(actual, QuantityType) and actual.dim.is_dimensionless() and expected == T_F64:
        return True
    if isinstance(expected, ResultType) and isinstance(actual, ResultType):
        return types_compatible(expected.ok_type, actual.ok_type) and types_compatible(expected.err_type, actual.err_type)
    if isinstance(expected, ListType) and isinstance(actual, ListType):
        if expected.fixed_len is not None and actual.fixed_len is not None and expected.fixed_len != actual.fixed_len:
            return False
        return types_compatible(expected.elem_type, actual.elem_type)
    return False


def eval_dim_expr(d: ast.DimExpr, dim_vars: Optional[Dict[str, Dimension]] = None) -> Tuple[Dimension, float]:
    if isinstance(d, ast.DimOne):
        return DIM_ONE, 1.0
    if isinstance(d, ast.DimUnit):
        if dim_vars and d.name in dim_vars:
            return dim_vars[d.name], 1.0
        if d.name not in UNIT_TABLE:
            raise NoetherError(
                "DimensionError",
                f"Unknown physical unit '{d.name}'",
                d.span,
                hint="Use SI base/derived units like m, kg, s, A, K, rad, N, J, W, V, Ohm, C, ms, cm, deg, kW.",
            )
        spec = UNIT_TABLE[d.name]
        return spec.dim, spec.scale
    if isinstance(d, ast.DimPow):
        base_dim, base_scale = eval_dim_expr(d.base, dim_vars)
        return base_dim ** d.exp, base_scale ** d.exp
    if isinstance(d, ast.DimFracPow):
        if d.den <= 0:
            raise NoetherError("DimensionError", f"Rational exponent denominator must be positive, got {d.den}", d.span)
        base_dim, base_scale = eval_dim_expr(d.base, dim_vars)
        frac = Fraction(d.num, d.den)
        return base_dim ** frac, base_scale ** float(frac)
    if isinstance(d, ast.DimBinOp):
        ld, ls = eval_dim_expr(d.left, dim_vars)
        rd, rs = eval_dim_expr(d.right, dim_vars)
        if d.op == "*":
            return ld * rd, ls * rs
        if d.op == "/":
            return ld / rd, ls / rs
    raise NoetherError("DimensionError", "Invalid dimension expression", d.span)


def _extract_dim_pattern(d: ast.DimExpr, type_params: Set[str]) -> Tuple[Dimension, Dict[str, Fraction]]:
    """Decompose dim_expr into (constant_dim, {dim_var: rational_exponent})."""
    if isinstance(d, ast.DimOne):
        return DIM_ONE, {}
    if isinstance(d, ast.DimUnit):
        if d.name in type_params:
            return DIM_ONE, {d.name: Fraction(1)}
        spec = UNIT_TABLE.get(d.name)
        if spec is None:
            raise NoetherError("DimensionError", f"Unknown unit '{d.name}' in generic pattern", d.span)
        return spec.dim, {}
    if isinstance(d, ast.DimPow):
        cd, vs = _extract_dim_pattern(d.base, type_params)
        return cd ** d.exp, {k: v * d.exp for k, v in vs.items()}
    if isinstance(d, ast.DimFracPow):
        f = Fraction(d.num, d.den)
        cd, vs = _extract_dim_pattern(d.base, type_params)
        return cd ** f, {k: v * f for k, v in vs.items()}
    if isinstance(d, ast.DimBinOp):
        cd1, vs1 = _extract_dim_pattern(d.left, type_params)
        cd2, vs2 = _extract_dim_pattern(d.right, type_params)
        merged = dict(vs1)
        if d.op == "*":
            for k, v in vs2.items():
                merged[k] = merged.get(k, Fraction(0)) + v
            return cd1 * cd2, {k: v for k, v in merged.items() if v != 0}
        if d.op == "/":
            for k, v in vs2.items():
                merged[k] = merged.get(k, Fraction(0)) - v
            return cd1 / cd2, {k: v for k, v in merged.items() if v != 0}
    raise NoetherError("DimensionError", "Invalid generic dimension pattern", d.span)


@dataclass
class VarInfo:
    name: str
    ntype: NType
    mutable: bool
    span: Span
    consumed: bool = False
    consumed_at: Optional[Span] = None


class TypeChecker:
    def __init__(self) -> None:
        self.frames: Set[str] = set()
        self.ports: Dict[str, Tuple[Dimension, Dimension]] = {}
        self.structs: Dict[str, Dict[str, NType]] = {}
        self.functions: Dict[str, Tuple[List[Tuple[str, NType]], NType]] = {}
        self.hybrids: Dict[str, ast.HybridDecl] = {}
        self.scopes: List[Dict[str, VarInfo]] = [{}]
        self.fn_scope_base: int = 0
        self.in_loop_depth: int = 0
        self.current_ret_type: Optional[NType] = None
        self.expr_types: Dict[int, NType] = {}
        self.unit_scales: Dict[int, float] = {}
        self.balance_proofs: Dict[Tuple[str, str], ConservationProofResult] = {}
        self.report: VerificationReport = VerificationReport(file="<input>")
        # v0.3 Generics, SMT & Monomorphization
        self.generic_fns: Dict[str, ast.FnDecl] = {}
        self.fn_aliases: Dict[str, List[str]] = {}
        self.fn_meta: Dict[str, Tuple[Optional[str], bool]] = {}
        self.pub_modules: set[str] = set()
        self.current_module: Optional[str] = None
        self.generic_structs: Dict[str, ast.StructDecl] = {}
        self.monomorphized_fns: Dict[str, Tuple[ast.FnDecl, List[Tuple[str, NType]], NType]] = {}
        self.call_mangles: Dict[int, str] = {}
        self.active_dim_vars: Dict[str, Dimension] = {}
        self.active_frame_vars: Dict[str, str] = {}
        self.smt_results: List[SMTResult] = []
        self.components: Dict[str, ast.ComponentDecl] = {}
        self.systems: Dict[str, ast.SystemDecl] = {}
        self.composition_reports: List[CompositionReport] = []
        self.dae_results: Dict[str, DAEAnalysisResult] = {}
        self.jacobians: Dict[str, AnalyticalJacobianResult] = {}
        self.fallback_runtime_proofs: Dict[str, List[ast.Expr]] = {}
        # LSP metadata
        self.symbol_defs: Dict[str, Span] = {}
        self.hover_info: Dict[str, str] = {}

    def resolve_type_expr(self, t: ast.TypeExpr) -> NType:
        if isinstance(t, ast.SimpleType):
            if t.name in ("f64", "i64", "bool", "str", "void", "Quat"):
                return PrimType(t.name)
            if t.name in self.structs:
                return StructType(t.name)
            raise NoetherError("TypeError", f"Unknown type '{t.name}'", t.span)
        if isinstance(t, ast.QuantityTypeExpr):
            dim, _ = eval_dim_expr(t.dim, self.active_dim_vars)
            return QuantityType(dim)
        if isinstance(t, ast.Vec3TypeExpr):
            dim, _ = eval_dim_expr(t.dim, self.active_dim_vars)
            fr = self.active_frame_vars.get(t.frame, t.frame)
            if fr not in self.frames:
                raise NoetherError(
                    "FrameError",
                    f"Undeclared coordinate frame '{fr}'",
                    t.span,
                    hint=f"Declare `frame {fr};` at top level before using it.",
                )
            return Vec3Type(dim, fr)
        if isinstance(t, ast.TransformTypeExpr):
            f1 = self.active_frame_vars.get(t.from_frame, t.from_frame)
            f2 = self.active_frame_vars.get(t.to_frame, t.to_frame)
            for f in (f1, f2):
                if f not in self.frames:
                    raise NoetherError("FrameError", f"Undeclared coordinate frame '{f}'", t.span)
            return TransformType(f1, f2)
        if isinstance(t, ast.ConservedTypeExpr):
            dim, _ = eval_dim_expr(t.dim, self.active_dim_vars)
            return ConservedType(dim)
        if isinstance(t, ast.ResultTypeExpr):
            return ResultType(self.resolve_type_expr(t.ok_type), self.resolve_type_expr(t.err_type))
        if isinstance(t, ast.GenericStructTypeExpr):
            return self._instantiate_generic_struct_from_type_args(t)
        if isinstance(t, ast.ListTypeExpr):
            elem = self.resolve_type_expr(t.elem_type)
            if isinstance(elem, ConservedType):
                raise NoetherError("ConservationError", "Lists/arrays of `conserved<Dim>` are disallowed to guarantee static linearity.", t.span)
            return ListType(elem, fixed_len=t.fixed_len)
        raise NoetherError("TypeError", "Invalid type expression", t.span)

    def push_scope(self) -> None:
        self.scopes.append({})

    def pop_scope(self, closing_span: Span) -> None:
        scope = self.scopes.pop()
        for v in scope.values():
            if isinstance(v.ntype, ConservedType) and not v.consumed:
                raise NoetherError(
                    "ConservationError",
                    f"Conserved physical quantity '{v.name}' of type {v.ntype} was silently dropped at end of scope (linear ownership violation!)",
                    v.span,
                    hint=f"Transfer '{v.name}', merge it, return it, or explicitly call `dissipate({v.name});`.",
                )

    def define_var(self, name: str, ntype: NType, mutable: bool, span: Span) -> None:
        self.scopes[-1][name] = VarInfo(name=name, ntype=ntype, mutable=mutable, span=span)
        self.hover_info[name] = f"variable `{name}`: `{ntype}`"
        if name not in self.symbol_defs:
            self.symbol_defs[name] = span

    def lookup_var(self, name: str, span: Span) -> Tuple[VarInfo, int]:
        for idx in range(len(self.scopes) - 1, -1, -1):
            if name in self.scopes[idx]:
                return self.scopes[idx][name], idx
        raise NoetherError("NameError", f"Undefined identifier '{name}'", span)

    def consume_if_linear(self, expr: ast.Expr, borrow: bool = False) -> None:
        if not isinstance(expr, ast.VarExpr):
            return
        v, scope_idx = self.lookup_var(expr.name, expr.span)
        if not isinstance(v.ntype, ConservedType):
            return
        if v.consumed:
            raise NoetherError(
                "ConservationError",
                f"Conserved quantity '{v.name}' ({v.ntype}) has already been consumed — duplicating physical quantities violates linear ownership!",
                expr.span,
                hint=f"'{v.name}' was previously consumed at line {v.consumed_at.line if v.consumed_at else '?'}. Use `split()` to divide or `measure()` to borrow.",
            )
        if not borrow:
            if self.in_loop_depth > 0 and scope_idx < len(self.scopes) - 1:
                raise NoetherError("ConservationError", f"Cannot consume outer conserved quantity '{v.name}' inside a loop body.", expr.span)
            v.consumed = True
            v.consumed_at = expr.span

    def snapshot_linear_state(self) -> Dict[Tuple[int, str], Tuple[bool, Optional[Span]]]:
        snap: Dict[Tuple[int, str], Tuple[bool, Optional[Span]]] = {}
        for idx, sc in enumerate(self.scopes):
            for name, v in sc.items():
                if isinstance(v.ntype, ConservedType):
                    snap[(idx, name)] = (v.consumed, v.consumed_at)
        return snap

    def restore_linear_state(self, snap: Dict[Tuple[int, str], Tuple[bool, Optional[Span]]]) -> None:
        for (idx, name), (consumed, at) in snap.items():
            if idx < len(self.scopes) and name in self.scopes[idx]:
                self.scopes[idx][name].consumed = consumed
                self.scopes[idx][name].consumed_at = at

    def check_program(self, prog: ast.Program) -> None:
        self.report = VerificationReport(file=prog.file)
        for item in prog.items:
            if isinstance(item, ast.FrameDecl):
                self.frames.add(item.name)
                self.symbol_defs[item.name] = item.span
                self.hover_info[item.name] = f"coordinate frame `{item.name}` (nominal 3D SO(3) reference frame)"
            elif isinstance(item, ast.PortDecl):
                edim, _ = eval_dim_expr(item.effort_dim)
                fdim, _ = eval_dim_expr(item.flow_dim)
                if not is_power_conjugate(edim, fdim):
                    prod = edim * fdim
                    raise NoetherError(
                        "PortConjugacyError",
                        f"Port '{item.name}' is not power-conjugate: effort ({edim}) * flow ({fdim}) = {prod}, expected Power W (kg*m^2/s^3).",
                        item.span,
                    )
                self.ports[item.name] = (edim, fdim)
                self.symbol_defs[item.name] = item.span
                self.hover_info[item.name] = f"port `{item.name}` {{ effort: {edim}, flow: {fdim} }} [effort*flow == W]"
                self.report.proven_static.append(f"Port '{item.name}': power-conjugacy ({edim} * {fdim} == W).")
            elif isinstance(item, ast.StructDecl):
                if item.type_params:
                    self.generic_structs[item.name] = item
                    self.symbol_defs[item.name] = item.span
                    self.hover_info[item.name] = f"generic struct `{item.name}<{', '.join(item.type_params)}>`"
                else:
                    self.structs[item.name] = {}
                    self.symbol_defs[item.name] = item.span

        for item in prog.items:
            if isinstance(item, ast.StructDecl) and not item.type_params:
                fmap: Dict[str, NType] = {}
                for fname, ftype_expr in item.fields:
                    ft = self.resolve_type_expr(ftype_expr)
                    if isinstance(ft, ConservedType):
                        raise NoetherError("ConservationError", "Struct fields cannot hold linear `conserved` values in v0.2.", item.span)
                    fmap[fname] = ft
                self.structs[item.name] = fmap
                self.hover_info[item.name] = f"struct `{item.name}` {{ {', '.join(f'{k}: {v}' for k, v in fmap.items())} }}"

        for item in prog.items:
            if isinstance(item, ast.FnDecl):
                canon = item.canonical_name
                if canon in self.functions or canon in self.generic_fns:
                    raise NoetherError("DuplicateDefinitionError", f"Duplicate function definition '{canon}'", item.span)
                self.fn_aliases.setdefault(item.name, []).append(canon)
                self.fn_meta[canon] = (item.module_path, getattr(item, "is_pub", False))
                if item.module_path and getattr(item, "is_pub", False):
                    self.pub_modules.add(item.module_path)
                if item.type_params:
                    self.generic_fns[canon] = item
                    self.symbol_defs[canon] = item.span
                    self.hover_info[item.name] = f"generic fn `{canon}<{', '.join(item.type_params)}>`"
                else:
                    params = [(p.name, self.resolve_type_expr(p.type_expr)) for p in item.params]
                    ret = self.resolve_type_expr(item.return_type) if item.return_type else T_VOID
                    self.functions[canon] = (params, ret)
                    self.symbol_defs[canon] = item.span
                    self.hover_info[item.name] = f"fn `{canon}`({', '.join(f'{k}: {v}' for k, v in params)}) -> {ret}"
            elif isinstance(item, ast.HybridDecl):
                self.hybrids[item.name] = item
                self.symbol_defs[item.name] = item.span
                self.hover_info[item.name] = f"hybrid system `{item.name}` ({len(item.ders)} ODEs, {len(item.balances)} balance contracts)"
            elif isinstance(item, ast.ComponentDecl):
                for ep in item.ports:
                    if ep.port_type not in self.ports:
                        raise NoetherError("PortError", f"Component '{item.name}' exposes undeclared port type '{ep.port_type}'", ep.span)
                # Fold unit scales inside component assumptions/guarantees
                for ex in item.assumptions + item.guarantees:
                    self._collect_unit_scales_only(ex)
                self.components[item.name] = item
                self.symbol_defs[item.name] = item.span
                self.hover_info[item.name] = f"component `{item.name}` (ports: {', '.join(f'{p.name}:{p.port_type}' for p in item.ports)})"
            elif isinstance(item, ast.SystemDecl):
                self.systems[item.name] = item
                self.symbol_defs[item.name] = item.span
                self.hover_info[item.name] = f"system `{item.name}` ({len(item.parts)} parts, {len(item.connections)} connections)"

        for item in prog.items:
            if isinstance(item, ast.FnDecl):
                if not item.type_params:
                    self.check_fn(item)
            elif isinstance(item, ast.HybridDecl):
                self.check_hybrid(item)
            elif isinstance(item, ast.SystemDecl):
                crep = verify_system_composition(item, self.components, self.ports, self.unit_scales)
                self.composition_reports.append(crep)
                self.report.proven_static.append(
                    f"System '{crep.system_name}': all {crep.port_checks_passed} Port-Hamiltonian port connections dimensionally & effort-flow compatible."
                )
                if crep.compositional_passivity:
                    self.report.proven_static.append(
                        f"System '{crep.system_name}': compositionally certified PASSIVE by Port-Hamiltonian Dirac interconnection theorem."
                    )
                for ag in crep.assume_guarantee_proven:
                    self.report.proven_smt.append(f"[COMPOSITIONAL A/G] {ag}")
                for w in crep.warnings:
                    self.report.warnings.append(w)
            elif isinstance(item, ast.Stmt):
                self.check_stmt(item)

        self.pop_scope(Span(prog.file, 1, 1, 1))
        self.scopes.append({})
        self.report.proven_static.insert(0, "SI dimensional consistency (exact rational exponents) & compile-time unit scaling.")
        if self.frames:
            self.report.proven_static.insert(1, f"Nominal 3D coordinate-frame safety across frames: {', '.join(sorted(self.frames))}.")
        self.report.proven_static.insert(2, "Strict linear resource ownership (`conserved<Dim>` use-count == 1 across all control-flow & early-return paths).")

    def check_fn(self, fn: ast.FnDecl) -> None:
        params, ret = self.functions[fn.canonical_name]
        prev_ret = self.current_ret_type
        prev_base = self.fn_scope_base
        prev_mod = self.current_module
        self.current_module = fn.module_path
        self.current_ret_type = ret
        self.push_scope()
        self.fn_scope_base = len(self.scopes) - 1
        for (pname, ptype), pnode in zip(params, fn.params):
            self.define_var(pname, ptype, mutable=False, span=pnode.span)
        for st in fn.body:
            self.check_stmt(st)
        self.pop_scope(fn.span)
        self.current_ret_type = prev_ret
        self.fn_scope_base = prev_base
        self.current_module = prev_mod

    def check_hybrid(self, h: ast.HybridDecl) -> None:
        self.push_scope()
        states: Dict[str, NType] = {}
        for v in h.vars:
            init_t = self.check_expr(v.init)
            if v.type_expr is not None:
                vt = self.resolve_type_expr(v.type_expr)
                if not types_compatible(vt, init_t):
                    raise NoetherError("TypeError", f"Hybrid {v.kind} '{v.name}' declared as {vt}, initialized with {init_t}", v.span)
            else:
                vt = init_t
            self.define_var(v.name, vt, mutable=(v.kind in ("state", "input")), span=v.span)
            if v.kind == "state":
                states[v.name] = vt
        self.define_var("t", QuantityType(DIM_S), mutable=False, span=h.span)
        for av in h.algs:
            avt = self.resolve_type_expr(av.type_expr)
            ainit_t = self.check_expr(av.init)
            if not types_compatible(avt, ainit_t):
                raise NoetherError("TypeError", f"Algebraic variable '{av.name}' declared as {avt}, initialized with {ainit_t}", av.span)
            self.define_var(av.name, avt, mutable=True, span=av.span)
        for aeq in h.alg_eqs:
            lt = self.check_expr(aeq.lhs)
            rt = self.check_expr(aeq.rhs)
            if not types_compatible(lt, rt):
                raise NoetherError("DimensionMismatchError", f"DAE equation `eq lhs == rhs` has incompatible dimensions: {lt} vs {rt}", aeq.span)
        dae_res = analyze_hybrid_dae(h, self.unit_scales, baumgarte_alpha=h.baumgarte_alpha)
        if dae_res is not None:
            if dae_res.status == "SINGULAR":
                raise NoetherError("DAESingularityError", dae_res.detail, h.span)
            self.dae_results[h.name] = dae_res
            self.report.proven_static.append(f"Hybrid '{h.name}' DAE: {dae_res.detail} ({dae_res.elapsed_ms} ms)")

        for d in h.ders:
            if d.state_name not in states:
                raise NoetherError("HybridError", f"'der {d.state_name}' refers to undeclared state '{d.state_name}'", d.span)
            st_type = states[d.state_name]
            rhs_t = self.check_expr(d.rhs)
            expected_der = QuantityType(st_type.dim / DIM_S) if isinstance(st_type, QuantityType) else QuantityType(DIM_ONE / DIM_S)
            if not types_compatible(expected_der, rhs_t):
                raise NoetherError("DerivativeDimensionError", f"Derivative 'der {d.state_name}' must have dimension {expected_der}, got {rhs_t}", d.span)
        self.report.proven_static.append(f"Hybrid '{h.name}': all {len(h.ders)} ODE derivative dimensions match dim(state)/s.")

        if h.energy_expr is not None:
            et = self.check_expr(h.energy_expr)
            if not types_compatible(QuantityType(DIM_J), et):
                raise NoetherError("EnergyDimensionError", f"Hybrid 'energy' Hamiltonian must have dimension J (kg*m^2/s^2), got {et}", h.energy_expr.span)

        # Phase 2: Physical Conservation Balance Contracts
        for bal in h.balances:
            for lbl, ex in (("in", bal.in_expr), ("out", bal.out_expr), ("loss", bal.loss_expr), ("tol", bal.tol_expr)):
                bt = self.check_expr(ex)
                if not types_compatible(QuantityType(DIM_W), bt):
                    raise NoetherError(
                        "DimensionError",
                        f"Balance '{bal.name}' field '{lbl}' must have dimension Power W (kg*m^2/s^3), got {bt}",
                        ex.span,
                    )
            proof = verify_hybrid_balance(h, bal, self.unit_scales)
            self.balance_proofs[(h.name, bal.name)] = proof
            if proof.status == "DISPROVEN_STATIC":
                raise NoetherError(
                    "ConservationContractError",
                    f"Hybrid '{h.name}' balance contract '{bal.name}' FAILED static Lie-derivative verification: {proof.detail}",
                    bal.span,
                    hint="Check signs of damping/dissipation, missing back-EMF/coupling terms, or parameter reciprocity (e.g., Kt == Ke).",
                )
            elif proof.status == "PROVEN_STATIC":
                self.report.proven_static.append(f"Hybrid '{h.name}' balance '{bal.name}': {proof.detail}")
                self.report.monitored_runtime.append(f"Hybrid '{h.name}' balance '{bal.name}': discrete-step numerical residual monitored against `tol` to detect step-size discretization error.")
            else:
                self.report.monitored_runtime.append(f"Hybrid '{h.name}' balance '{bal.name}': {proof.detail}")

        if h.tick is not None:
            pt = self.check_expr(h.tick.period)
            if not types_compatible(QuantityType(DIM_S), pt):
                raise NoetherError("TimeDimensionError", f"'tick every' period must have dimension s (time), got {pt}", h.tick.span)
            self.push_scope()
            for st in h.tick.body:
                self.check_stmt(st)
            self.pop_scope(h.tick.span)

        # Phase 4: Z3 SMT Invariant Proofs (4-valued: PROVEN / DISPROVEN / UNKNOWN / UNSUPPORTED)
        for pr in h.proofs:
            if not pr.is_passive and pr.expr is not None:
                # Temporarily bind `energy` as J so `prove energy >= 0.0 [J];` type-checks!
                if h.energy_expr is not None:
                    self.define_var("energy", QuantityType(DIM_J), mutable=False, span=pr.span)
                pt = self.check_expr(pr.expr)
                if pt != T_BOOL:
                    raise NoetherError("TypeError", f"Hybrid 'prove' clause must be bool, got {pt}", pr.span)
            smt_res = verify_smt_proof(h, pr, self.unit_scales)
            self.smt_results.append(smt_res)
            if smt_res.smt2:
                self.report.smt_obligations.append({
                    "id": f"{h.name}_prove_{len(self.report.smt_obligations) + 1:02d}",
                    "property": smt_res.property_desc,
                    "status": smt_res.status,
                    "logic": "QF_NRA",
                    "solver": smt_res.solver_info,
                    "elapsed_ms": smt_res.elapsed_ms,
                    "smt2": smt_res.smt2,
                })
            if smt_res.status == "PROVEN":
                self.report.proven_smt.append(f"{smt_res.property_desc}: {smt_res.detail} ({smt_res.elapsed_ms} ms)")
            elif smt_res.status == "DISPROVEN":
                raise NoetherError(
                    "SMTInvariantError",
                    f"{smt_res.property_desc} DISPROVEN by Z3: {smt_res.detail} Counterexample: {smt_res.counterexample}",
                    pr.span,
                )
            else:
                # UNKNOWN or UNSUPPORTED: NEVER promoted to PROVEN -> explicit runtime fallback!
                self.report.monitored_runtime.append(
                    f"[SMT {smt_res.status}] {smt_res.property_desc}: {smt_res.detail}"
                )
                if not pr.is_passive and pr.expr is not None:
                    self.fallback_runtime_proofs.setdefault(h.name, []).append(pr.expr)

        # v0.4 P0-A: Explicit SMT Domain Assumptions (`assume <cond>;`)
        for a_idx, asm in enumerate(h.assumptions):
            at = self.check_expr(asm)
            if at != T_BOOL:
                raise NoetherError("TypeError", f"Hybrid 'assume' must be bool, got {at}", asm.span)
            self.report.assumed.append(f"Hybrid '{h.name}' explicit domain assumption #{a_idx + 1} used as Z3 SMT premise.")

        # v0.4 P1-A: Algebraic Constraints (`constraint <cond>;`)
        for c_idx, con in enumerate(h.constraints):
            ct = self.check_expr(con)
            if ct != T_BOOL:
                raise NoetherError("TypeError", f"Hybrid 'constraint' must be bool, got {ct}", con.span)
            self.report.monitored_runtime.append(f"Hybrid '{h.name}' algebraic constraint #{c_idx + 1} monitored at every step.")

        # v0.4 P0-C: Guarded Event Transitions (`on <guard> [injects_energy] { <reset> }`) + Z3 Reset Energy Proof
        for ev_idx, ev in enumerate(h.events):
            gt = self.check_expr(ev.guard)
            if gt != T_BOOL:
                raise NoetherError("TypeError", f"Hybrid 'on' event guard must be bool, got {gt}", ev.guard.span)
            self.push_scope()
            for est in ev.body:
                self.check_stmt(est)
            self.pop_scope(ev.span)
            r_res = verify_event_reset_conservation(h, ev, ev_idx, self.unit_scales)
            self.smt_results.append(r_res)
            if r_res.smt2:
                self.report.smt_obligations.append({
                    "id": f"{h.name}_event_{ev_idx + 1}_reset_{len(self.report.smt_obligations) + 1:02d}",
                    "property": r_res.property_desc,
                    "status": r_res.status,
                    "logic": "QF_NRA",
                    "solver": r_res.solver_info,
                    "elapsed_ms": r_res.elapsed_ms,
                    "smt2": r_res.smt2,
                })
            if r_res.status == "PROVEN":
                if ev.injects_energy:
                    self.report.assumed.append(f"Hybrid '{h.name}' event #{ev_idx + 1}: {r_res.detail}")
                else:
                    self.report.proven_smt.append(f"{r_res.property_desc}: {r_res.detail} ({r_res.elapsed_ms} ms)")
            elif r_res.status == "DISPROVEN":
                raise NoetherError(
                    "ResetConservationError",
                    f"{r_res.property_desc} FAILED: {r_res.detail} Counterexample: {r_res.counterexample}",
                    ev.span,
                    hint="Fix the reset map so it does not create phantom energy, or annotate `on <guard> injects_energy { ... }` if intentional external impulse.",
                )
            else:
                self.report.monitored_runtime.append(f"[SMT {r_res.status}] {r_res.property_desc}: {r_res.detail}")
            self.report.monitored_runtime.append(f"Hybrid '{h.name}' event #{ev_idx + 1}: continuous zero-crossing bisection localization (30 iters) emitted.")

        for idx, inv in enumerate(h.invariants):
            it = self.check_expr(inv)
            if it != T_BOOL:
                raise NoetherError("TypeError", f"Hybrid 'invariant' must be bool, got {it}", inv.span)
            self.report.monitored_runtime.append(f"Hybrid '{h.name}' invariant #{idx + 1} checked at every discrete step.")

        fp_res = audit_hybrid_energy_fp64(h, self.unit_scales)
        if fp_res is not None:
            if fp_res.ieee754_fp64_status == "PROVEN (QF_FP)":
                self.report.proven_smt.append(f"[IEEE-754 QF_FP] {fp_res.property_name}: {fp_res.detail}")
            else:
                self.report.monitored_runtime.append(f"[IEEE-754 {fp_res.ieee754_fp64_status}] {fp_res.property_name}: {fp_res.detail}")
            if fp_res.smt2:
                self.report.smt_obligations.append({
                    "id": f"{h.name}_fp64_energy_{len(self.report.smt_obligations) + 1:02d}",
                    "property": fp_res.property_name,
                    "status": fp_res.ieee754_fp64_status,
                    "logic": "QF_FP",
                    "solver": "Z3 (QF_FP IEEE-754 binary64)",
                    "elapsed_ms": fp_res.elapsed_ms,
                    "smt2": fp_res.smt2,
                })

        jac_res = synthesize_analytical_jacobian(h, self.unit_scales, self.dae_results.get(h.name))
        if jac_res is not None:
            self.jacobians[h.name] = jac_res
            self.report.proven_static.append(
                f"Hybrid '{h.name}' analytical Jacobian J = df/dy synthesized ({jac_res.n_states}x{jac_res.n_states}, {jac_res.nonzeros} nonzeros, {len(jac_res.cse_defs_c)} CSE temps, {jac_res.elapsed_ms} ms)."
            )
        self.pop_scope(h.span)

    def check_stmt(self, st: ast.Stmt) -> None:
        if isinstance(st, ast.LetStmt):
            vt = self.check_expr(st.value)
            if st.type_annot is not None:
                ann = self.resolve_type_expr(st.type_annot)
                if isinstance(ann, ListType) and isinstance(vt, ListType) and ann.fixed_len is not None and vt.fixed_len is not None and ann.fixed_len != vt.fixed_len:
                    raise NoetherError("ArrayLengthError", f"Fixed-size array '{st.name}' declared with length {ann.fixed_len}, got {vt.fixed_len} elements", st.span)
                if not types_compatible(ann, vt):
                    raise NoetherError("TypeError", f"Cannot assign {vt} to '{st.name}' of declared type {ann}", st.span)
                if isinstance(ann, ListType) and isinstance(st.value, ast.ListLit):
                    self.expr_types[id(st.value)] = ann
                vt = ann
            self.define_var(st.name, vt, mutable=st.mutable, span=st.span)
            return

        if isinstance(st, ast.LetTupleStmt):
            vt = self.check_expr(st.value)
            if not isinstance(vt, Tuple2Type):
                raise NoetherError("TypeError", f"Tuple destructuring requires a 2-tuple (e.g., from split()), got {vt}", st.span)
            self.define_var(st.names[0], vt.first, mutable=False, span=st.span)
            self.define_var(st.names[1], vt.second, mutable=False, span=st.span)
            return

        if isinstance(st, ast.AssignStmt):
            if isinstance(st.target, ast.VarExpr):
                v, _ = self.lookup_var(st.target.name, st.target.span)
                if not v.mutable:
                    raise NoetherError("MutabilityError", f"Cannot assign to immutable variable '{v.name}'", st.span)
                if isinstance(v.ntype, ConservedType):
                    raise NoetherError("ConservationError", f"Cannot overwrite conserved variable '{v.name}'", st.span)
                rhs_t = self.check_expr(st.value)
                if not types_compatible(v.ntype, rhs_t):
                    raise NoetherError("TypeError", f"Cannot assign {rhs_t} to '{v.name}' of type {v.ntype}", st.span)
            else:
                tgt_t = self.check_expr(st.target)
                rhs_t = self.check_expr(st.value)
                if not types_compatible(tgt_t, rhs_t):
                    raise NoetherError("TypeError", f"Cannot assign {rhs_t} to target of type {tgt_t}", st.span)
            return

        if isinstance(st, ast.IfStmt):
            ct = self.check_expr(st.cond)
            if ct != T_BOOL:
                raise NoetherError("TypeError", f"'if' condition must be bool, got {ct}", st.cond.span)
            before = self.snapshot_linear_state()
            self.push_scope()
            then_returns = False
            for s in st.then_block:
                self.check_stmt(s)
                if isinstance(s, ast.ReturnStmt):
                    then_returns = True
            self.pop_scope(st.span)
            after_then = self.snapshot_linear_state()

            self.restore_linear_state(before)
            else_returns = False
            if st.else_block is not None:
                self.push_scope()
                for s in st.else_block:
                    self.check_stmt(s)
                    if isinstance(s, ast.ReturnStmt):
                        else_returns = True
                self.pop_scope(st.span)
            after_else = self.snapshot_linear_state()

            if not then_returns and not else_returns:
                for key in before:
                    if after_then.get(key, (False, None))[0] != after_else.get(key, (False, None))[0]:
                        _, vname = key
                        raise NoetherError(
                            "ConservationError",
                            f"Conserved quantity '{vname}' is consumed in one branch of `if/else` but not the other!",
                            st.span,
                        )
            return

        if isinstance(st, ast.WhileStmt):
            ct = self.check_expr(st.cond)
            if ct != T_BOOL:
                raise NoetherError("TypeError", f"'while' condition must be bool, got {ct}", st.cond.span)
            self.in_loop_depth += 1
            self.push_scope()
            for s in st.body:
                self.check_stmt(s)
            self.pop_scope(st.span)
            self.in_loop_depth -= 1
            return

        if isinstance(st, ast.ForStmt):
            st_t = self.check_expr(st.start)
            en_t = self.check_expr(st.end)
            if st_t != T_I64 or en_t != T_I64:
                raise NoetherError("TypeError", f"'for' range bounds must be i64, got {st_t}..{en_t}", st.span)
            self.in_loop_depth += 1
            self.push_scope()
            self.define_var(st.var, T_I64, mutable=False, span=st.span)
            for s in st.body:
                self.check_stmt(s)
            self.pop_scope(st.span)
            self.in_loop_depth -= 1
            return

        if isinstance(st, ast.ReturnStmt):
            rt = T_VOID if st.value is None else self.check_expr(st.value)
            if self.current_ret_type is not None and not types_compatible(self.current_ret_type, rt):
                raise NoetherError("TypeError", f"Function expects return type {self.current_ret_type}, got {rt}", st.span)
            # Fix W6: Verify NO unconsumed conserved variables remain live in active function scopes on early return!
            for idx in range(self.fn_scope_base, len(self.scopes)):
                for v in self.scopes[idx].values():
                    if isinstance(v.ntype, ConservedType) and not v.consumed:
                        raise NoetherError(
                            "ConservationError",
                            f"Early `return` leaks unconsumed conserved quantity '{v.name}' ({v.ntype})!",
                            st.span,
                            hint=f"Consume or `dissipate({v.name});` before returning.",
                        )
            return

        if isinstance(st, ast.ExprStmt):
            t = self.check_expr(st.expr)
            if isinstance(t, ConservedType):
                raise NoetherError("ConservationError", f"Unused conserved expression of type {t} cannot be discarded!", st.span)
            return

    def check_expr(self, expr: ast.Expr, borrow_linear: bool = False) -> NType:
        t = self._check_expr_inner(expr, borrow_linear=borrow_linear)
        self.expr_types[id(expr)] = t
        return t

    def _check_expr_inner(self, expr: ast.Expr, borrow_linear: bool = False) -> NType:
        if isinstance(expr, ast.IntLit): return T_I64
        if isinstance(expr, ast.FloatLit): return T_F64
        if isinstance(expr, ast.BoolLit): return T_BOOL
        if isinstance(expr, ast.StrLit): return T_STR
        if isinstance(expr, ast.VarExpr):
            v, _ = self.lookup_var(expr.name, expr.span)
            self.consume_if_linear(expr, borrow=borrow_linear)
            return v.ntype

        if isinstance(expr, ast.UnitAnnotExpr):
            dim, scale = eval_dim_expr(expr.dim)
            self.unit_scales[id(expr)] = scale
            inner_t = self.check_expr(expr.expr)
            if expr.frame is not None:
                if expr.frame not in self.frames:
                    raise NoetherError("FrameError", f"Undeclared coordinate frame '{expr.frame}'", expr.span)
                if isinstance(inner_t, Vec3Type):
                    return Vec3Type(dim, expr.frame)
                raise NoetherError("TypeError", f"Frame annotation '@ {expr.frame}' applies to vec3(...), got {inner_t}", expr.span)
            if inner_t in (T_F64, T_I64):
                return QuantityType(dim)
            if isinstance(inner_t, QuantityType) and inner_t.dim.is_dimensionless():
                return QuantityType(dim)
            raise NoetherError("DimensionError", f"Cannot attach unit [{dim}] to expression of type {inner_t}", expr.span)

        if isinstance(expr, ast.UnaryOp):
            ot = self.check_expr(expr.operand)
            if expr.op == "!":
                if ot != T_BOOL:
                    raise NoetherError("TypeError", f"Logical '!' requires bool, got {ot}", expr.span)
                return T_BOOL
            if expr.op == "-":
                if isinstance(ot, (QuantityType, Vec3Type)) or ot in (T_F64, T_I64):
                    return ot
                raise NoetherError("TypeError", f"Unary '-' not supported on {ot}", expr.span)

        if isinstance(expr, ast.BinOp):
            lt = self.check_expr(expr.left)
            rt = self.check_expr(expr.right)
            op = expr.op
            if op in ("&&", "||"):
                if lt != T_BOOL or rt != T_BOOL:
                    raise NoetherError("TypeError", f"Operator '{op}' requires bool operands", expr.span)
                return T_BOOL
            if op in ("+", "-"):
                if lt == T_STR and rt == T_STR and op == "+": return T_STR
                if lt == T_I64 and rt == T_I64: return T_I64
                if lt == T_F64 and rt == T_F64: return T_F64
                if isinstance(lt, QuantityType) and isinstance(rt, QuantityType):
                    if lt.dim != rt.dim:
                        raise NoetherError("DimensionMismatchError", f"Cannot apply '{op}' to incompatible dimensions: {lt.dim} and {rt.dim}", expr.span)
                    return lt
                if isinstance(lt, Vec3Type) and isinstance(rt, Vec3Type):
                    if lt.frame != rt.frame:
                        raise NoetherError("FrameMismatchError", f"Cannot apply '{op}' to vectors in different frames: '{lt.frame}' vs '{rt.frame}'", expr.span)
                    if lt.dim != rt.dim:
                        raise NoetherError("DimensionMismatchError", f"Cannot apply '{op}' to Vec3 with different dimensions: {lt.dim} vs {rt.dim}", expr.span)
                    return lt
                raise NoetherError("TypeError", f"Cannot apply '{op}' to {lt} and {rt}", expr.span)
            if op == "*":
                if lt == T_I64 and rt == T_I64: return T_I64
                if lt == T_F64 and rt == T_F64: return T_F64
                if isinstance(lt, QuantityType) and isinstance(rt, QuantityType):
                    prod = lt.dim * rt.dim
                    if prod.without_rad() == DIM_W and prod.exps[7] == Fraction(1):
                        prod = DIM_W
                    return T_F64 if prod.is_dimensionless() else QuantityType(prod)
                if isinstance(lt, QuantityType) and rt in (T_F64, T_I64): return lt
                if lt in (T_F64, T_I64) and isinstance(rt, QuantityType): return rt
                if isinstance(lt, Vec3Type) and rt in (T_F64, T_I64): return lt
                if lt in (T_F64, T_I64) and isinstance(rt, Vec3Type): return rt
                if isinstance(lt, Vec3Type) and isinstance(rt, QuantityType): return Vec3Type(lt.dim * rt.dim, lt.frame)
                if isinstance(lt, QuantityType) and isinstance(rt, Vec3Type): return Vec3Type(lt.dim * rt.dim, rt.frame)
                raise NoetherError("TypeError", f"Cannot multiply {lt} and {rt}", expr.span)
            if op == "/":
                if lt == T_I64 and rt == T_I64: return T_I64
                if lt == T_F64 and rt == T_F64: return T_F64
                if isinstance(lt, QuantityType) and isinstance(rt, QuantityType):
                    q = lt.dim / rt.dim
                    return T_F64 if q.is_dimensionless() else QuantityType(q)
                if isinstance(lt, QuantityType) and rt in (T_F64, T_I64): return lt
                if lt in (T_F64, T_I64) and isinstance(rt, QuantityType): return QuantityType(DIM_ONE / rt.dim)
                if isinstance(lt, Vec3Type) and rt in (T_F64, T_I64): return lt
                if isinstance(lt, Vec3Type) and isinstance(rt, QuantityType): return Vec3Type(lt.dim / rt.dim, lt.frame)
                raise NoetherError("TypeError", f"Cannot divide {lt} by {rt}", expr.span)
            if op == "%":
                if lt == T_I64 and rt == T_I64: return T_I64
                raise NoetherError("TypeError", f"Modulo '%' requires i64 operands", expr.span)
            if op in ("<", "<=", ">", ">=", "==", "!="):
                if types_compatible(lt, rt): return T_BOOL
                if isinstance(lt, QuantityType) and isinstance(rt, QuantityType):
                    raise NoetherError("DimensionMismatchError", f"Cannot compare incompatible dimensions: {lt.dim} {op} {rt.dim}", expr.span)
                if isinstance(lt, Vec3Type) and isinstance(rt, Vec3Type) and lt.frame != rt.frame:
                    raise NoetherError("FrameMismatchError", f"Cannot compare vectors in different frames: '{lt.frame}' vs '{rt.frame}'", expr.span)
                raise NoetherError("TypeError", f"Cannot compare {lt} and {rt}", expr.span)

        if isinstance(expr, ast.ListLit):
            if not expr.elements: return ListType(T_ANY, fixed_len=0)
            first_t = self.check_expr(expr.elements[0])
            for el in expr.elements[1:]:
                et = self.check_expr(el)
                if not types_compatible(first_t, et):
                    raise NoetherError("TypeError", f"List elements must match: {first_t} vs {et}", el.span)
            return ListType(first_t, fixed_len=len(expr.elements))

        if isinstance(expr, ast.IndexExpr):
            ot = self.check_expr(expr.obj)
            it = self.check_expr(expr.index)
            if it != T_I64: raise NoetherError("TypeError", f"Index must be i64, got {it}", expr.index.span)
            if isinstance(ot, ListType):
                if ot.fixed_len is not None:
                    const_idx = None
                    if isinstance(expr.index, ast.IntLit):
                        const_idx = expr.index.value
                    elif isinstance(expr.index, ast.UnaryOp) and expr.index.op == "-" and isinstance(expr.index.operand, ast.IntLit):
                        const_idx = -expr.index.operand.value
                    if const_idx is not None and (const_idx < 0 or const_idx >= ot.fixed_len):
                        raise NoetherError("IndexBoundsError", f"Static array index {const_idx} out of bounds for fixed-size array of length {ot.fixed_len}", expr.index.span)
                return ot.elem_type
            raise NoetherError("TypeError", f"Cannot index into non-list type {ot}", expr.span)

        if isinstance(expr, ast.StructLit):
            if expr.name in self.generic_structs:
                return self._instantiate_generic_struct_from_lit(expr)
            if expr.name not in self.structs:
                raise NoetherError("TypeError", f"Unknown struct '{expr.name}'", expr.span)
            schema = self.structs[expr.name]
            provided = {}
            for fname, fexpr in expr.fields:
                if fname not in schema:
                    raise NoetherError("TypeError", f"Struct '{expr.name}' has no field '{fname}'", fexpr.span)
                ft = self.check_expr(fexpr)
                if not types_compatible(schema[fname], ft):
                    raise NoetherError("TypeError", f"Field '{fname}' expects {schema[fname]}, got {ft}", fexpr.span)
                provided[fname] = True
            missing = [k for k in schema if k not in provided]
            if missing:
                raise NoetherError("TypeError", f"Missing fields in struct '{expr.name}': {', '.join(missing)}", expr.span)
            return StructType(expr.name)

        if isinstance(expr, ast.FieldAccess):
            ot = self.check_expr(expr.obj)
            if isinstance(ot, Vec3Type):
                if expr.field in ("x", "y", "z"): return QuantityType(ot.dim)
                raise NoetherError("TypeError", f"Vec3 has fields x, y, z; got '.{expr.field}'", expr.span)
            if ot == T_QUAT:
                if expr.field in ("w", "x", "y", "z"): return T_F64
                raise NoetherError("TypeError", f"Quat has fields w, x, y, z; got '.{expr.field}'", expr.span)
            if isinstance(ot, StructType):
                schema = self.structs[ot.name]
                if expr.field not in schema:
                    raise NoetherError("TypeError", f"Struct '{ot.name}' has no field '{expr.field}'", expr.span)
                return schema[expr.field]
            raise NoetherError("TypeError", f"Cannot access field '.{expr.field}' on type {ot}", expr.span)

        if isinstance(expr, ast.CallExpr):
            return self.check_call(expr)

        raise NoetherError("TypeError", f"Unsupported expression {type(expr).__name__}", expr.span)

    def check_call(self, expr: ast.CallExpr) -> NType:
        c = expr.callee
        args = expr.args

        if c == "print":
            for a in args: self.check_expr(a, borrow_linear=True)
            return T_VOID

        if c in ("sin", "cos", "tan", "exp"):
            if len(args) != 1: raise NoetherError("TypeError", f"'{c}' expects 1 argument", expr.span)
            at = self.check_expr(args[0])
            if at != T_F64 and not (isinstance(at, QuantityType) and (at.dim == DIM_RAD or at.dim.is_dimensionless())):
                raise NoetherError("DimensionError", f"Trigonometric function '{c}' requires [rad] or dimensionless f64, got {at}", expr.span)
            return T_F64

        if c == "sqrt":
            if len(args) != 1: raise NoetherError("TypeError", "'sqrt' expects 1 argument", expr.span)
            at = self.check_expr(args[0])
            if at == T_F64: return T_F64
            if isinstance(at, QuantityType):
                sdim = at.dim.sqrt()
                return T_F64 if sdim.is_dimensionless() else QuantityType(sdim)
            raise NoetherError("TypeError", f"'sqrt' expects f64 or Quantity, got {at}", expr.span)

        if c == "abs":
            if len(args) != 1: raise NoetherError("TypeError", "'abs' expects 1 argument", expr.span)
            at = self.check_expr(args[0])
            if at in (T_F64, T_I64) or isinstance(at, QuantityType): return at
            raise NoetherError("TypeError", f"'abs' not supported on {at}", expr.span)

        if c in ("min", "max"):
            if len(args) != 2: raise NoetherError("TypeError", f"'{c}' expects 2 arguments", expr.span)
            t1, t2 = self.check_expr(args[0]), self.check_expr(args[1])
            if not types_compatible(t1, t2): raise NoetherError("TypeError", f"'{c}' arguments must match: {t1} vs {t2}", expr.span)
            return t1

        if c == "clamp":
            if len(args) != 3: raise NoetherError("TypeError", "'clamp' expects 3 arguments", expr.span)
            t1, t2, t3 = self.check_expr(args[0]), self.check_expr(args[1]), self.check_expr(args[2])
            if not (types_compatible(t1, t2) and types_compatible(t1, t3)):
                raise NoetherError("TypeError", f"'clamp' arguments must match: {t1}, {t2}, {t3}", expr.span)
            return t1

        if c == "len":
            if len(args) != 1: raise NoetherError("TypeError", "'len' expects 1 argument", expr.span)
            at = self.check_expr(args[0])
            if isinstance(at, ListType) or at == T_STR: return T_I64
            raise NoetherError("TypeError", f"'len' requires list or str, got {at}", expr.span)

        # --- SO(3) Quaternions & 3D Rigid Transforms ---
        if c == "quat_axis_angle":
            if len(args) != 4: raise NoetherError("TypeError", "'quat_axis_angle(ax, ay, az, angle_rad)' expects 4 arguments", expr.span)
            for a in args[:3]:
                if self.check_expr(a) not in (T_F64, T_I64):
                    raise NoetherError("TypeError", "Quaternion axis components must be numeric scalars", a.span)
            ang = self.check_expr(args[3])
            if not types_compatible(QuantityType(DIM_RAD), ang):
                raise NoetherError("DimensionError", f"'quat_axis_angle' angle must have dimension [rad], got {ang}", args[3].span)
            self.report.monitored_runtime.append("SO(3) quaternion axis normalization checked at runtime (rejects zero-norm axis).")
            return T_QUAT

        if c == "quat_normalize":
            if len(args) != 1 or self.check_expr(args[0]) != T_QUAT:
                raise NoetherError("TypeError", "'quat_normalize(q)' expects 1 Quat argument", expr.span)
            return T_QUAT

        if c == "quat_mul":
            if len(args) != 2 or self.check_expr(args[0]) != T_QUAT or self.check_expr(args[1]) != T_QUAT:
                raise NoetherError("TypeError", "'quat_mul(q1, q2)' expects 2 Quat arguments", expr.span)
            return T_QUAT

        if c == "vec3":
            if len(args) != 3: raise NoetherError("TypeError", "'vec3' expects 3 arguments", expr.span)
            for a in args:
                if self.check_expr(a) not in (T_F64, T_I64):
                    raise NoetherError("TypeError", "'vec3' components must be numeric scalars", a.span)
            return Vec3Type(DIM_ONE, "__unframed__")

        if c == "transform":
            if len(args) != 6: raise NoetherError("TypeError", "'transform(From, To, tx, ty, tz, yaw)' expects 6 arguments", expr.span)
            if not isinstance(args[0], ast.VarExpr) or not isinstance(args[1], ast.VarExpr):
                raise NoetherError("FrameError", "First two arguments to 'transform' must be frame names", expr.span)
            f1, f2 = args[0].name, args[1].name
            for f in (f1, f2):
                if f not in self.frames: raise NoetherError("FrameError", f"Undeclared coordinate frame '{f}'", expr.span)
            for a in args[2:5]:
                if not types_compatible(QuantityType(DIM_M), self.check_expr(a)):
                    raise NoetherError("DimensionError", "Transform translation must have dimension [m]", a.span)
            if not types_compatible(QuantityType(DIM_RAD), self.check_expr(args[5])):
                raise NoetherError("DimensionError", "Transform rotation angle must have dimension [rad]", args[5].span)
            return TransformType(f1, f2)

        if c == "transform3d":
            if len(args) != 6: raise NoetherError("TypeError", "'transform3d(From, To, tx, ty, tz, quat)' expects 6 arguments", expr.span)
            if not isinstance(args[0], ast.VarExpr) or not isinstance(args[1], ast.VarExpr):
                raise NoetherError("FrameError", "First two arguments to 'transform3d' must be frame names", expr.span)
            f1, f2 = args[0].name, args[1].name
            for f in (f1, f2):
                if f not in self.frames: raise NoetherError("FrameError", f"Undeclared coordinate frame '{f}'", expr.span)
            for a in args[2:5]:
                if not types_compatible(QuantityType(DIM_M), self.check_expr(a)):
                    raise NoetherError("DimensionError", "transform3d translation must have dimension [m]", a.span)
            if self.check_expr(args[5]) != T_QUAT:
                raise NoetherError("TypeError", "transform3d 6th argument must be a SO(3) Quat", args[5].span)
            return TransformType(f1, f2)

        if c == "apply":
            if len(args) != 2: raise NoetherError("TypeError", "'apply' expects 2 arguments", expr.span)
            tft, vt = self.check_expr(args[0]), self.check_expr(args[1])
            if not isinstance(tft, TransformType) or not isinstance(vt, Vec3Type):
                raise NoetherError("TypeError", f"'apply' expects (Transform, Vec3), got ({tft}, {vt})", expr.span)
            if tft.from_frame != vt.frame:
                raise NoetherError("FrameMismatchError", f"Cannot apply Transform<{tft.from_frame} -> {tft.to_frame}> to vector in frame '{vt.frame}'!", expr.span)
            return Vec3Type(vt.dim, tft.to_frame)

        if c == "compose":
            if len(args) != 2: raise NoetherError("TypeError", "'compose' expects 2 arguments", expr.span)
            t1, t2 = self.check_expr(args[0]), self.check_expr(args[1])
            if not isinstance(t1, TransformType) or not isinstance(t2, TransformType):
                raise NoetherError("TypeError", f"'compose' expects two Transforms", expr.span)
            if t1.from_frame != t2.to_frame:
                raise NoetherError("FrameMismatchError", f"Cannot compose Transform<{t1.from_frame} -> {t1.to_frame}> with Transform<{t2.from_frame} -> {t2.to_frame}>", expr.span)
            return TransformType(t2.from_frame, t1.to_frame)

        if c == "dot":
            if len(args) != 2: raise NoetherError("TypeError", "'dot' expects 2 arguments", expr.span)
            t1, t2 = self.check_expr(args[0]), self.check_expr(args[1])
            if not isinstance(t1, Vec3Type) or not isinstance(t2, Vec3Type):
                raise NoetherError("TypeError", "'dot' expects two Vec3 values", expr.span)
            if t1.frame != t2.frame:
                raise NoetherError("FrameMismatchError", f"Cannot dot vectors in different frames: '{t1.frame}' vs '{t2.frame}'", expr.span)
            prod = t1.dim * t2.dim
            return T_F64 if prod.is_dimensionless() else QuantityType(prod)

        if c == "norm":
            if len(args) != 1: raise NoetherError("TypeError", "'norm' expects 1 argument", expr.span)
            vt = self.check_expr(args[0])
            if not isinstance(vt, Vec3Type): raise NoetherError("TypeError", "'norm' expects Vec3", expr.span)
            return QuantityType(vt.dim)

        # --- Linear Conservation Primitives ---
        if c == "source":
            if len(args) != 1: raise NoetherError("TypeError", "'source' expects 1 argument", expr.span)
            at = self.check_expr(args[0])
            if not isinstance(at, QuantityType): raise NoetherError("TypeError", f"'source' requires Quantity<Dim>, got {at}", expr.span)
            return ConservedType(at.dim)

        if c == "split":
            if len(args) != 2: raise NoetherError("TypeError", "'split' expects 2 arguments", expr.span)
            ct, rt = self.check_expr(args[0]), self.check_expr(args[1])
            if not isinstance(ct, ConservedType): raise NoetherError("TypeError", "'split' requires conserved<Dim>", expr.span)
            if rt != T_F64: raise NoetherError("TypeError", "'split' ratio must be f64", expr.span)
            self.report.monitored_runtime.append("`split()` ratio bounds check (0.0 <= r <= 1.0) verified at runtime.")
            return Tuple2Type(ct, ct)

        if c == "merge":
            if len(args) != 2: raise NoetherError("TypeError", "'merge' expects 2 arguments", expr.span)
            t1, t2 = self.check_expr(args[0]), self.check_expr(args[1])
            if not isinstance(t1, ConservedType) or not isinstance(t2, ConservedType):
                raise NoetherError("TypeError", "'merge' requires two conserved<Dim> values", expr.span)
            if t1.dim != t2.dim:
                raise NoetherError("DimensionMismatchError", f"Cannot merge conserved quantities of different dimensions: {t1.dim} vs {t2.dim}", expr.span)
            return t1

        if c == "dissipate":
            if len(args) != 1: raise NoetherError("TypeError", "'dissipate' expects 1 argument", expr.span)
            ct = self.check_expr(args[0])
            if not isinstance(ct, ConservedType): raise NoetherError("TypeError", "'dissipate' requires conserved<Dim>", expr.span)
            return T_VOID

        if c == "measure":
            if len(args) != 1: raise NoetherError("TypeError", "'measure' expects 1 argument", expr.span)
            ct = self.check_expr(args[0], borrow_linear=True)
            if not isinstance(ct, ConservedType): raise NoetherError("TypeError", "'measure' requires conserved<Dim>", expr.span)
            return QuantityType(ct.dim)

        # --- Result ---
        if c == "Ok":
            if len(args) != 1: raise NoetherError("TypeError", "'Ok' expects 1 argument", expr.span)
            return ResultType(self.check_expr(args[0]), T_ANY)
        if c == "Err":
            if len(args) != 1: raise NoetherError("TypeError", "'Err' expects 1 argument", expr.span)
            return ResultType(T_ANY, self.check_expr(args[0]))
        if c == "is_ok":
            if len(args) != 1 or not isinstance(self.check_expr(args[0]), ResultType):
                raise NoetherError("TypeError", "'is_ok' expects Result<T, E>", expr.span)
            return T_BOOL
        if c == "unwrap":
            if len(args) != 1: raise NoetherError("TypeError", "'unwrap' expects 1 argument", expr.span)
            rt = self.check_expr(args[0])
            if not isinstance(rt, ResultType): raise NoetherError("TypeError", "'unwrap' expects Result<T, E>", expr.span)
            return rt.ok_type
        if c == "unwrap_or":
            if len(args) != 2: raise NoetherError("TypeError", "'unwrap_or' expects 2 arguments", expr.span)
            rt, dt = self.check_expr(args[0]), self.check_expr(args[1])
            if not isinstance(rt, ResultType): raise NoetherError("TypeError", "'unwrap_or' expects Result<T, E>", expr.span)
            if not types_compatible(rt.ok_type, dt): raise NoetherError("TypeError", "'unwrap_or' default incompatible", expr.span)
            return dt if isinstance(rt.ok_type, AnyType) else rt.ok_type

        # --- Hybrid Simulation + Phase 4 Integrator Structural Compatibility ---
        if c == "simulate":
            if len(args) not in (3, 4):
                raise NoetherError("TypeError", "'simulate(System, duration, dt, [method])' expects 3 or 4 arguments", expr.span)
            if not isinstance(args[0], ast.VarExpr) or args[0].name not in self.hybrids:
                raise NoetherError("HybridError", "First argument to 'simulate' must be a declared hybrid system name", args[0].span)
            h = self.hybrids[args[0].name]
            if not types_compatible(QuantityType(DIM_S), self.check_expr(args[1])):
                raise NoetherError("TimeDimensionError", "Simulation duration must have dimension [s]", args[1].span)
            if not types_compatible(QuantityType(DIM_S), self.check_expr(args[2])):
                raise NoetherError("TimeDimensionError", "Simulation time step dt must have dimension [s]", args[2].span)
            # v1.2 Static constant validation of duration >= 0 and dt > 0
            def _const_num(ex):
                if isinstance(ex, ast.UnitAnnotExpr):
                    v = _const_num(ex.expr)
                    return None if v is None else v * self.unit_scales.get(id(ex), 1.0)
                if isinstance(ex, (ast.FloatLit, ast.IntLit)):
                    return float(ex.value)
                if isinstance(ex, ast.UnaryOp) and ex.op == "-":
                    v = _const_num(ex.operand)
                    return None if v is None else -v
                return None
            _dur_c = _const_num(args[1])
            if _dur_c is not None and _dur_c < 0.0:
                raise NoetherError("SimulationConfigError", f"Simulation duration must be non-negative, got {_dur_c}", args[1].span)
            _dt_c = _const_num(args[2])
            if _dt_c is not None and _dt_c <= 0.0:
                raise NoetherError("SimulationConfigError", f"Simulation time step dt must be strictly positive, got {_dt_c}", args[2].span)
            method_str = "rk4"
            if len(args) == 4:
                mt = self.check_expr(args[3])
                if mt != T_STR:
                    raise NoetherError("TypeError", "Integrator method must be str", args[3].span)
                if isinstance(args[3], ast.StrLit):
                    method_str = args[3].value
            chk = analyze_integrator_compatibility(h, method_str)
            if not chk.compatible:
                raise NoetherError("IntegratorCompatibilityError", chk.message, expr.span)
            self.report.proven_static.append(chk.message)
            if chk.warning:
                self.report.warnings.append(chk.warning)
            if h.name in self.dae_results and self.dae_results[h.name].baumgarte_stabilized and method_str in ("rk4", "rk45"):
                dt_node = args[2].expr if isinstance(args[2], ast.UnitAnnotExpr) else args[2]
                if isinstance(dt_node, (ast.FloatLit, ast.IntLit)):
                    dt_val = float(dt_node.value) * self.unit_scales.get(id(args[2]), 1.0)
                    if h.baumgarte_alpha * dt_val > 0.5:
                        self.report.warnings.append(
                            f"Hybrid '{h.name}': Baumgarte product alpha*dt = {h.baumgarte_alpha * dt_val:.3f} > 0.5 with explicit '{method_str}'; consider smaller dt, smaller baumgarte alpha, or L-stable 'radau'."
                        )
            return T_F64

        target_fn = None
        if c in self.generic_fns or c in self.functions:
            target_fn = c
        elif c in self.fn_aliases:
            cands = self.fn_aliases[c]
            if len(cands) > 1:
                raise NoetherError(
                    "AmbiguousCallError",
                    f"Ambiguous call to '{c}': defined in multiple imported modules ({', '.join(cands)}). Qualify the call (e.g., '{cands[0]}(...)').",
                    expr.span,
                )
            target_fn = cands[0]

        if target_fn is not None:
            fn_mod, fn_pub = self.fn_meta.get(target_fn, (None, True))
            if fn_mod is not None and fn_mod in self.pub_modules and not fn_pub and self.current_module != fn_mod:
                raise NoetherError(
                    "VisibilityError",
                    f"Function '{target_fn}' is private to module '{fn_mod}'.",
                    expr.span,
                    hint=f"Mark it `pub fn` in module '{fn_mod}' to export it.",
                )

        if target_fn is not None and target_fn in self.generic_fns:
            return self.instantiate_generic_call(target_fn, expr)

        if target_fn is not None and target_fn in self.functions:
            params, ret = self.functions[target_fn]
            if len(args) != len(params):
                raise NoetherError("TypeError", f"Function '{target_fn}' expects {len(params)} arguments, got {len(args)}", expr.span)
            for arg_expr, (pname, ptype) in zip(args, params):
                at = self.check_expr(arg_expr)
                if not types_compatible(ptype, at):
                    raise NoetherError("TypeError", f"Argument '{pname}' of '{target_fn}' expects {ptype}, got {at}", arg_expr.span)
            self.call_mangles[id(expr)] = target_fn.replace("::", "__")
            return ret

        raise NoetherError("NameError", f"Unknown function '{c}'", expr.span)

    def instantiate_generic_call(self, fn_name: str, expr: ast.CallExpr) -> NType:
        gfn = self.generic_fns[fn_name]
        if len(expr.args) != len(gfn.params):
            raise NoetherError("TypeError", f"Generic function '{fn_name}' expects {len(gfn.params)} arguments, got {len(expr.args)}", expr.span)
        arg_types = [self.check_expr(a) for a in expr.args]
        tparams = set(gfn.type_params)
        dim_bindings: Dict[str, Dimension] = {}
        frame_bindings: Dict[str, str] = {}

        def unify_dim(pat_dim: ast.DimExpr, actual_dim: Dimension, span: Span) -> None:
            const_d, var_exps = _extract_dim_pattern(pat_dim, tparams)
            if not var_exps:
                if const_d != actual_dim:
                    raise NoetherError("DimensionMismatchError", f"Expected dimension {const_d}, got {actual_dim}", span)
                return
            if len(var_exps) == 1:
                vname, coeff = next(iter(var_exps.items()))
                inferred = (actual_dim / const_d) ** (Fraction(1) / coeff)
                if vname in dim_bindings:
                    if dim_bindings[vname] != inferred:
                        raise NoetherError(
                            "GenericUnificationError",
                            f"Generic dimension parameter '{vname}' conflicted in call to '{fn_name}': inferred {dim_bindings[vname]} vs {inferred}",
                            span,
                        )
                else:
                    dim_bindings[vname] = inferred
            else:
                # Multiple dim vars in one pattern: check consistency once bound
                rem = actual_dim / const_d
                unbound = []
                for vn, coeff in var_exps.items():
                    if vn in dim_bindings:
                        rem = rem / (dim_bindings[vn] ** coeff)
                    else:
                        unbound.append((vn, coeff))
                if len(unbound) == 1:
                    vn, coeff = unbound[0]
                    dim_bindings[vn] = rem ** (Fraction(1) / coeff)
                elif len(unbound) == 0:
                    if not rem.is_dimensionless():
                        raise NoetherError("GenericUnificationError", f"Dimension constraint failed in call to '{fn_name}'", span)
                else:
                    raise NoetherError("GenericUnificationError", f"Cannot uniquely infer multiple unbound dimension variables in '{fn_name}'", span)

        for (pnode, atype, aexpr) in zip(gfn.params, arg_types, expr.args):
            pt = pnode.type_expr
            if isinstance(pt, ast.QuantityTypeExpr):
                if isinstance(atype, QuantityType):
                    unify_dim(pt.dim, atype.dim, aexpr.span)
                elif atype == T_F64:
                    unify_dim(pt.dim, DIM_ONE, aexpr.span)
                else:
                    raise NoetherError("TypeError", f"Generic parameter '{pnode.name}' expects Quantity, got {atype}", aexpr.span)
            elif isinstance(pt, ast.Vec3TypeExpr):
                if not isinstance(atype, Vec3Type):
                    raise NoetherError("TypeError", f"Generic parameter '{pnode.name}' expects Vec3, got {atype}", aexpr.span)
                unify_dim(pt.dim, atype.dim, aexpr.span)
                if pt.frame in tparams:
                    if pt.frame in frame_bindings:
                        if frame_bindings[pt.frame] != atype.frame:
                            raise NoetherError(
                                "FrameMismatchError",
                                f"Generic frame parameter '{pt.frame}' conflicted in '{fn_name}': '{frame_bindings[pt.frame]}' vs '{atype.frame}'",
                                aexpr.span,
                            )
                    else:
                        frame_bindings[pt.frame] = atype.frame
                elif pt.frame != atype.frame:
                    raise NoetherError("FrameMismatchError", f"Expected frame '{pt.frame}', got '{atype.frame}'", aexpr.span)
            elif isinstance(pt, ast.ConservedTypeExpr):
                if not isinstance(atype, ConservedType):
                    raise NoetherError("TypeError", f"Generic parameter '{pnode.name}' expects conserved<Dim>, got {atype}", aexpr.span)
                unify_dim(pt.dim, atype.dim, aexpr.span)
            elif isinstance(pt, ast.GenericStructTypeExpr):
                if not isinstance(atype, StructType) or not atype.name.startswith(pt.name + "__"):
                    raise NoetherError("TypeError", f"Argument '{pnode.name}' expects generic struct {pt.name}<...>, got {atype}", aexpr.span)
                schema = self.structs[atype.name]
                gstruct = self.generic_structs[pt.name]
                # Unify each type_arg of GenericStructTypeExpr against concrete struct's bound params
                # Extract field patterns directly via concrete struct field types!
                # Map gstruct.type_params -> concrete values by matching gstruct fields against schema:
                gs_params = set(gstruct.type_params)
                for (gs_fn, gs_ft), (targ) in zip(gstruct.fields, [None]*len(gstruct.fields)):
                    pass
                # Simpler & general: unify every field of gstruct against schema, then match pt.type_args
                gs_dim_b: Dict[str, Dimension] = {}
                gs_fr_b: Dict[str, str] = {}
                for fname, fte in gstruct.fields:
                    conc_t = schema[fname]
                    if isinstance(fte, ast.QuantityTypeExpr) and isinstance(conc_t, QuantityType):
                        cd, ve = _extract_dim_pattern(fte.dim, gs_params)
                        if len(ve) == 1:
                            vn, cf = next(iter(ve.items()))
                            gs_dim_b[vn] = (conc_t.dim / cd) ** (Fraction(1) / cf)
                    elif isinstance(fte, ast.Vec3TypeExpr) and isinstance(conc_t, Vec3Type):
                        cd, ve = _extract_dim_pattern(fte.dim, gs_params)
                        if len(ve) == 1:
                            vn, cf = next(iter(ve.items()))
                            gs_dim_b[vn] = (conc_t.dim / cd) ** (Fraction(1) / cf)
                        if fte.frame in gs_params:
                            gs_fr_b[fte.frame] = conc_t.frame
                for tp_name, targ_dim in zip(gstruct.type_params, pt.type_args):
                    if tp_name in gs_dim_b:
                        unify_dim(targ_dim, gs_dim_b[tp_name], aexpr.span)
                    elif tp_name in gs_fr_b and isinstance(targ_dim, ast.DimUnit):
                        if targ_dim.name in tparams:
                            if targ_dim.name in frame_bindings and frame_bindings[targ_dim.name] != gs_fr_b[tp_name]:
                                raise NoetherError("FrameMismatchError", f"Generic frame '{targ_dim.name}' conflicted", aexpr.span)
                            frame_bindings[targ_dim.name] = gs_fr_b[tp_name]
                        elif targ_dim.name != gs_fr_b[tp_name]:
                            raise NoetherError("FrameMismatchError", f"Expected frame '{targ_dim.name}', got '{gs_fr_b[tp_name]}'", aexpr.span)
            else:
                expected = self.resolve_type_expr(pt)
                if not types_compatible(expected, atype):
                    raise NoetherError("TypeError", f"Argument '{pnode.name}' expects {expected}, got {atype}", aexpr.span)

        # Build canonical mangled specialization name
        sig_parts = []
        for tp in gfn.type_params:
            if tp in dim_bindings:
                d = dim_bindings[tp]
                sig_parts.append("D_" + "_".join(f"{e.numerator}d{e.denominator}" for e in d.exps).replace("-", "n"))
            elif tp in frame_bindings:
                sig_parts.append("F_" + frame_bindings[tp])
            else:
                raise NoetherError("GenericUnificationError", f"Could not infer generic parameter '{tp}' in call to '{fn_name}'", expr.span)
        mangled = f"{fn_name.replace('::', '__')}__{'_'.join(sig_parts)}"

        if mangled not in self.monomorphized_fns:
            prev_dv, prev_fv = self.active_dim_vars, self.active_frame_vars
            prev_ret, prev_base = self.current_ret_type, self.fn_scope_base
            self.active_dim_vars = dim_bindings
            self.active_frame_vars = frame_bindings
            try:
                inst_fn = copy.deepcopy(gfn)
                inst_fn.name = mangled
                inst_fn.type_params = []
                inst_params = [(p.name, self.resolve_type_expr(p.type_expr)) for p in inst_fn.params]
                inst_ret = self.resolve_type_expr(inst_fn.return_type) if inst_fn.return_type else T_VOID
                self.current_ret_type = inst_ret
                self.push_scope()
                self.fn_scope_base = len(self.scopes) - 1
                for (pn, pt), pnode in zip(inst_params, inst_fn.params):
                    self.define_var(pn, pt, mutable=False, span=pnode.span)
                for st in inst_fn.body:
                    self.check_stmt(st)
                self.pop_scope(inst_fn.span)
                self.monomorphized_fns[mangled] = (inst_fn, inst_params, inst_ret)
                self.report.proven_static.append(
                    f"Monomorphized generic `{fn_name}<{', '.join(f'{k}={dim_bindings.get(k, frame_bindings.get(k))}' for k in gfn.type_params)}>` -> zero-cost `{mangled}`."
                )
            finally:
                self.active_dim_vars, self.active_frame_vars = prev_dv, prev_fv
                self.current_ret_type, self.fn_scope_base = prev_ret, prev_base

        self.call_mangles[id(expr)] = mangled
        _, _, ret_t = self.monomorphized_fns[mangled]
        return ret_t

    def _collect_unit_scales_only(self, expr: ast.Expr) -> None:
        if isinstance(expr, ast.UnitAnnotExpr):
            _, scale = eval_dim_expr(expr.dim)
            self.unit_scales[id(expr)] = scale
            self._collect_unit_scales_only(expr.expr)
        elif isinstance(expr, ast.UnaryOp):
            self._collect_unit_scales_only(expr.operand)
        elif isinstance(expr, ast.BinOp):
            self._collect_unit_scales_only(expr.left)
            self._collect_unit_scales_only(expr.right)
        elif isinstance(expr, ast.CallExpr):
            for a in expr.args:
                self._collect_unit_scales_only(a)

    def _mangle_generic_struct(self, base: str, type_params: List[str], dim_b: Dict[str, Dimension], fr_b: Dict[str, str], span: Span) -> StructType:
        parts = []
        for tp in type_params:
            if tp in dim_b:
                d = dim_b[tp]
                parts.append("D_" + "_".join(f"{e.numerator}d{e.denominator}" for e in d.exps).replace("-", "n"))
            elif tp in fr_b:
                parts.append("F_" + fr_b[tp])
            else:
                raise NoetherError("GenericUnificationError", f"Could not infer generic struct parameter '{tp}' for '{base}'", span)
        mangled = f"{base}__{'_'.join(parts)}"
        if mangled not in self.structs:
            gs = self.generic_structs[base]
            prev_dv, prev_fv = self.active_dim_vars, self.active_frame_vars
            self.active_dim_vars = dict(prev_dv); self.active_dim_vars.update(dim_b)
            self.active_frame_vars = dict(prev_fv); self.active_frame_vars.update(fr_b)
            try:
                fmap: Dict[str, NType] = {}
                for fname, fte in gs.fields:
                    ft = self.resolve_type_expr(fte)
                    if isinstance(ft, ConservedType):
                        raise NoetherError("ConservationError", "Struct fields cannot hold linear `conserved` values.", gs.span)
                    fmap[fname] = ft
                self.structs[mangled] = fmap
                self.report.proven_static.append(
                    f"Monomorphized generic struct `{base}<{', '.join(f'{k}={dim_b.get(k, fr_b.get(k))}' for k in type_params)}>` -> `{mangled}`."
                )
            finally:
                self.active_dim_vars, self.active_frame_vars = prev_dv, prev_fv
        return StructType(mangled)

    def _instantiate_generic_struct_from_type_args(self, t: ast.GenericStructTypeExpr) -> StructType:
        if t.name not in self.generic_structs:
            raise NoetherError("TypeError", f"Unknown generic struct '{t.name}'", t.span)
        gs = self.generic_structs[t.name]
        if len(t.type_args) != len(gs.type_params):
            raise NoetherError("TypeError", f"Generic struct '{t.name}' expects {len(gs.type_params)} type arguments, got {len(t.type_args)}", t.span)
        dim_b: Dict[str, Dimension] = {}
        fr_b: Dict[str, str] = {}
        # Determine which params are frames vs dimensions by checking gs.fields
        frame_param_names = set()
        for _, fte in gs.fields:
            if isinstance(fte, ast.Vec3TypeExpr) and fte.frame in gs.type_params:
                frame_param_names.add(fte.frame)
        for tp, targ in zip(gs.type_params, t.type_args):
            if tp in frame_param_names:
                if not isinstance(targ, ast.DimUnit):
                    raise NoetherError("FrameError", f"Expected frame name for parameter '{tp}'", targ.span)
                fr = self.active_frame_vars.get(targ.name, targ.name)
                if fr not in self.frames:
                    raise NoetherError("FrameError", f"Undeclared coordinate frame '{fr}'", targ.span)
                fr_b[tp] = fr
            else:
                d, _ = eval_dim_expr(targ, self.active_dim_vars)
                dim_b[tp] = d
        return self._mangle_generic_struct(t.name, gs.type_params, dim_b, fr_b, t.span)

    def _instantiate_generic_struct_from_lit(self, expr: ast.StructLit) -> StructType:
        gs = self.generic_structs[expr.name]
        tparams = set(gs.type_params)
        field_expr_map = {k: v for k, v in expr.fields}
        if set(field_expr_map.keys()) != {k for k, _ in gs.fields}:
            raise NoetherError("TypeError", f"Struct literal '{expr.name}' fields do not match declaration", expr.span)
        dim_b: Dict[str, Dimension] = {}
        fr_b: Dict[str, str] = {}
        for fname, fte in gs.fields:
            fval = field_expr_map[fname]
            ft = self.check_expr(fval)
            if isinstance(fte, ast.QuantityTypeExpr) and isinstance(ft, QuantityType):
                cd, ve = _extract_dim_pattern(fte.dim, tparams)
                if len(ve) == 1:
                    vn, cf = next(iter(ve.items()))
                    inf = (ft.dim / cd) ** (Fraction(1) / cf)
                    if vn in dim_b and dim_b[vn] != inf:
                        raise NoetherError("GenericUnificationError", f"Generic struct '{expr.name}' dimension '{vn}' conflict: {dim_b[vn]} vs {inf}", fval.span)
                    dim_b[vn] = inf
            elif isinstance(fte, ast.Vec3TypeExpr) and isinstance(ft, Vec3Type):
                cd, ve = _extract_dim_pattern(fte.dim, tparams)
                if len(ve) == 1:
                    vn, cf = next(iter(ve.items()))
                    inf = (ft.dim / cd) ** (Fraction(1) / cf)
                    if vn in dim_b and dim_b[vn] != inf:
                        raise NoetherError("GenericUnificationError", f"Generic struct '{expr.name}' dimension '{vn}' conflict: {dim_b[vn]} vs {inf}", fval.span)
                    dim_b[vn] = inf
                if fte.frame in tparams:
                    if fte.frame in fr_b and fr_b[fte.frame] != ft.frame:
                        raise NoetherError("FrameMismatchError", f"Generic struct '{expr.name}' frame '{fte.frame}' conflict: {fr_b[fte.frame]} vs {ft.frame}", fval.span)
                    fr_b[fte.frame] = ft.frame
        st_type = self._mangle_generic_struct(expr.name, gs.type_params, dim_b, fr_b, expr.span)
        schema = self.structs[st_type.name]
        for fname, fval in expr.fields:
            ft = self.expr_types[id(fval)]
            if not types_compatible(schema[fname], ft):
                raise NoetherError("TypeError", f"Field '{fname}' of '{st_type.name}' expects {schema[fname]}, got {ft}", fval.span)
        return st_type
