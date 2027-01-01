"""Reference Interpreter & Hybrid ODE/Tick Runtime for Noether."""
from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from . import ast_nodes as ast
from .diagnostics import NoetherError
from .ir import IRFunction, IRHybrid, NIRModule


@dataclass
class Vec3Val:
    x: float
    y: float
    z: float
    def __str__(self) -> str:
        return f"({self.x:.6f}, {self.y:.6f}, {self.z:.6f})"


@dataclass
class TransformVal:
    tx: float
    ty: float
    tz: float
    yaw: float


@dataclass
class ResultVal:
    ok: bool
    value: Any


class _ReturnSignal(Exception):
    def __init__(self, value: Any):
        self.value = value


class Interpreter:
    def __init__(self, nir: NIRModule):
        self.nir = nir
        self.functions: Dict[str, IRFunction] = {f.name: f for f in nir.functions}
        self.hybrids: Dict[str, IRHybrid] = {h.name: h for h in nir.hybrids}
        self.dissipated_total: float = 0.0
        self.output_lines: List[str] = []

    def run(self, capture_output: bool = False) -> List[str]:
        env: List[Dict[str, Any]] = [{}]
        self._capture = capture_output
        for st in self.nir.top_stmts:
            self.exec_stmt(st, env)
        if "main" in self.functions:
            self.call_fn("main", [], env)
        return self.output_lines

    def _emit(self, text: str) -> None:
        self.output_lines.append(text)
        if not self._capture:
            print(text)

    def _get(self, name: str, env: List[Dict[str, Any]]) -> Any:
        for sc in reversed(env):
            if name in sc:
                return sc[name]
        raise NoetherError("RuntimeError", f"Undefined variable '{name}'")

    def _set(self, name: str, val: Any, env: List[Dict[str, Any]]) -> None:
        for sc in reversed(env):
            if name in sc:
                sc[name] = val
                return
        env[-1][name] = val

    def exec_stmt(self, st: ast.Stmt, env: List[Dict[str, Any]]) -> None:
        if isinstance(st, ast.LetStmt):
            env[-1][st.name] = self.eval_expr(st.value, env)
        elif isinstance(st, ast.LetTupleStmt):
            v1, v2 = self.eval_expr(st.value, env)
            env[-1][st.names[0]] = v1
            env[-1][st.names[1]] = v2
        elif isinstance(st, ast.AssignStmt):
            val = self.eval_expr(st.value, env)
            if isinstance(st.target, ast.VarExpr):
                self._set(st.target.name, val, env)
            elif isinstance(st.target, ast.FieldAccess):
                obj = self.eval_expr(st.target.obj, env)
                obj[st.target.field] = val
            elif isinstance(st.target, ast.IndexExpr):
                arr = self.eval_expr(st.target.obj, env)
                idx = self.eval_expr(st.target.index, env)
                arr[idx] = val
        elif isinstance(st, ast.IfStmt):
            if self.eval_expr(st.cond, env):
                env.append({})
                for s in st.then_block:
                    self.exec_stmt(s, env)
                env.pop()
            elif st.else_block is not None:
                env.append({})
                for s in st.else_block:
                    self.exec_stmt(s, env)
                env.pop()
        elif isinstance(st, ast.WhileStmt):
            while self.eval_expr(st.cond, env):
                env.append({})
                for s in st.body:
                    self.exec_stmt(s, env)
                env.pop()
        elif isinstance(st, ast.ForStmt):
            lo = self.eval_expr(st.start, env)
            hi = self.eval_expr(st.end, env)
            for i in range(lo, hi):
                env.append({st.var: i})
                for s in st.body:
                    self.exec_stmt(s, env)
                env.pop()
        elif isinstance(st, ast.ReturnStmt):
            val = self.eval_expr(st.value, env) if st.value is not None else None
            raise _ReturnSignal(val)
        elif isinstance(st, ast.ExprStmt):
            self.eval_expr(st.expr, env)

    def eval_expr(self, expr: ast.Expr, env: List[Dict[str, Any]]) -> Any:
        if isinstance(expr, (ast.IntLit, ast.FloatLit, ast.BoolLit, ast.StrLit)):
            return expr.value
        if isinstance(expr, ast.VarExpr):
            return self._get(expr.name, env)
        if isinstance(expr, ast.UnitAnnotExpr):
            val = self.eval_expr(expr.expr, env)
            scale = self.nir.unit_scales.get(id(expr), 1.0)
            if isinstance(val, Vec3Val):
                return Vec3Val(val.x * scale, val.y * scale, val.z * scale)
            return float(val) * scale
        if isinstance(expr, ast.UnaryOp):
            v = self.eval_expr(expr.operand, env)
            if expr.op == "!":
                return not v
            if expr.op == "-":
                if isinstance(v, Vec3Val):
                    return Vec3Val(-v.x, -v.y, -v.z)
                return -v
        if isinstance(expr, ast.BinOp):
            if expr.op == "&&":
                return bool(self.eval_expr(expr.left, env) and self.eval_expr(expr.right, env))
            if expr.op == "||":
                return bool(self.eval_expr(expr.left, env) or self.eval_expr(expr.right, env))
            l = self.eval_expr(expr.left, env)
            r = self.eval_expr(expr.right, env)
            op = expr.op
            if op == "+":
                if isinstance(l, Vec3Val) and isinstance(r, Vec3Val):
                    return Vec3Val(l.x + r.x, l.y + r.y, l.z + r.z)
                return l + r
            if op == "-":
                if isinstance(l, Vec3Val) and isinstance(r, Vec3Val):
                    return Vec3Val(l.x - r.x, l.y - r.y, l.z - r.z)
                return l - r
            if op == "*":
                if isinstance(l, Vec3Val):
                    return Vec3Val(l.x * r, l.y * r, l.z * r)
                if isinstance(r, Vec3Val):
                    return Vec3Val(l * r.x, l * r.y, l * r.z)
                return l * r
            if op == "/":
                if isinstance(l, Vec3Val):
                    return Vec3Val(l.x / r, l.y / r, l.z / r)
                if isinstance(l, int) and isinstance(r, int):
                    return l // r
                return l / r
            if op == "%": return l % r
            if op == "==": return l == r
            if op == "!=": return l != r
            if op == "<": return l < r
            if op == "<=": return l <= r
            if op == ">": return l > r
            if op == ">=": return l >= r
        if isinstance(expr, ast.ListLit):
            return [self.eval_expr(e, env) for e in expr.elements]
        if isinstance(expr, ast.IndexExpr):
            return self.eval_expr(expr.obj, env)[self.eval_expr(expr.index, env)]
        if isinstance(expr, ast.StructLit):
            return {k: self.eval_expr(v, env) for k, v in expr.fields}
        if isinstance(expr, ast.FieldAccess):
            obj = self.eval_expr(expr.obj, env)
            if isinstance(obj, Vec3Val):
                return getattr(obj, expr.field)
            return obj[expr.field]
        if isinstance(expr, ast.CallExpr):
            return self.eval_call(expr, env)
        raise NoetherError("RuntimeError", f"Cannot evaluate {type(expr).__name__}")

    def eval_call(self, expr: ast.CallExpr, env: List[Dict[str, Any]]) -> Any:
        c = expr.callee
        if c == "simulate":
            hname = expr.args[0].name
            dur = float(self.eval_expr(expr.args[1], env))
            dt = float(self.eval_expr(expr.args[2], env))
            method = self.eval_expr(expr.args[3], env) if len(expr.args) == 4 else "rk4"
            return self.run_hybrid(hname, dur, dt, method)

        if c == "transform":
            tx = float(self.eval_expr(expr.args[2], env))
            ty = float(self.eval_expr(expr.args[3], env))
            tz = float(self.eval_expr(expr.args[4], env))
            yaw = float(self.eval_expr(expr.args[5], env))
            return TransformVal(tx, ty, tz, yaw)

        args = [self.eval_expr(a, env) for a in expr.args]
        if c == "print":
            parts = []
            for a in args:
                if isinstance(a, float):
                    parts.append(f"{a:.6f}")
                elif isinstance(a, bool):
                    parts.append("true" if a else "false")
                else:
                    parts.append(str(a))
            self._emit(" ".join(parts))
            return None
        if c == "sin": return math.sin(args[0])
        if c == "cos": return math.cos(args[0])
        if c == "tan": return math.tan(args[0])
        if c == "sqrt": return math.sqrt(args[0])
        if c == "abs": return abs(args[0])
        if c == "min": return min(args[0], args[1])
        if c == "max": return max(args[0], args[1])
        if c == "clamp": return max(args[1], min(args[2], args[0]))
        if c == "len": return len(args[0])
        if c == "vec3": return Vec3Val(float(args[0]), float(args[1]), float(args[2]))
        if c == "apply":
            tf, v = args[0], args[1]
            cy, sy = math.cos(tf.yaw), math.sin(tf.yaw)
            rx = cy * v.x - sy * v.y + tf.tx
            ry = sy * v.x + cy * v.y + tf.ty
            rz = v.z + tf.tz
            return Vec3Val(rx, ry, rz)
        if c == "compose":
            bc, ab = args[0], args[1]
            cy, sy = math.cos(bc.yaw), math.sin(bc.yaw)
            tx = cy * ab.tx - sy * ab.ty + bc.tx
            ty = sy * ab.tx + cy * ab.ty + bc.ty
            tz = ab.tz + bc.tz
            return TransformVal(tx, ty, tz, bc.yaw + ab.yaw)
        if c == "dot":
            v1, v2 = args[0], args[1]
            return v1.x * v2.x + v1.y * v2.y + v1.z * v2.z
        if c == "norm":
            v = args[0]
            return math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)
        if c == "source":
            return float(args[0])
        if c == "split":
            val, ratio = float(args[0]), float(args[1])
            if not (0.0 <= ratio <= 1.0):
                raise NoetherError("ConservationError", f"split() ratio must be in [0, 1], got {ratio}")
            return (val * ratio, val * (1.0 - ratio))
        if c == "merge":
            return float(args[0]) + float(args[1])
        if c == "dissipate":
            self.dissipated_total += float(args[0])
            return None
        if c == "measure":
            return float(args[0])
        if c == "Ok":
            return ResultVal(True, args[0])
        if c == "Err":
            return ResultVal(False, args[0])
        if c == "is_ok":
            return args[0].ok
        if c == "unwrap":
            if not args[0].ok:
                raise NoetherError("RuntimeError", f"Called unwrap() on Err({args[0].value})")
            return args[0].value
        if c == "unwrap_or":
            return args[0].value if args[0].ok else args[1]
        if c in self.functions:
            return self.call_fn(c, args, env)
        raise NoetherError("RuntimeError", f"Unknown function '{c}'")

    def call_fn(self, name: str, args: List[Any], env: List[Dict[str, Any]]) -> Any:
        fn = self.functions[name]
        local = {pname: aval for (pname, _), aval in zip(fn.params, args)}
        fn_env = [env[0], local]
        try:
            for st in fn.body:
                self.exec_stmt(st, fn_env)
        except _ReturnSignal as sig:
            return sig.value
        return None

    def run_hybrid(self, hname: str, duration: float, dt: float, method: str) -> float:
        h = self.hybrids[hname]
        scope: Dict[str, Any] = {"t": 0.0}
        env = [scope]
        for k, ex in h.params:
            scope[k] = float(self.eval_expr(ex, env))
        state_names = [k for k, _ in h.states]
        for k, ex in h.states:
            scope[k] = float(self.eval_expr(ex, env))
        for k, ex in h.inputs:
            scope[k] = float(self.eval_expr(ex, env))

        der_map = {k: ex for k, ex in h.ders}
        tick_period = float(self.eval_expr(h.tick_period, env)) if h.tick_period is not None else None
        next_tick = 0.0
        steps = int(round(duration / dt))

        def eval_ders(cur_t: float, st_vals: Dict[str, float]) -> Dict[str, float]:
            saved_t = scope["t"]
            saved = {k: scope[k] for k in state_names}
            scope["t"] = cur_t
            scope.update(st_vals)
            out = {k: float(self.eval_expr(der_map[k], env)) if k in der_map else 0.0 for k in state_names}
            scope["t"] = saved_t
            scope.update(saved)
            return out

        for step in range(steps + 1):
            t_now = step * dt
            scope["t"] = t_now

            # Check invariants
            for inv in h.invariants:
                if not self.eval_expr(inv, env):
                    raise NoetherError("InvariantViolation", f"Hybrid '{hname}' invariant violated at t={t_now:.6f}s")

            # Discrete tick aligned to exact logical instants
            if tick_period is not None and t_now + 1e-12 >= next_tick:
                for st in h.tick_body:
                    self.exec_stmt(st, env)
                next_tick += tick_period

            if step == steps:
                break

            y0 = {k: scope[k] for k in state_names}
            if method == "symplectic":
                # 2nd-order Stormer-Verlet (Kick-Drift-Kick) symplectic integrator
                half = len(state_names) // 2
                if half >= 1:
                    q_names = state_names[:half]
                    p_names = state_names[half:]
                    for k in p_names:
                        if k in der_map:
                            scope[k] = scope[k] + 0.5 * dt * float(self.eval_expr(der_map[k], env))
                    for k in q_names:
                        if k in der_map:
                            scope[k] = scope[k] + dt * float(self.eval_expr(der_map[k], env))
                    for k in p_names:
                        if k in der_map:
                            scope[k] = scope[k] + 0.5 * dt * float(self.eval_expr(der_map[k], env))
                else:
                    k1 = eval_ders(t_now, y0)
                    for k in state_names:
                        scope[k] = y0[k] + dt * k1[k]
            else:
                # Classic 4th-order Runge-Kutta (RK4)
                k1 = eval_ders(t_now, y0)
                y1 = {k: y0[k] + 0.5 * dt * k1[k] for k in state_names}
                k2 = eval_ders(t_now + 0.5 * dt, y1)
                y2 = {k: y0[k] + 0.5 * dt * k2[k] for k in state_names}
                k3 = eval_ders(t_now + 0.5 * dt, y2)
                y3 = {k: y0[k] + dt * k3[k] for k in state_names}
                k4 = eval_ders(t_now + dt, y3)
                for k in state_names:
                    scope[k] = y0[k] + (dt / 6.0) * (k1[k] + 2.0 * k2[k] + 2.0 * k3[k] + k4[k])

        if h.energy_expr is not None:
            return float(self.eval_expr(h.energy_expr, env))
        return 0.0
