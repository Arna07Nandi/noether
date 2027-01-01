"""Noether Intermediate Representation (NIR) v0.3 — Monomorphized, Physics-Erased Lowering."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from . import ast_nodes as ast
from .typechecker import (
    ConservedType, ListType, NType, PrimType, QuantityType, ResultType,
    StructType, T_QUAT, TransformType, TypeChecker, Vec3Type,
)


def erase_type(t: NType) -> str:
    if isinstance(t, (QuantityType, ConservedType)): return "f64"
    if isinstance(t, Vec3Type): return "vec3"
    if isinstance(t, TransformType): return "tf"
    if t == T_QUAT: return "quat"
    if isinstance(t, ResultType): return "result"
    if isinstance(t, StructType): return f"struct:{t.name}"
    if isinstance(t, ListType):
        if t.fixed_len is not None: return f"arr:{erase_type(t.elem_type)}:{t.fixed_len}"
        return f"list:{erase_type(t.elem_type)}"
    if isinstance(t, PrimType): return t.name
    return "f64"


@dataclass
class IRStruct:
    name: str
    fields: List[Tuple[str, str]]


@dataclass
class IRFunction:
    name: str
    params: List[Tuple[str, str]]
    ret_type: str
    body: List[ast.Stmt]
    is_monomorphized: bool = False


@dataclass
class IRBalance:
    name: str
    in_expr: ast.Expr
    out_expr: ast.Expr
    loss_expr: ast.Expr
    tol_expr: ast.Expr
    proof_status: str


@dataclass
class IREvent:
    guard: ast.Expr
    body: List[ast.Stmt]


@dataclass
class IRHybrid:
    name: str
    params: List[Tuple[str, ast.Expr]]
    states: List[Tuple[str, ast.Expr]]
    inputs: List[Tuple[str, ast.Expr]]
    ders: List[Tuple[str, ast.Expr]]
    energy_expr: Optional[ast.Expr]
    balances: List[IRBalance]
    events: List[IREvent]
    tick_period: Optional[ast.Expr]
    tick_body: List[ast.Stmt]
    invariants: List[ast.Expr]
    algs: List[Tuple[str, ast.Expr]] = field(default_factory=list)
    alg_eqs: List[Tuple[ast.Expr, ast.Expr]] = field(default_factory=list)
    dae_cf_c: Dict[str, str] = field(default_factory=dict)
    dae_cf_py: Dict[str, str] = field(default_factory=dict)
    jac_c: Optional[List[List[str]]] = None
    jac_py: Optional[List[List[str]]] = None
    jac_cse_c: List[Tuple[str, str]] = field(default_factory=list)


@dataclass
class NIRModule:
    file: str
    frames: List[str] = field(default_factory=list)
    ports: List[Tuple[str, str, str]] = field(default_factory=list)
    structs: List[IRStruct] = field(default_factory=list)
    functions: List[IRFunction] = field(default_factory=list)
    hybrids: List[IRHybrid] = field(default_factory=list)
    top_stmts: List[ast.Stmt] = field(default_factory=list)
    unit_scales: Dict[int, float] = field(default_factory=dict)
    expr_types: Dict[int, NType] = field(default_factory=dict)
    call_mangles: Dict[int, str] = field(default_factory=dict)

    def format_ir(self) -> str:
        lines = [f"; === Noether v1.1 Intermediate Representation (NIR) :: {self.file} ==="]
        if self.frames:
            lines.append(f"; Verified SO(3) Coordinate Frames (erased): {', '.join(self.frames)}")
        for pname, ed, fd in self.ports:
            lines.append(f"; Verified Power-Conjugate Port '{pname}': effort={ed}, flow={fd} [effort*flow == W]")
        for st in self.structs:
            fs = ", ".join(f"{k}: {v}" for k, v in st.fields)
            lines.append(f"struct {st.name} {{ {fs} }}")
        for h in self.hybrids:
            lines.append(f"hybrid_ir {h.name} {{")
            lines.append(f"  params:   {[k for k, _ in h.params]}")
            lines.append(f"  states:   {[k for k, _ in h.states]}")
            lines.append(f"  inputs:   {[k for k, _ in h.inputs]}")
            lines.append(f"  ders:     {[k for k, _ in h.ders]}")
            lines.append(f"  balances: {[(b.name, b.proof_status) for b in h.balances]}")
            lines.append(f"  events:   {len(h.events)}, has_hamiltonian: {h.energy_expr is not None}, has_tick: {h.tick_period is not None}, invariants: {len(h.invariants)}")
            lines.append("}")
        for fn in self.functions:
            ps = ", ".join(f"{k}: {v}" for k, v in fn.params)
            tag = " [monomorphized]" if fn.is_monomorphized else ""
            lines.append(f"fn_ir {fn.name}({ps}) -> {fn.ret_type}{tag} {{ /* {len(fn.body)} stmts */ }}")
        lines.append(f"entry_ir main() {{ /* {len(self.top_stmts)} stmts */ }}")
        return "\n".join(lines)


def lower_to_nir(prog: ast.Program, tc: TypeChecker) -> NIRModule:
    mod = NIRModule(
        file=prog.file,
        frames=sorted(tc.frames),
        ports=[(k, str(v[0]), str(v[1])) for k, v in tc.ports.items()],
        unit_scales=dict(tc.unit_scales),
        expr_types=dict(tc.expr_types),
        call_mangles=dict(tc.call_mangles),
    )
    for item in prog.items:
        if isinstance(item, ast.StructDecl):
            continue
        elif isinstance(item, ast.FnDecl):
            if item.type_params:
                continue  # Lowered via monomorphized_fns below!
            params, ret = tc.functions[item.canonical_name]
            mod.functions.append(IRFunction(
                name=item.canonical_name.replace("::", "__"),
                params=[(k, erase_type(v)) for k, v in params],
                ret_type=erase_type(ret),
                body=item.body,
            ))
        elif isinstance(item, ast.HybridDecl):
            params = [(v.name, v.init) for v in item.vars if v.kind == "param"]
            states = [(v.name, v.init) for v in item.vars if v.kind == "state"]
            inputs = [(v.name, v.init) for v in item.vars if v.kind == "input"]
            ders = [(d.state_name, d.rhs) for d in item.ders]
            bals = []
            for b in item.balances:
                pr = tc.balance_proofs.get((item.name, b.name))
                bals.append(IRBalance(
                    name=b.name, in_expr=b.in_expr, out_expr=b.out_expr,
                    loss_expr=b.loss_expr, tol_expr=b.tol_expr,
                    proof_status=pr.status if pr else "RUNTIME_MONITORED",
                ))
            evs = [IREvent(guard=e.guard, body=e.body) for e in item.events]
            invs = list(item.invariants) + list(item.constraints) + list(tc.fallback_runtime_proofs.get(item.name, []))
            dres = tc.dae_results.get(item.name)
            mod.hybrids.append(IRHybrid(
                name=item.name, params=params, states=states, inputs=inputs, ders=ders,
                energy_expr=item.energy_expr, balances=bals, events=evs,
                tick_period=item.tick.period if item.tick else None,
                tick_body=item.tick.body if item.tick else [],
                invariants=invs,
                algs=[(a.name, a.init) for a in item.algs],
                alg_eqs=[(eq.lhs, eq.rhs) for eq in item.alg_eqs],
                dae_cf_c=dres.closed_form_c if dres else {},
                dae_cf_py=dres.closed_form_py if dres else {},
                jac_c=tc.jacobians[item.name].jac_c if item.name in tc.jacobians else None,
                jac_py=tc.jacobians[item.name].jac_py if item.name in tc.jacobians else None,
                jac_cse_c=tc.jacobians[item.name].cse_defs_c if item.name in tc.jacobians else [],
            ))
        elif isinstance(item, ast.Stmt):
            mod.top_stmts.append(item)

    for sname, schema in tc.structs.items():
        mod.structs.append(IRStruct(name=sname, fields=[(k, erase_type(v)) for k, v in schema.items()]))
    # Emit monomorphized generic specializations (zero runtime dimensional metadata!)
    for mangled, (inst_fn, inst_params, inst_ret) in tc.monomorphized_fns.items():
        mod.functions.append(IRFunction(
            name=mangled,
            params=[(k, erase_type(v)) for k, v in inst_params],
            ret_type=erase_type(inst_ret),
            body=inst_fn.body,
            is_monomorphized=True,
        ))
    return mod
