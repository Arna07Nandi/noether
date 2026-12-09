"""Static Type, SI Dimensional, 3D Frame, Port-Conjugacy, and Linear Conservation Checker."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple, Union
from . import ast_nodes as ast
from .diagnostics import NoetherError, Span
from .dimensions import (
    DIM_J, DIM_M, DIM_ONE, DIM_RAD, DIM_S, DIM_W,
    Dimension, UNIT_TABLE, is_power_conjugate,
)


# --- Internal Semantic Types ---
@dataclass(frozen=True)
class NType:
    pass

@dataclass(frozen=True)
class PrimType(NType):
    name: str  # "f64", "i64", "bool", "str", "void"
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
    def __str__(self) -> str: return f"[{self.elem_type}]"

@dataclass(frozen=True)
class StructType(NType):
    name: str
    def __str__(self) -> str: return self.name

@dataclass(frozen=True)
class AnyType(NType):
    """Used internally for polymorphic Ok/Err placeholders."""
    def __str__(self) -> str: return "any"


T_F64  = PrimType("f64")
T_I64  = PrimType("i64")
T_BOOL = PrimType("bool")
T_STR  = PrimType("str")
T_VOID = PrimType("void")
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
        return types_compatible(expected.elem_type, actual.elem_type)
    return False


def eval_dim_expr(d: ast.DimExpr) -> Tuple[Dimension, float]:
    """Evaluate a dimension AST expression into (Dimension, SI_scale_factor)."""
    if isinstance(d, ast.DimOne):
        return DIM_ONE, 1.0
    if isinstance(d, ast.DimUnit):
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
        base_dim, base_scale = eval_dim_expr(d.base)
        return base_dim ** d.exp, base_scale ** d.exp
    if isinstance(d, ast.DimBinOp):
        ld, ls = eval_dim_expr(d.left)
        rd, rs = eval_dim_expr(d.right)
        if d.op == "*":
            return ld * rd, ls * rs
        if d.op == "/":
            return ld / rd, ls / rs
    raise NoetherError("DimensionError", "Invalid dimension expression", d.span)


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
        self.in_loop_depth: int = 0
        self.current_ret_type: Optional[NType] = None
        # Side-table of resolved expression types & unit scales for IR lowering
        self.expr_types: Dict[int, NType] = {}
        self.unit_scales: Dict[int, float] = {}

    def resolve_type_expr(self, t: ast.TypeExpr) -> NType:
        if isinstance(t, ast.SimpleType):
            if t.name in ("f64", "i64", "bool", "str", "void"):
                return PrimType(t.name)
            if t.name in self.structs:
                return StructType(t.name)
            raise NoetherError("TypeError", f"Unknown type '{t.name}'", t.span)
        if isinstance(t, ast.QuantityTypeExpr):
            dim, _ = eval_dim_expr(t.dim)
            return QuantityType(dim)
        if isinstance(t, ast.Vec3TypeExpr):
            dim, _ = eval_dim_expr(t.dim)
            if t.frame not in self.frames:
                raise NoetherError(
                    "FrameError",
                    f"Undeclared coordinate frame '{t.frame}'",
                    t.span,
                    hint=f"Declare `frame {t.frame};` at top level before using it.",
                )
            return Vec3Type(dim, t.frame)
        if isinstance(t, ast.TransformTypeExpr):
            for f in (t.from_frame, t.to_frame):
                if f not in self.frames:
                    raise NoetherError("FrameError", f"Undeclared coordinate frame '{f}'", t.span)
            return TransformType(t.from_frame, t.to_frame)
        if isinstance(t, ast.ConservedTypeExpr):
            dim, _ = eval_dim_expr(t.dim)
            return ConservedType(dim)
        if isinstance(t, ast.ResultTypeExpr):
            return ResultType(self.resolve_type_expr(t.ok_type), self.resolve_type_expr(t.err_type))
        if isinstance(t, ast.ListTypeExpr):
            elem = self.resolve_type_expr(t.elem_type)
            if isinstance(elem, ConservedType):
                raise NoetherError(
                    "ConservationError",
                    "Dynamic lists of `conserved<Dim>` are disallowed in v0.1 to guarantee static linearity.",
                    t.span,
                )
            return ListType(elem)
        raise NoetherError("TypeError", "Invalid type expression", t.span)

    def push_scope(self) -> None:
        self.scopes.append({})

    def pop_scope(self, closing_span: Span) -> None:
        scope = self.scopes.pop()
        for v in scope.values():
            if isinstance(v.ntype, ConservedType) and not v.consumed:
                raise NoetherError(
                    "ConservationError",
                    f"Conserved physical quantity '{v.name}' of type {v.ntype} was silently dropped at end of scope (conservation violation!)",
                    v.span,
                    hint=f"Transfer '{v.name}', merge it, return it, or explicitly call `dissipate({v.name});` to account for losses.",
                )

    def define_var(self, name: str, ntype: NType, mutable: bool, span: Span) -> None:
        self.scopes[-1][name] = VarInfo(name=name, ntype=ntype, mutable=mutable, span=span)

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
                f"Conserved quantity '{v.name}' ({v.ntype}) has already been consumed — duplicating physical quantities violates conservation!",
                expr.span,
                hint=f"'{v.name}' was previously consumed at line {v.consumed_at.line if v.consumed_at else '?'}. Use `split()` to divide or `measure()` to read without consuming.",
            )
        if not borrow:
            if self.in_loop_depth > 0 and scope_idx < len(self.scopes) - 1:
                raise NoetherError(
                    "ConservationError",
                    f"Cannot consume outer conserved quantity '{v.name}' inside a loop body (would execute 0 or N times).",
                    expr.span,
                )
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

    # --- Program Entry ---
    def check_program(self, prog: ast.Program) -> None:
        # Pass 1: register frames, ports, structs, hybrids, function signatures
        for item in prog.items:
            if isinstance(item, ast.FrameDecl):
                self.frames.add(item.name)
            elif isinstance(item, ast.PortDecl):
                edim, _ = eval_dim_expr(item.effort_dim)
                fdim, _ = eval_dim_expr(item.flow_dim)
                if not is_power_conjugate(edim, fdim):
                    prod = edim * fdim
                    raise NoetherError(
                        "PortConjugacyError",
                        f"Port '{item.name}' is not power-conjugate: effort ({edim}) * flow ({fdim}) = {prod}, expected Power W (kg*m^2/s^3).",
                        item.span,
                        hint="Port-Hamiltonian ports must pair effort and flow whose product is Power (e.g., V*A, N*(m/s), (N*m)*(rad/s)).",
                    )
                self.ports[item.name] = (edim, fdim)
            elif isinstance(item, ast.StructDecl):
                self.structs[item.name] = {}

        # Resolve struct fields
        for item in prog.items:
            if isinstance(item, ast.StructDecl):
                fmap: Dict[str, NType] = {}
                for fname, ftype_expr in item.fields:
                    ft = self.resolve_type_expr(ftype_expr)
                    if isinstance(ft, ConservedType):
                        raise NoetherError("ConservationError", "Struct fields cannot hold linear `conserved` values in v0.1.", item.span)
                    fmap[fname] = ft
                self.structs[item.name] = fmap

        # Register function signatures & hybrids
        for item in prog.items:
            if isinstance(item, ast.FnDecl):
                params = [(p.name, self.resolve_type_expr(p.type_expr)) for p in item.params]
                ret = self.resolve_type_expr(item.return_type) if item.return_type else T_VOID
                self.functions[item.name] = (params, ret)
            elif isinstance(item, ast.HybridDecl):
                self.hybrids[item.name] = item

        # Pass 2: check bodies & top-level statements
        for item in prog.items:
            if isinstance(item, ast.FnDecl):
                self.check_fn(item)
            elif isinstance(item, ast.HybridDecl):
                self.check_hybrid(item)
            elif isinstance(item, ast.Stmt):
                self.check_stmt(item)

        # Ensure no leaked top-level conserved variables
        self.pop_scope(Span(prog.file, 1, 1, 1))
        self.scopes.append({})

    def check_fn(self, fn: ast.FnDecl) -> None:
        params, ret = self.functions[fn.name]
        prev_ret = self.current_ret_type
        self.current_ret_type = ret
        self.push_scope()
        for (pname, ptype), pnode in zip(params, fn.params):
            self.define_var(pname, ptype, mutable=False, span=pnode.span)
        for st in fn.body:
            self.check_stmt(st)
        self.pop_scope(fn.span)
        self.current_ret_type = prev_ret

    def check_hybrid(self, h: ast.HybridDecl) -> None:
        self.push_scope()
        states: Dict[str, NType] = {}
        # Register params, states, inputs
        for v in h.vars:
            vt = self.resolve_type_expr(v.type_expr)
            init_t = self.check_expr(v.init)
            if not types_compatible(vt, init_t):
                raise NoetherError("TypeError", f"Hybrid {v.kind} '{v.name}' declared as {vt}, initialized with {init_t}", v.span)
            self.define_var(v.name, vt, mutable=(v.kind in ("state", "input")), span=v.span)
            if v.kind == "state":
                states[v.name] = vt
        # Built-in simulation time `t` inside hybrid system
        self.define_var("t", QuantityType(DIM_S), mutable=False, span=h.span)

        # Verify derivative equations: dim(der x) == dim(x) / s
        for d in h.ders:
            if d.state_name not in states:
                raise NoetherError("HybridError", f"'der {d.state_name}' refers to undeclared state '{d.state_name}'", d.span)
            st_type = states[d.state_name]
            rhs_t = self.check_expr(d.rhs)
            if isinstance(st_type, QuantityType):
                expected_der = QuantityType(st_type.dim / DIM_S)
            elif st_type == T_F64:
                expected_der = QuantityType(DIM_ONE / DIM_S)
            else:
                raise NoetherError("HybridError", f"State '{d.state_name}' of type {st_type} cannot have a continuous derivative", d.span)
            if not types_compatible(expected_der, rhs_t):
                raise NoetherError(
                    "DerivativeDimensionError",
                    f"Derivative 'der {d.state_name}' must have dimension {expected_der}, got {rhs_t}",
                    d.span,
                    hint=f"Because '{d.state_name}' has type {st_type}, its time derivative d({d.state_name})/dt must have units ({st_type})/s.",
                )

        # Verify Hamiltonian energy expression has dimension J (Joules)
        if h.energy_expr is not None:
            et = self.check_expr(h.energy_expr)
            if not types_compatible(QuantityType(DIM_J), et):
                raise NoetherError(
                    "EnergyDimensionError",
                    f"Hybrid 'energy' Hamiltonian must have dimension J (kg*m^2/s^2), got {et}",
                    h.energy_expr.span,
                )

        # Verify discrete tick block
        if h.tick is not None:
            pt = self.check_expr(h.tick.period)
            if not types_compatible(QuantityType(DIM_S), pt):
                raise NoetherError("TimeDimensionError", f"'tick every' period must have dimension s (time), got {pt}", h.tick.span)
            self.push_scope()
            for st in h.tick.body:
                self.check_stmt(st)
            self.pop_scope(h.tick.span)

        # Verify invariants
        for inv in h.invariants:
            it = self.check_expr(inv)
            if it != T_BOOL:
                raise NoetherError("TypeError", f"Hybrid 'invariant' must be bool, got {it}", inv.span)

        self.pop_scope(h.span)

    def check_stmt(self, st: ast.Stmt) -> None:
        if isinstance(st, ast.LetStmt):
            vt = self.check_expr(st.value)
            if st.type_annot is not None:
                ann = self.resolve_type_expr(st.type_annot)
                if not types_compatible(ann, vt):
                    raise NoetherError("TypeError", f"Cannot assign {vt} to '{st.name}' of declared type {ann}", st.span)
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
                    raise NoetherError("MutabilityError", f"Cannot assign to immutable variable '{v.name}' (declare with `let mut`)", st.span)
                if isinstance(v.ntype, ConservedType):
                    raise NoetherError("ConservationError", f"Cannot overwrite conserved variable '{v.name}' via assignment", st.span)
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
            for s in st.then_block:
                self.check_stmt(s)
            self.pop_scope(st.span)
            after_then = self.snapshot_linear_state()

            self.restore_linear_state(before)
            if st.else_block is not None:
                self.push_scope()
                for s in st.else_block:
                    self.check_stmt(s)
                self.pop_scope(st.span)
            after_else = self.snapshot_linear_state()

            # Enforce strict linear conservation agreement across branches
            for key in before:
                if after_then.get(key, (False, None))[0] != after_else.get(key, (False, None))[0]:
                    _, vname = key
                    raise NoetherError(
                        "ConservationError",
                        f"Conserved quantity '{vname}' is consumed in one branch of `if/else` but not the other!",
                        st.span,
                        hint="Both branches of an `if/else` must identically consume (or both preserve) every outer conserved resource.",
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
            if st.value is None:
                rt = T_VOID
            else:
                rt = self.check_expr(st.value)
            if self.current_ret_type is not None and not types_compatible(self.current_ret_type, rt):
                raise NoetherError("TypeError", f"Function expects return type {self.current_ret_type}, got {rt}", st.span)
            return

        if isinstance(st, ast.ExprStmt):
            t = self.check_expr(st.expr)
            if isinstance(t, ConservedType):
                raise NoetherError(
                    "ConservationError",
                    f"Unused conserved expression of type {t} cannot be discarded!",
                    st.span,
                    hint="Bind it to a variable or pass it to `dissipate(...)`.",
                )
            return

    def check_expr(self, expr: ast.Expr, borrow_linear: bool = False) -> NType:
        t = self._check_expr_inner(expr, borrow_linear=borrow_linear)
        self.expr_types[id(expr)] = t
        return t

    def _check_expr_inner(self, expr: ast.Expr, borrow_linear: bool = False) -> NType:
        if isinstance(expr, ast.IntLit):
            return T_I64
        if isinstance(expr, ast.FloatLit):
            return T_F64
        if isinstance(expr, ast.BoolLit):
            return T_BOOL
        if isinstance(expr, ast.StrLit):
            return T_STR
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
                    raise NoetherError("TypeError", f"Operator '{op}' requires bool operands, got {lt} and {rt}", expr.span)
                return T_BOOL

            if op in ("+", "-"):
                if lt == T_STR and rt == T_STR and op == "+":
                    return T_STR
                if lt == T_I64 and rt == T_I64:
                    return T_I64
                if lt == T_F64 and rt == T_F64:
                    return T_F64
                if isinstance(lt, QuantityType) and isinstance(rt, QuantityType):
                    if lt.dim != rt.dim:
                        raise NoetherError(
                            "DimensionMismatchError",
                            f"Cannot apply '{op}' to incompatible physical dimensions: {lt.dim} and {rt.dim}",
                            expr.span,
                            hint="Only quantities with identical SI dimensions can be added or subtracted.",
                        )
                    return lt
                if isinstance(lt, Vec3Type) and isinstance(rt, Vec3Type):
                    if lt.frame != rt.frame:
                        raise NoetherError(
                            "FrameMismatchError",
                            f"Cannot apply '{op}' to vectors in different coordinate frames: '{lt.frame}' vs '{rt.frame}'",
                            expr.span,
                            hint=f"Use `apply(tf, v)` with a `Transform<{rt.frame} -> {lt.frame}>` before combining.",
                        )
                    if lt.dim != rt.dim:
                        raise NoetherError(
                            "DimensionMismatchError",
                            f"Cannot apply '{op}' to Vec3 with different dimensions: {lt.dim} vs {rt.dim}",
                            expr.span,
                        )
                    return lt
                raise NoetherError("TypeError", f"Cannot apply '{op}' to {lt} and {rt}", expr.span)

            if op == "*":
                if lt == T_I64 and rt == T_I64:
                    return T_I64
                if lt == T_F64 and rt == T_F64:
                    return T_F64
                if isinstance(lt, QuantityType) and isinstance(rt, QuantityType):
                    prod = lt.dim * rt.dim
                    # Auto-resolve rotational power (N*m * rad/s -> W)
                    if prod.without_rad() == DIM_W and prod.exps[7] == 1:
                        prod = DIM_W
                    return T_F64 if prod.is_dimensionless() else QuantityType(prod)
                if isinstance(lt, QuantityType) and rt in (T_F64, T_I64):
                    return lt
                if lt in (T_F64, T_I64) and isinstance(rt, QuantityType):
                    return rt
                if isinstance(lt, Vec3Type) and rt in (T_F64, T_I64):
                    return lt
                if lt in (T_F64, T_I64) and isinstance(rt, Vec3Type):
                    return rt
                if isinstance(lt, Vec3Type) and isinstance(rt, QuantityType):
                    return Vec3Type(lt.dim * rt.dim, lt.frame)
                if isinstance(lt, QuantityType) and isinstance(rt, Vec3Type):
                    return Vec3Type(lt.dim * rt.dim, rt.frame)
                raise NoetherError("TypeError", f"Cannot multiply {lt} and {rt}", expr.span)

            if op == "/":
                if lt == T_I64 and rt == T_I64:
                    return T_I64
                if lt == T_F64 and rt == T_F64:
                    return T_F64
                if isinstance(lt, QuantityType) and isinstance(rt, QuantityType):
                    q = lt.dim / rt.dim
                    return T_F64 if q.is_dimensionless() else QuantityType(q)
                if isinstance(lt, QuantityType) and rt in (T_F64, T_I64):
                    return lt
                if lt in (T_F64, T_I64) and isinstance(rt, QuantityType):
                    return QuantityType(DIM_ONE / rt.dim)
                if isinstance(lt, Vec3Type) and rt in (T_F64, T_I64):
                    return lt
                if isinstance(lt, Vec3Type) and isinstance(rt, QuantityType):
                    return Vec3Type(lt.dim / rt.dim, lt.frame)
                raise NoetherError("TypeError", f"Cannot divide {lt} by {rt}", expr.span)

            if op == "%":
                if lt == T_I64 and rt == T_I64:
                    return T_I64
                raise NoetherError("TypeError", f"Modulo '%' requires i64 operands, got {lt} and {rt}", expr.span)

            if op in ("<", "<=", ">", ">=", "==", "!="):
                if types_compatible(lt, rt):
                    return T_BOOL
                if isinstance(lt, QuantityType) and isinstance(rt, QuantityType):
                    raise NoetherError(
                        "DimensionMismatchError",
                        f"Cannot compare incompatible dimensions: {lt.dim} {op} {rt.dim}",
                        expr.span,
                    )
                if isinstance(lt, Vec3Type) and isinstance(rt, Vec3Type) and lt.frame != rt.frame:
                    raise NoetherError(
                        "FrameMismatchError",
                        f"Cannot compare vectors in different frames: '{lt.frame}' vs '{rt.frame}'",
                        expr.span,
                    )
                raise NoetherError("TypeError", f"Cannot compare {lt} and {rt}", expr.span)

        if isinstance(expr, ast.ListLit):
            if not expr.elements:
                return ListType(T_ANY)
            first_t = self.check_expr(expr.elements[0])
            for el in expr.elements[1:]:
                et = self.check_expr(el)
                if not types_compatible(first_t, et):
                    raise NoetherError("TypeError", f"List elements must have matching types: {first_t} vs {et}", el.span)
            return ListType(first_t)

        if isinstance(expr, ast.IndexExpr):
            ot = self.check_expr(expr.obj)
            it = self.check_expr(expr.index)
            if it != T_I64:
                raise NoetherError("TypeError", f"Index must be i64, got {it}", expr.index.span)
            if isinstance(ot, ListType):
                return ot.elem_type
            raise NoetherError("TypeError", f"Cannot index into non-list type {ot}", expr.span)

        if isinstance(expr, ast.StructLit):
            if expr.name not in self.structs:
                raise NoetherError("TypeError", f"Unknown struct '{expr.name}'", expr.span)
            schema = self.structs[expr.name]
            provided = {}
            for fname, fexpr in expr.fields:
                if fname not in schema:
                    raise NoetherError("TypeError", f"Struct '{expr.name}' has no field '{fname}'", fexpr.span)
                ft = self.check_expr(fexpr)
                if not types_compatible(schema[fname], ft):
                    raise NoetherError("TypeError", f"Field '{fname}' of '{expr.name}' expects {schema[fname]}, got {ft}", fexpr.span)
                provided[fname] = True
            missing = [k for k in schema if k not in provided]
            if missing:
                raise NoetherError("TypeError", f"Missing fields in struct '{expr.name}': {', '.join(missing)}", expr.span)
            return StructType(expr.name)

        if isinstance(expr, ast.FieldAccess):
            ot = self.check_expr(expr.obj)
            if isinstance(ot, Vec3Type):
                if expr.field in ("x", "y", "z"):
                    return QuantityType(ot.dim)
                raise NoetherError("TypeError", f"Vec3 has fields x, y, z; got '.{expr.field}'", expr.span)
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

        # --- Built-in I/O ---
        if c == "print":
            for a in args:
                self.check_expr(a, borrow_linear=True)
            return T_VOID

        # --- Built-in Math ---
        if c in ("sin", "cos", "tan"):
            if len(args) != 1:
                raise NoetherError("TypeError", f"'{c}' expects 1 argument", expr.span)
            at = self.check_expr(args[0])
            if at != T_F64 and not (isinstance(at, QuantityType) and (at.dim == DIM_RAD or at.dim.is_dimensionless())):
                raise NoetherError(
                    "DimensionError",
                    f"Trigonometric function '{c}' requires angle in [rad] or dimensionless f64, got {at}",
                    expr.span,
                )
            return T_F64

        if c == "sqrt":
            if len(args) != 1:
                raise NoetherError("TypeError", "'sqrt' expects 1 argument", expr.span)
            at = self.check_expr(args[0])
            if at == T_F64:
                return T_F64
            if isinstance(at, QuantityType):
                sdim = at.dim.sqrt()
                if sdim is None:
                    raise NoetherError("DimensionError", f"Cannot take sqrt of dimension {at.dim} (odd exponent)", expr.span)
                return T_F64 if sdim.is_dimensionless() else QuantityType(sdim)
            raise NoetherError("TypeError", f"'sqrt' expects f64 or Quantity, got {at}", expr.span)

        if c == "abs":
            if len(args) != 1:
                raise NoetherError("TypeError", "'abs' expects 1 argument", expr.span)
            at = self.check_expr(args[0])
            if at in (T_F64, T_I64) or isinstance(at, QuantityType):
                return at
            raise NoetherError("TypeError", f"'abs' not supported on {at}", expr.span)

        if c in ("min", "max"):
            if len(args) != 2:
                raise NoetherError("TypeError", f"'{c}' expects 2 arguments", expr.span)
            t1 = self.check_expr(args[0])
            t2 = self.check_expr(args[1])
            if not types_compatible(t1, t2):
                raise NoetherError("TypeError", f"'{c}' arguments must match: {t1} vs {t2}", expr.span)
            return t1

        if c == "clamp":
            if len(args) != 3:
                raise NoetherError("TypeError", "'clamp(val, lo, hi)' expects 3 arguments", expr.span)
            t1, t2, t3 = self.check_expr(args[0]), self.check_expr(args[1]), self.check_expr(args[2])
            if not (types_compatible(t1, t2) and types_compatible(t1, t3)):
                raise NoetherError("TypeError", f"'clamp' arguments must match: {t1}, {t2}, {t3}", expr.span)
            return t1

        if c == "len":
            if len(args) != 1:
                raise NoetherError("TypeError", "'len' expects 1 argument", expr.span)
            at = self.check_expr(args[0])
            if isinstance(at, ListType) or at == T_STR:
                return T_I64
            raise NoetherError("TypeError", f"'len' requires list or str, got {at}", expr.span)

        # --- Built-in 3D Frames & Vectors ---
        if c == "vec3":
            if len(args) != 3:
                raise NoetherError("TypeError", "'vec3(x, y, z)' expects 3 scalar arguments", expr.span)
            for a in args:
                at = self.check_expr(a)
                if at not in (T_F64, T_I64):
                    raise NoetherError("TypeError", f"'vec3' components must be numeric scalars before unit/frame annotation, got {at}", a.span)
            return Vec3Type(DIM_ONE, "__unframed__")

        if c == "transform":
            # transform(FromFrame, ToFrame, tx, ty, tz, yaw_rad)
            if len(args) != 6:
                raise NoetherError("TypeError", "'transform(From, To, tx, ty, tz, yaw_rad)' expects 6 arguments", expr.span)
            if not isinstance(args[0], ast.VarExpr) or not isinstance(args[1], ast.VarExpr):
                raise NoetherError("FrameError", "First two arguments to 'transform' must be frame names", expr.span)
            f1, f2 = args[0].name, args[1].name
            for f in (f1, f2):
                if f not in self.frames:
                    raise NoetherError("FrameError", f"Undeclared coordinate frame '{f}'", expr.span)
            for a in args[2:5]:
                at = self.check_expr(a)
                if not types_compatible(QuantityType(DIM_M), at):
                    raise NoetherError("DimensionError", f"Transform translation must have length dimension [m], got {at}", a.span)
            yaw_t = self.check_expr(args[5])
            if not types_compatible(QuantityType(DIM_RAD), yaw_t):
                raise NoetherError("DimensionError", f"Transform rotation angle must have dimension [rad], got {yaw_t}", args[5].span)
            return TransformType(f1, f2)

        if c == "apply":
            if len(args) != 2:
                raise NoetherError("TypeError", "'apply(tf, vec)' expects 2 arguments", expr.span)
            tft = self.check_expr(args[0])
            vt = self.check_expr(args[1])
            if not isinstance(tft, TransformType) or not isinstance(vt, Vec3Type):
                raise NoetherError("TypeError", f"'apply' expects (Transform, Vec3), got ({tft}, {vt})", expr.span)
            if tft.from_frame != vt.frame:
                raise NoetherError(
                    "FrameMismatchError",
                    f"Cannot apply Transform<{tft.from_frame} -> {tft.to_frame}> to vector in frame '{vt.frame}'!",
                    expr.span,
                    hint=f"Expected a vector in frame '{tft.from_frame}'.",
                )
            return Vec3Type(vt.dim, tft.to_frame)

        if c == "compose":
            if len(args) != 2:
                raise NoetherError("TypeError", "'compose(tf_bc, tf_ab)' expects 2 arguments", expr.span)
            t1 = self.check_expr(args[0])
            t2 = self.check_expr(args[1])
            if not isinstance(t1, TransformType) or not isinstance(t2, TransformType):
                raise NoetherError("TypeError", f"'compose' expects two Transforms, got ({t1}, {t2})", expr.span)
            if t1.from_frame != t2.to_frame:
                raise NoetherError(
                    "FrameMismatchError",
                    f"Cannot compose Transform<{t1.from_frame} -> {t1.to_frame}> with Transform<{t2.from_frame} -> {t2.to_frame}>: intermediate frames '{t1.from_frame}' and '{t2.to_frame}' do not match!",
                    expr.span,
                )
            return TransformType(t2.from_frame, t1.to_frame)

        if c == "dot":
            if len(args) != 2:
                raise NoetherError("TypeError", "'dot(v1, v2)' expects 2 arguments", expr.span)
            t1 = self.check_expr(args[0])
            t2 = self.check_expr(args[1])
            if not isinstance(t1, Vec3Type) or not isinstance(t2, Vec3Type):
                raise NoetherError("TypeError", f"'dot' expects two Vec3 values, got ({t1}, {t2})", expr.span)
            if t1.frame != t2.frame:
                raise NoetherError("FrameMismatchError", f"Cannot take dot product of vectors in different frames: '{t1.frame}' vs '{t2.frame}'", expr.span)
            prod = t1.dim * t2.dim
            return T_F64 if prod.is_dimensionless() else QuantityType(prod)

        if c == "norm":
            if len(args) != 1:
                raise NoetherError("TypeError", "'norm(v)' expects 1 argument", expr.span)
            vt = self.check_expr(args[0])
            if not isinstance(vt, Vec3Type):
                raise NoetherError("TypeError", f"'norm' expects Vec3, got {vt}", expr.span)
            return QuantityType(vt.dim)

        # --- Built-in Linear Conservation Primitives ---
        if c == "source":
            if len(args) != 1:
                raise NoetherError("TypeError", "'source(qty)' expects 1 Quantity argument", expr.span)
            at = self.check_expr(args[0])
            if not isinstance(at, QuantityType):
                raise NoetherError("TypeError", f"'source' requires a physical Quantity<Dim>, got {at}", expr.span)
            return ConservedType(at.dim)

        if c == "split":
            if len(args) != 2:
                raise NoetherError("TypeError", "'split(conserved_val, ratio)' expects 2 arguments", expr.span)
            ct = self.check_expr(args[0])
            rt = self.check_expr(args[1])
            if not isinstance(ct, ConservedType):
                raise NoetherError("TypeError", f"'split' first argument must be conserved<Dim>, got {ct}", expr.span)
            if rt != T_F64:
                raise NoetherError("TypeError", f"'split' ratio must be f64 in [0.0, 1.0], got {rt}", expr.span)
            return Tuple2Type(ct, ct)

        if c == "merge":
            if len(args) != 2:
                raise NoetherError("TypeError", "'merge(c1, c2)' expects 2 conserved arguments", expr.span)
            t1 = self.check_expr(args[0])
            t2 = self.check_expr(args[1])
            if not isinstance(t1, ConservedType) or not isinstance(t2, ConservedType):
                raise NoetherError("TypeError", f"'merge' requires two conserved<Dim> values, got ({t1}, {t2})", expr.span)
            if t1.dim != t2.dim:
                raise NoetherError("DimensionMismatchError", f"Cannot merge conserved quantities of different dimensions: {t1.dim} vs {t2.dim}", expr.span)
            return t1

        if c == "dissipate":
            if len(args) != 1:
                raise NoetherError("TypeError", "'dissipate(c)' expects 1 conserved argument", expr.span)
            ct = self.check_expr(args[0])
            if not isinstance(ct, ConservedType):
                raise NoetherError("TypeError", f"'dissipate' requires conserved<Dim>, got {ct}", expr.span)
            return T_VOID

        if c == "measure":
            if len(args) != 1:
                raise NoetherError("TypeError", "'measure(c)' expects 1 conserved argument", expr.span)
            ct = self.check_expr(args[0], borrow_linear=True)
            if not isinstance(ct, ConservedType):
                raise NoetherError("TypeError", f"'measure' requires conserved<Dim>, got {ct}", expr.span)
            return QuantityType(ct.dim)

        # --- Built-in Result Error Handling ---
        if c == "Ok":
            if len(args) != 1:
                raise NoetherError("TypeError", "'Ok(val)' expects 1 argument", expr.span)
            return ResultType(self.check_expr(args[0]), T_ANY)

        if c == "Err":
            if len(args) != 1:
                raise NoetherError("TypeError", "'Err(msg)' expects 1 argument", expr.span)
            return ResultType(T_ANY, self.check_expr(args[0]))

        if c == "is_ok":
            if len(args) != 1:
                raise NoetherError("TypeError", "'is_ok(res)' expects 1 argument", expr.span)
            rt = self.check_expr(args[0])
            if not isinstance(rt, ResultType):
                raise NoetherError("TypeError", f"'is_ok' expects Result<T, E>, got {rt}", expr.span)
            return T_BOOL

        if c == "unwrap":
            if len(args) != 1:
                raise NoetherError("TypeError", "'unwrap(res)' expects 1 argument", expr.span)
            rt = self.check_expr(args[0])
            if not isinstance(rt, ResultType):
                raise NoetherError("TypeError", f"'unwrap' expects Result<T, E>, got {rt}", expr.span)
            return rt.ok_type

        if c == "unwrap_or":
            if len(args) != 2:
                raise NoetherError("TypeError", "'unwrap_or(res, default)' expects 2 arguments", expr.span)
            rt = self.check_expr(args[0])
            dt = self.check_expr(args[1])
            if not isinstance(rt, ResultType):
                raise NoetherError("TypeError", f"'unwrap_or' expects Result<T, E>, got {rt}", expr.span)
            if not types_compatible(rt.ok_type, dt):
                raise NoetherError("TypeError", f"'unwrap_or' default {dt} incompatible with Result ok type {rt.ok_type}", expr.span)
            return dt if isinstance(rt.ok_type, AnyType) else rt.ok_type

        # --- Built-in Hybrid Simulation ---
        if c == "simulate":
            # simulate(HybridName, duration_s, dt_s, "rk4" | "symplectic")
            if len(args) not in (3, 4):
                raise NoetherError("TypeError", "'simulate(System, duration, dt, [method])' expects 3 or 4 arguments", expr.span)
            if not isinstance(args[0], ast.VarExpr) or args[0].name not in self.hybrids:
                raise NoetherError("HybridError", f"First argument to 'simulate' must be a declared hybrid system name", args[0].span)
            dur_t = self.check_expr(args[1])
            dt_t = self.check_expr(args[2])
            if not types_compatible(QuantityType(DIM_S), dur_t):
                raise NoetherError("TimeDimensionError", f"Simulation duration must have dimension [s], got {dur_t}", args[1].span)
            if not types_compatible(QuantityType(DIM_S), dt_t):
                raise NoetherError("TimeDimensionError", f"Simulation time step dt must have dimension [s], got {dt_t}", args[2].span)
            if len(args) == 4:
                mt = self.check_expr(args[3])
                if mt != T_STR:
                    raise NoetherError("TypeError", f"Integrator method must be str (\"rk4\" or \"symplectic\"), got {mt}", args[3].span)
            return T_F64  # returns final Hamiltonian energy (or 0.0 if none)

        # --- User-defined functions ---
        if c in self.functions:
            params, ret = self.functions[c]
            if len(args) != len(params):
                raise NoetherError("TypeError", f"Function '{c}' expects {len(params)} arguments, got {len(args)}", expr.span)
            for arg_expr, (pname, ptype) in zip(args, params):
                at = self.check_expr(arg_expr)
                if not types_compatible(ptype, at):
                    raise NoetherError(
                        "TypeError",
                        f"Argument '{pname}' of '{c}' expects {ptype}, got {at}",
                        arg_expr.span,
                    )
            return ret

        raise NoetherError("NameError", f"Unknown function '{c}'", expr.span)
