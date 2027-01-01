"""Abstract Syntax Tree (AST) nodes for Noether."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Union
from .diagnostics import Span
from .dimensions import Dimension


# --- Dimension AST ---
@dataclass
class DimExpr:
    span: Span

@dataclass
class DimUnit(DimExpr):
    name: str

@dataclass
class DimOne(DimExpr):
    pass

@dataclass
class DimPow(DimExpr):
    base: DimExpr
    exp: int

@dataclass
class DimFracPow(DimExpr):
    base: DimExpr
    num: int
    den: int

@dataclass
class DimBinOp(DimExpr):
    op: str  # '*' or '/'
    left: DimExpr
    right: DimExpr


# --- Type AST ---
@dataclass
class TypeExpr:
    span: Span

@dataclass
class SimpleType(TypeExpr):
    name: str  # f64, i64, bool, str, void, or struct name

@dataclass
class QuantityTypeExpr(TypeExpr):
    dim: DimExpr

@dataclass
class Vec3TypeExpr(TypeExpr):
    dim: DimExpr
    frame: str

@dataclass
class TransformTypeExpr(TypeExpr):
    from_frame: str
    to_frame: str

@dataclass
class ConservedTypeExpr(TypeExpr):
    dim: DimExpr

@dataclass
class ResultTypeExpr(TypeExpr):
    ok_type: TypeExpr
    err_type: TypeExpr

@dataclass
class ListTypeExpr(TypeExpr):
    elem_type: TypeExpr
    fixed_len: Optional[int] = None


# --- Expressions ---
@dataclass
class Expr:
    span: Span

@dataclass
class IntLit(Expr):
    value: int

@dataclass
class FloatLit(Expr):
    value: float

@dataclass
class BoolLit(Expr):
    value: bool

@dataclass
class StrLit(Expr):
    value: str

@dataclass
class VarExpr(Expr):
    name: str

@dataclass
class UnaryOp(Expr):
    op: str  # '-', '!'
    operand: Expr

@dataclass
class BinOp(Expr):
    op: str
    left: Expr
    right: Expr

@dataclass
class UnitAnnotExpr(Expr):
    expr: Expr
    dim: DimExpr
    frame: Optional[str] = None

@dataclass
class CallExpr(Expr):
    callee: str
    args: List[Expr]

@dataclass
class FieldAccess(Expr):
    obj: Expr
    field: str

@dataclass
class IndexExpr(Expr):
    obj: Expr
    index: Expr

@dataclass
class ListLit(Expr):
    elements: List[Expr]

@dataclass
class StructLit(Expr):
    name: str
    fields: List[Tuple[str, Expr]]


# --- Statements ---
@dataclass
class Stmt:
    span: Span

@dataclass
class LetStmt(Stmt):
    name: str
    mutable: bool
    type_annot: Optional[TypeExpr]
    value: Expr

@dataclass
class LetTupleStmt(Stmt):
    names: Tuple[str, str]
    value: Expr

@dataclass
class AssignStmt(Stmt):
    target: Expr  # VarExpr, FieldAccess, or IndexExpr
    value: Expr

@dataclass
class IfStmt(Stmt):
    cond: Expr
    then_block: List[Stmt]
    else_block: Optional[List[Stmt]] = None

@dataclass
class WhileStmt(Stmt):
    cond: Expr
    body: List[Stmt]

@dataclass
class ForStmt(Stmt):
    var: str
    start: Expr
    end: Expr
    body: List[Stmt]

@dataclass
class ReturnStmt(Stmt):
    value: Optional[Expr]

@dataclass
class ExprStmt(Stmt):
    expr: Expr


# --- Top-Level Declarations ---
@dataclass
class TopItem:
    span: Span

@dataclass
class ImportDecl(TopItem):
    path: List[str]

@dataclass
class FrameDecl(TopItem):
    name: str

@dataclass
class PortDecl(TopItem):
    name: str
    effort_dim: DimExpr
    flow_dim: DimExpr

@dataclass
class GenericStructTypeExpr(TypeExpr):
    name: str
    type_args: List[DimExpr]

@dataclass
class StructDecl(TopItem):
    name: str
    fields: List[Tuple[str, TypeExpr]]
    type_params: List[str] = field(default_factory=list)
    is_pub: bool = False

@dataclass
class Param:
    name: str
    type_expr: TypeExpr
    span: Span

@dataclass
class FnDecl(TopItem):
    name: str
    params: List[Param]
    return_type: Optional[TypeExpr]
    body: List[Stmt]
    type_params: List[str] = field(default_factory=list)
    module_path: Optional[str] = None
    is_pub: bool = False

    @property
    def canonical_name(self) -> str:
        return f"{self.module_path}::{self.name}" if self.module_path else self.name

@dataclass
class HybridVar:
    kind: str  # 'param', 'state', 'input'
    name: str
    type_expr: Optional[TypeExpr]
    init: Expr
    span: Span

@dataclass
class DerEq:
    state_name: str
    rhs: Expr
    span: Span

@dataclass
class TickBlock:
    period: Expr
    body: List[Stmt]
    span: Span

@dataclass
class BalanceContract:
    name: str
    in_expr: Expr
    out_expr: Expr
    loss_expr: Expr
    tol_expr: Expr
    span: Span

@dataclass
class ProveClause:
    is_passive: bool
    expr: Optional[Expr]
    span: Span

@dataclass
class EventTransition:
    guard: Expr
    body: List[Stmt]
    span: Span
    injects_energy: bool = False

@dataclass
class AlgEq:
    lhs: Expr
    rhs: Expr
    span: Span

@dataclass
class HybridDecl(TopItem):
    name: str
    vars: List[HybridVar] = field(default_factory=list)
    algs: List[HybridVar] = field(default_factory=list)
    alg_eqs: List[AlgEq] = field(default_factory=list)
    ders: List[DerEq] = field(default_factory=list)
    energy_expr: Optional[Expr] = None
    balances: List[BalanceContract] = field(default_factory=list)
    assumptions: List[Expr] = field(default_factory=list)
    constraints: List[Expr] = field(default_factory=list)
    proofs: List[ProveClause] = field(default_factory=list)
    events: List[EventTransition] = field(default_factory=list)
    tick: Optional[TickBlock] = None
    invariants: List[Expr] = field(default_factory=list)
    baumgarte_alpha: float = 5.0

@dataclass
class ExposedPort:
    name: str
    port_type: str
    span: Span

@dataclass
class ComponentDecl(TopItem):
    name: str
    ports: List[ExposedPort] = field(default_factory=list)
    assumptions: List[Expr] = field(default_factory=list)
    guarantees: List[Expr] = field(default_factory=list)
    guarantees_passive: bool = False

@dataclass
class SystemPart:
    name: str
    component_type: str
    span: Span

@dataclass
class SystemConnection:
    src_part: str
    src_port: str
    dst_part: str
    dst_port: str
    span: Span

@dataclass
class SystemDecl(TopItem):
    name: str
    parts: List[SystemPart] = field(default_factory=list)
    connections: List[SystemConnection] = field(default_factory=list)


@dataclass
class Program:
    items: List[Union[TopItem, Stmt]]
    file: str = "<input>"
