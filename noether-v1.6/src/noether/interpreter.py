"""Reference Interpreter & Hybrid ODE/Tick Runtime for Noether v0.2.

Supports:
- Full 3D SO(3) unit quaternions (`QuatVal`) and SE(3) rigid transforms (`TransformVal`)
- 3 validated integrators: `rk4`, `symplectic` (2nd-order Störmer-Verlet), `implicit_midpoint` (A-stable for stiff ODEs)
- Runtime power-balance residual monitoring for `balance` contracts
"""
from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Any, Dict, List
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
class QuatVal:
    w: float
    x: float
    y: float
    z: float
    def __str__(self) -> str:
        return f"Quat({self.w:.6f}, {self.x:.6f}, {self.y:.6f}, {self.z:.6f})"


def _quat_norm(q: QuatVal) -> QuatVal:
    n = math.sqrt(q.w*q.w + q.x*q.x + q.y*q.y + q.z*q.z)
    if n < 1e-15:
        raise NoetherError("SpatialError", "Cannot normalize zero-norm quaternion")
    return QuatVal(q.w / n, q.x / n, q.y / n, q.z / n)


def _quat_mul(a: QuatVal, b: QuatVal) -> QuatVal:
    return QuatVal(
        a.w*b.w - a.x*b.x - a.y*b.y - a.z*b.z,
        a.w*b.x + a.x*b.w + a.y*b.z - a.z*b.y,
        a.w*b.y - a.x*b.z + a.y*b.w + a.z*b.x,
        a.w*b.z + a.x*b.y - a.y*b.x + a.z*b.w,
    )


def _quat_rotate_vec(q: QuatVal, v: Vec3Val) -> Vec3Val:
    # Exact Hamilton sandwich v' = q * v * q^-1 = v + 2*q_v x (q_v x v + q_w * v)
    tx = 2.0 * (q.y * v.z - q.z * v.y)
    ty = 2.0 * (q.z * v.x - q.x * v.z)
    tz = 2.0 * (q.x * v.y - q.y * v.x)
    return Vec3Val(
        v.x + q.w * tx + (q.y * tz - q.z * ty),
        v.y + q.w * ty + (q.z * tx - q.x * tz),
        v.z + q.w * tz + (q.x * ty - q.y * tx),
    )


@dataclass
class TransformVal:
    tx: float
    ty: float
    tz: float
    q: QuatVal


@dataclass
class ResultVal:
    ok: bool
    value: Any



I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1


def _is_i64(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _check_i64(val: int, span=None) -> int:
    if val < I64_MIN or val > I64_MAX:
        raise NoetherError("IntegerOverflowError", f"Runtime 64-bit signed integer overflow", span)
    return val


def _i64_div_trunc(a: int, b: int, span=None) -> int:
    if b == 0:
        raise NoetherError("DivisionByZeroError", "Runtime integer division by zero", span)
    if a == I64_MIN and b == -1:
        raise NoetherError("IntegerOverflowError", "Runtime 64-bit signed integer overflow in division (INT64_MIN / -1)", span)
    q = abs(a) // abs(b)
    return -q if (a < 0) ^ (b < 0) else q


def _i64_mod_trunc(a: int, b: int, span=None) -> int:
    if b == 0:
        raise NoetherError("DivisionByZeroError", "Runtime modulo by zero", span)
    if a == I64_MIN and b == -1:
        raise NoetherError("IntegerOverflowError", "Runtime 64-bit signed integer overflow in modulo (INT64_MIN % -1)", span)
    q = _i64_div_trunc(a, b, span)
    return a - q * b


def _safe_sqrt(x: float, span=None) -> float:
    xf = float(x)
    if math.isnan(xf) or xf < 0.0:
        raise NoetherError("MathDomainError", f"sqrt() domain error for argument {xf}", span)
    return math.sqrt(xf)


def _safe_exp(x: float, span=None) -> float:
    xf = float(x)
    try:
        r = math.exp(xf)
    except OverflowError:
        raise NoetherError("MathDomainError", f"exp() overflow for argument {xf}", span)
    if not math.isfinite(r):
        raise NoetherError("MathDomainError", f"exp() non-finite result for argument {xf}", span)
    return r


class _ReturnSignal(Exception):
    def __init__(self, value: Any):
        self.value = value


class Interpreter:
    def __init__(self, nir: NIRModule, monitor_balance: bool = True):
        self.nir = nir
        self.monitor_balance = monitor_balance
        self.functions: Dict[str, IRFunction] = {f.name: f for f in nir.functions}
        self.hybrids: Dict[str, IRHybrid] = {h.name: h for h in nir.hybrids}
        self.dissipated_total: float = 0.0
        self.max_balance_residual: float = 0.0
        self.output_lines: List[str] = []
        self._call_depth: int = 0
        self.MAX_CALL_DEPTH: int = 1000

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
                idx = int(self.eval_expr(st.target.index, env))
                if idx < 0 or idx >= len(arr):
                    raise NoetherError("IndexBoundsError", f"Runtime index {idx} out of bounds for length {len(arr)}", st.target.index.span)
                arr[idx] = val
        elif isinstance(st, ast.IfStmt):
            if self.eval_expr(st.cond, env):
                env.append({})
                for s in st.then_block: self.exec_stmt(s, env)
                env.pop()
            elif st.else_block is not None:
                env.append({})
                for s in st.else_block: self.exec_stmt(s, env)
                env.pop()
        elif isinstance(st, ast.WhileStmt):
            while self.eval_expr(st.cond, env):
                env.append({})
                for s in st.body: self.exec_stmt(s, env)
                env.pop()
        elif isinstance(st, ast.ForStmt):
            lo, hi = self.eval_expr(st.start, env), self.eval_expr(st.end, env)
            for i in range(lo, hi):
                env.append({st.var: i})
                for s in st.body: self.exec_stmt(s, env)
                env.pop()
        elif isinstance(st, ast.ReturnStmt):
            raise _ReturnSignal(self.eval_expr(st.value, env) if st.value is not None else None)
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
            if expr.op == "!": return not v
            if expr.op == "-":
                if isinstance(v, Vec3Val): return Vec3Val(-v.x, -v.y, -v.z)
                if _is_i64(v): return _check_i64(-v, expr.span)
                return -v
        if isinstance(expr, ast.BinOp):
            if expr.op == "&&": return bool(self.eval_expr(expr.left, env) and self.eval_expr(expr.right, env))
            if expr.op == "||": return bool(self.eval_expr(expr.left, env) or self.eval_expr(expr.right, env))
            l, r = self.eval_expr(expr.left, env), self.eval_expr(expr.right, env)
            op = expr.op
            if op == "+":
                if isinstance(l, Vec3Val): return Vec3Val(l.x+r.x, l.y+r.y, l.z+r.z)
                if _is_i64(l) and _is_i64(r): return _check_i64(l + r, expr.span)
                return l + r
            if op == "-":
                if isinstance(l, Vec3Val): return Vec3Val(l.x-r.x, l.y-r.y, l.z-r.z)
                if _is_i64(l) and _is_i64(r): return _check_i64(l - r, expr.span)
                return l - r
            if op == "*":
                if isinstance(l, Vec3Val): return Vec3Val(l.x*r, l.y*r, l.z*r)
                if isinstance(r, Vec3Val): return Vec3Val(l*r.x, l*r.y, l*r.z)
                if _is_i64(l) and _is_i64(r): return _check_i64(l * r, expr.span)
                return l * r
            if op == "/":
                if r == 0 or r == 0.0:
                    raise NoetherError("DivisionByZeroError", "Runtime division by zero", expr.span)
                if isinstance(l, Vec3Val): return Vec3Val(l.x/r, l.y/r, l.z/r)
                if _is_i64(l) and _is_i64(r): return _i64_div_trunc(l, r, expr.span)
                return l / r
            if op == "%":
                if r == 0 or r == 0.0:
                    raise NoetherError("DivisionByZeroError", "Runtime modulo by zero", expr.span)
                if _is_i64(l) and _is_i64(r): return _i64_mod_trunc(l, r, expr.span)
                return math.fmod(float(l), float(r))
            if op == "==": return l == r
            if op == "!=": return l != r
            if op == "<": return l < r
            if op == "<=": return l <= r
            if op == ">": return l > r
            if op == ">=": return l >= r
        if isinstance(expr, ast.ListLit): return [self.eval_expr(e, env) for e in expr.elements]
        if isinstance(expr, ast.IndexExpr):
            arr_v = self.eval_expr(expr.obj, env)
            idx_v = int(self.eval_expr(expr.index, env))
            if idx_v < 0 or idx_v >= len(arr_v):
                raise NoetherError("IndexBoundsError", f"Runtime index {idx_v} out of bounds for length {len(arr_v)}", expr.index.span)
            return arr_v[idx_v]
        if isinstance(expr, ast.StructLit): return {k: self.eval_expr(v, env) for k, v in expr.fields}
        if isinstance(expr, ast.FieldAccess):
            obj = self.eval_expr(expr.obj, env)
            if isinstance(obj, (Vec3Val, QuatVal)): return getattr(obj, expr.field)
            return obj[expr.field]
        if isinstance(expr, ast.CallExpr): return self.eval_call(expr, env)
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
            return TransformVal(tx, ty, tz, QuatVal(math.cos(0.5 * yaw), 0.0, 0.0, math.sin(0.5 * yaw)))

        if c == "transform3d":
            tx = float(self.eval_expr(expr.args[2], env))
            ty = float(self.eval_expr(expr.args[3], env))
            tz = float(self.eval_expr(expr.args[4], env))
            q = _quat_norm(self.eval_expr(expr.args[5], env))
            return TransformVal(tx, ty, tz, q)

        args = [self.eval_expr(a, env) for a in expr.args]
        if c == "print":
            parts = []
            for a in args:
                if isinstance(a, float): parts.append(f"{a:.6f}")
                elif isinstance(a, bool): parts.append("true" if a else "false")
                else: parts.append(str(a))
            self._emit(" ".join(parts))
            return None
        if c == "sin": return math.sin(args[0])
        if c == "exp": return _safe_exp(args[0], expr.span)
        if c == "cos": return math.cos(args[0])
        if c == "tan": return math.tan(args[0])
        if c == "sqrt": return _safe_sqrt(args[0], expr.span)
        if c == "abs": return abs(args[0])
        if c == "min": return min(args[0], args[1])
        if c == "max": return max(args[0], args[1])
        if c == "clamp": return max(args[1], min(args[2], args[0]))
        if c == "len": return len(args[0])
        if c == "vec3": return Vec3Val(float(args[0]), float(args[1]), float(args[2]))
        if c == "quat_axis_angle":
            ax, ay, az, ang = float(args[0]), float(args[1]), float(args[2]), float(args[3])
            n = math.sqrt(ax*ax + ay*ay + az*az)
            if n < 1e-15:
                raise NoetherError("SpatialError", "quat_axis_angle axis cannot be zero vector")
            half = 0.5 * ang
            s = math.sin(half) / n
            return QuatVal(math.cos(half), ax * s, ay * s, az * s)
        if c == "quat_normalize": return _quat_norm(args[0])
        if c == "quat_mul": return _quat_norm(_quat_mul(args[0], args[1]))
        if c == "apply":
            tf, v = args[0], args[1]
            rv = _quat_rotate_vec(tf.q, v)
            return Vec3Val(rv.x + tf.tx, rv.y + tf.ty, rv.z + tf.tz)
        if c == "compose":
            bc, ab = args[0], args[1]
            rt = _quat_rotate_vec(bc.q, Vec3Val(ab.tx, ab.ty, ab.tz))
            return TransformVal(rt.x + bc.tx, rt.y + bc.ty, rt.z + bc.tz, _quat_norm(_quat_mul(bc.q, ab.q)))
        if c == "dot": return args[0].x*args[1].x + args[0].y*args[1].y + args[0].z*args[1].z
        if c == "norm": return math.sqrt(args[0].x**2 + args[0].y**2 + args[0].z**2)
        if c == "source": return float(args[0])
        if c == "split":
            val, ratio = float(args[0]), float(args[1])
            if not (0.0 <= ratio <= 1.0):
                raise NoetherError("ConservationError", f"split() ratio must be in [0, 1], got {ratio}")
            return (val * ratio, val * (1.0 - ratio))
        if c == "merge": return float(args[0]) + float(args[1])
        if c == "dissipate":
            self.dissipated_total += float(args[0])
            return None
        if c == "measure": return float(args[0])
        if c == "Ok": return ResultVal(True, args[0])
        if c == "Err": return ResultVal(False, args[0])
        if c == "is_ok": return args[0].ok
        if c == "unwrap":
            if not args[0].ok: raise NoetherError("RuntimeError", f"unwrap() on Err({args[0].value})")
            return args[0].value
        if c == "unwrap_or": return args[0].value if args[0].ok else args[1]
        mangled = self.nir.call_mangles.get(id(expr), c)
        if mangled in self.functions: return self.call_fn(mangled, args, env)
        raise NoetherError("RuntimeError", f"Unknown function '{c}'")

    def call_fn(self, name: str, args: List[Any], env: List[Dict[str, Any]]) -> Any:
        if self._call_depth >= self.MAX_CALL_DEPTH:
            raise NoetherError("StackOverflowError", f"Maximum call depth ({self.MAX_CALL_DEPTH}) exceeded in '{name}'")
        self._call_depth += 1
        fn = self.functions[name]
        local = {pname: aval for (pname, _), aval in zip(fn.params, args)}
        fn_env = [env[0], local]
        try:
            for st in fn.body: self.exec_stmt(st, fn_env)
        except _ReturnSignal as sig:
            return sig.value
        finally:
            self._call_depth -= 1
        return None

    def run_hybrid(self, hname: str, duration: float, dt: float, method: str) -> float:
        if not math.isfinite(dt) or dt <= 0.0:
            raise NoetherError("SimulationConfigError", f"Simulation time step dt must be strictly positive, got {dt}")
        if not math.isfinite(duration) or duration < 0.0:
            raise NoetherError("SimulationConfigError", f"Simulation duration must be non-negative, got {duration}")
        h = self.hybrids[hname]
        scope: Dict[str, Any] = {"t": 0.0}
        env = [scope]
        for k, ex in h.params: scope[k] = float(self.eval_expr(ex, env))
        state_names = [k for k, _ in h.states]
        for k, ex in h.states: scope[k] = float(self.eval_expr(ex, env))
        for k, ex in h.inputs: scope[k] = float(self.eval_expr(ex, env))
        for k, ex in h.algs: scope[k] = float(self.eval_expr(ex, env))
        alg_names = [ak for ak, _ in h.algs]
        def update_algs(sc_dict):
            if h.dae_cf_py:
                ns = {"sin": math.sin, "cos": math.cos, "tan": math.tan, "sqrt": _safe_sqrt, "exp": _safe_exp}
                ns.update(sc_dict)
                for ak, expr_s in h.dae_cf_py.items():
                    sc_dict[ak] = float(eval(expr_s, {"__builtins__": {}}, ns))
                    ns[ak] = sc_dict[ak]
            elif h.alg_eqs and alg_names:
                # v0.8 Runtime Damped Armijo Backtracking Newton-Raphson solver for nonlinear Index-1 DAEs
                na = len(alg_names)
                eps = 1e-7
                for _ in range(40):
                    g = [float(self.eval_expr(lhs, [sc_dict])) - float(self.eval_expr(rhs, [sc_dict])) for lhs, rhs in h.alg_eqs]
                    res0 = max(abs(x) for x in g)
                    if res0 < 1e-12:
                        break
                    A = [[0.0] * (na + 1) for _ in range(na)]
                    for j, aj in enumerate(alg_names):
                        orig = sc_dict[aj]
                        sc_dict[aj] = orig + eps
                        gp = [float(self.eval_expr(lhs, [sc_dict])) - float(self.eval_expr(rhs, [sc_dict])) for lhs, rhs in h.alg_eqs]
                        sc_dict[aj] = orig
                        for i in range(na):
                            A[i][j] = (gp[i] - g[i]) / eps
                    for i in range(na):
                        A[i][na] = g[i]
                    for col in range(na):
                        piv = max(range(col, na), key=lambda r: abs(A[r][col]))
                        A[col], A[piv] = A[piv], A[col]
                        den = A[col][col] if abs(A[col][col]) > 1e-15 else 1e-15
                        for r in range(col + 1, na):
                            fac = A[r][col] / den
                            for c in range(col, na + 1):
                                A[r][c] -= fac * A[col][c]
                    dlt = [0.0] * na
                    for i in range(na - 1, -1, -1):
                        sv = A[i][na] - sum(A[i][c] * dlt[c] for c in range(i + 1, na))
                        dlt[i] = sv / (A[i][i] if abs(A[i][i]) > 1e-15 else 1e-15)
                    # Backtracking line search to expand convergence basin on stiff/exponential loops
                    old_vals = [sc_dict[ai] for ai in alg_names]
                    step_fac = 1.0
                    for _ls in range(10):
                        for i, ai in enumerate(alg_names):
                            sc_dict[ai] = old_vals[i] - step_fac * dlt[i]
                        try:
                            gt = [float(self.eval_expr(lhs, [sc_dict])) - float(self.eval_expr(rhs, [sc_dict])) for lhs, rhs in h.alg_eqs]
                            res_try = max(abs(x) for x in gt)
                        except OverflowError:
                            res_try = float("inf")
                        if math.isfinite(res_try) and (res_try < res0 or res_try < 1e-12):
                            break
                        step_fac *= 0.5
                    if max(abs(step_fac * x) for x in dlt) < 1e-12:
                        break
        update_algs(scope)

        der_map = {k: ex for k, ex in h.ders}
        tick_period = float(self.eval_expr(h.tick_period, env)) if h.tick_period is not None else None
        next_tick = 0.0
        steps = int(round(duration / dt))

        def eval_ders(cur_t: float, st_vals: Dict[str, float]) -> Dict[str, float]:
            saved_t = scope["t"]
            saved = {k: scope[k] for k in state_names}
            scope["t"] = cur_t
            scope.update(st_vals)
            update_algs(scope)
            out = {k: float(self.eval_expr(der_map[k], env)) if k in der_map else 0.0 for k in state_names}
            scope["t"] = saved_t
            scope.update(saved)
            return out

        def eval_jac(cur_t: float, st_vals: Dict[str, float]) -> List[List[float]]:
            n_st = len(state_names)
            if h.jac_py is not None:
                ns = {"sin": math.sin, "cos": math.cos, "tan": math.tan, "sqrt": _safe_sqrt, "exp": _safe_exp}
                ns.update(scope)
                ns["t"] = cur_t
                ns.update(st_vals)
                update_algs(ns)
                return [[float(eval(h.jac_py[i][j], {"__builtins__": {}}, ns)) for j in range(n_st)] for i in range(n_st)]
            eps = 1e-7
            f0 = eval_ders(cur_t, st_vals)
            J = [[0.0] * n_st for _ in range(n_st)]
            for j, kj in enumerate(state_names):
                yp = dict(st_vals); yp[kj] += eps
                fp = eval_ders(cur_t, yp)
                for i, ki in enumerate(state_names):
                    J[i][j] = (fp[ki] - f0[ki]) / eps
            return J

        def solve_lin(A_in: List[List[float]], b_in: List[float]) -> List[float]:
            m = len(b_in)
            A = [list(A_in[i]) + [b_in[i]] for i in range(m)]
            for col in range(m):
                piv = max(range(col, m), key=lambda r: abs(A[r][col]))
                A[col], A[piv] = A[piv], A[col]
                den = A[col][col] if abs(A[col][col]) > 1e-15 else 1e-15
                for r in range(col + 1, m):
                    fac = A[r][col] / den
                    for c in range(col, m + 1):
                        A[r][c] -= fac * A[col][c]
            x = [0.0] * m
            for i in range(m - 1, -1, -1):
                sv = A[i][m] - sum(A[i][c] * x[c] for c in range(i + 1, m))
                x[i] = sv / (A[i][i] if abs(A[i][i]) > 1e-15 else 1e-15)
            return x

        def radau_stage_solve(t_base: float, y_base: Dict[str, float], h_dt: float):
            n_st = len(state_names)
            m2 = 2 * n_st
            t1 = t_base + (1.0 / 3.0) * h_dt
            t2 = t_base + h_dt
            z = [y_base[k] for k in state_names] + [y_base[k] for k in state_names]
            f1 = {}
            f2 = {}
            J2 = None
            for _ in range(15):
                y1 = {state_names[i]: z[i] for i in range(n_st)}
                y2 = {state_names[i]: z[n_st + i] for i in range(n_st)}
                f1 = eval_ders(t1, y1)
                f2 = eval_ders(t2, y2)
                r0 = [0.0] * m2
                for i, k in enumerate(state_names):
                    r0[i] = z[i] - y_base[k] - h_dt * ((5.0 / 12.0) * f1[k] - (1.0 / 12.0) * f2[k])
                    r0[n_st + i] = z[n_st + i] - y_base[k] - h_dt * (0.75 * f1[k] + 0.25 * f2[k])
                if max(abs(x) for x in r0) < 1e-12:
                    J2 = eval_jac(t2, y2)
                    break
                J1 = eval_jac(t1, y1)
                J2 = eval_jac(t2, y2)
                A = [[0.0] * m2 for _ in range(m2)]
                for i in range(n_st):
                    for j in range(n_st):
                        A[i][j] = (1.0 if i == j else 0.0) - (5.0 / 12.0) * h_dt * J1[i][j]
                        A[i][n_st + j] = (1.0 / 12.0) * h_dt * J2[i][j]
                        A[n_st + i][j] = -0.75 * h_dt * J1[i][j]
                        A[n_st + i][n_st + j] = (1.0 if i == j else 0.0) - 0.25 * h_dt * J2[i][j]
                dlt = solve_lin(A, r0)
                for i in range(m2):
                    z[i] -= dlt[i]
                if max(abs(x) for x in dlt) < 1e-12:
                    y1 = {state_names[i]: z[i] for i in range(n_st)}
                    y2 = {state_names[i]: z[n_st + i] for i in range(n_st)}
                    f1 = eval_ders(t1, y1)
                    f2 = eval_ders(t2, y2)
                    J2 = eval_jac(t2, y2)
                    break
            y1_out = {state_names[i]: z[i] for i in range(n_st)}
            y2_out = {state_names[i]: z[n_st + i] for i in range(n_st)}
            return y1_out, y2_out, f1, f2, J2

        if method == "radau_adaptive":
            t_cur = 0.0
            h_step = min(dt, duration)
            rtol, atol = 1e-6, 1e-9
            self.radau_accepted_steps = 0
            self.radau_rejected_steps = 0
            n_st = len(state_names)
            while t_cur < duration - 1e-13:
                scope["t"] = t_cur
                update_algs(scope)
                if len(h.invariants) > 0 and h.energy_expr is not None:
                    scope["energy"] = float(self.eval_expr(h.energy_expr, env))
                for inv in h.invariants:
                    if not self.eval_expr(inv, env):
                        raise NoetherError("InvariantViolation", f"Hybrid '{hname}' invariant violated at t={t_cur:.6f}s")
                if tick_period is not None and t_cur + 1e-12 >= next_tick:
                    for st in h.tick_body: self.exec_stmt(st, env)
                    next_tick += tick_period
                t_target = duration
                if tick_period is not None and next_tick < t_target:
                    t_target = next_tick
                h_try = min(h_step, t_target - t_cur)
                if h_try <= 1e-15:
                    t_cur = t_target
                    continue
                if n_st == 0:
                    t_cur = t_target
                    continue
                y0 = {k: scope[k] for k in state_names}
                f0 = eval_ders(t_cur, y0)
                y1, y2, f1, f2, J2 = radau_stage_solve(t_cur, y0, h_try)
                M = [[(1.0 if i == j else 0.0) - h_try * J2[i][j] for j in range(n_st)] for i in range(n_st)]
                rhs_e = [h_try * (-0.5 * f0[k] + 0.75 * f1[k] - 0.25 * f2[k]) for k in state_names]
                err_vec = solve_lin(M, rhs_e)
                err_norm = 0.0
                for i, k in enumerate(state_names):
                    sc = atol + rtol * max(abs(y0[k]), abs(y2[k]))
                    err_norm = max(err_norm, abs(err_vec[i]) / sc)
                if err_norm <= 1.0 or h_try <= 1e-12:
                    pre_g = [bool(self.eval_expr(ev.guard, env)) for ev in h.events] if h.events else []
                    t_prev = t_cur
                    t_cur += h_try
                    scope["t"] = t_cur
                    for k in state_names:
                        scope[k] = y2[k]
                    update_algs(scope)
                    for idx_e, ev in enumerate(h.events):
                        if not pre_g[idx_e] and bool(self.eval_expr(ev.guard, env)):
                            lo, hi = 0.0, 1.0
                            for _ in range(30):
                                mid = 0.5 * (lo + hi)
                                w0 = (1.0 - 3.0 * mid) * (1.0 - mid)
                                w1 = 4.5 * mid * (1.0 - mid)
                                w2 = 0.5 * mid * (3.0 * mid - 1.0)
                                scope["t"] = t_prev + mid * h_try
                                for k in state_names:
                                    scope[k] = w0 * y0[k] + w1 * y1[k] + w2 * y2[k]
                                update_algs(scope)
                                if bool(self.eval_expr(ev.guard, env)): hi = mid
                                else: lo = mid
                            w0 = (1.0 - 3.0 * hi) * (1.0 - hi)
                            w1 = 4.5 * hi * (1.0 - hi)
                            w2 = 0.5 * hi * (3.0 * hi - 1.0)
                            t_cur = t_prev + hi * h_try
                            scope["t"] = t_cur
                            for k in state_names:
                                scope[k] = w0 * y0[k] + w1 * y1[k] + w2 * y2[k]
                            update_algs(scope)
                            for est in ev.body: self.exec_stmt(est, env)
                            break
                    self.radau_accepted_steps += 1
                    fac = 5.0 if err_norm == 0.0 else min(5.0, max(0.2, 0.9 * (err_norm ** (-1.0 / 3.0))))
                    if h_try == h_step:
                        h_step = min(h_step * fac, duration * 0.2)
                else:
                    self.radau_rejected_steps += 1
                    h_step = max(1e-12, h_try * max(0.2, 0.9 * (err_norm ** (-0.5))))
            scope["t"] = duration
            update_algs(scope)
            return float(self.eval_expr(h.energy_expr, env)) if h.energy_expr is not None else 0.0

        if method == "rk45":
            # Adaptive 5(4) Dormand-Prince Runge-Kutta with exact tick & duration alignment
            t_cur = 0.0
            h_step = min(dt, duration)
            rtol, atol = 1e-6, 1e-9
            self.rk45_accepted_steps = 0
            self.rk45_rejected_steps = 0
            while t_cur < duration - 1e-13:
                scope["t"] = t_cur
                update_algs(scope)
                if h_cur_needed := (len(h.invariants) > 0 and h.energy_expr is not None):
                    scope["energy"] = float(self.eval_expr(h.energy_expr, env))
                for inv in h.invariants:
                    if not self.eval_expr(inv, env):
                        raise NoetherError("InvariantViolation", f"Hybrid '{hname}' invariant violated at t={t_cur:.6f}s")
                if tick_period is not None and t_cur + 1e-12 >= next_tick:
                    for st in h.tick_body: self.exec_stmt(st, env)
                    next_tick += tick_period
                # Clamp step to next tick or end of simulation
                t_target = duration
                if tick_period is not None and next_tick < t_target:
                    t_target = next_tick
                h_try = min(h_step, t_target - t_cur)
                if h_try <= 1e-15:
                    t_cur = t_target
                    continue
                y0 = {k: scope[k] for k in state_names}
                k1 = eval_ders(t_cur, y0)
                k2 = eval_ders(t_cur + 0.2*h_try, {k: y0[k] + h_try*(0.2*k1[k]) for k in state_names})
                k3 = eval_ders(t_cur + 0.3*h_try, {k: y0[k] + h_try*((3/40)*k1[k] + (9/40)*k2[k]) for k in state_names})
                k4 = eval_ders(t_cur + 0.8*h_try, {k: y0[k] + h_try*((44/45)*k1[k] - (56/15)*k2[k] + (32/9)*k3[k]) for k in state_names})
                k5 = eval_ders(t_cur + (8/9)*h_try, {k: y0[k] + h_try*((19372/6561)*k1[k] - (25360/2187)*k2[k] + (64448/6561)*k3[k] - (212/729)*k4[k]) for k in state_names})
                k6 = eval_ders(t_cur + h_try, {k: y0[k] + h_try*((9017/3168)*k1[k] - (355/33)*k2[k] + (46732/5247)*k3[k] + (49/176)*k4[k] - (5103/18656)*k5[k]) for k in state_names})
                y5 = {k: y0[k] + h_try*((35/384)*k1[k] + (500/1113)*k3[k] + (125/192)*k4[k] - (2187/6784)*k5[k] + (11/84)*k6[k]) for k in state_names}
                k7 = eval_ders(t_cur + h_try, y5)
                err_norm = 0.0
                for k in state_names:
                    e_k = h_try * ((71/57600)*k1[k] - (71/16695)*k3[k] + (71/1920)*k4[k] - (17253/339200)*k5[k] + (22/525)*k6[k] - (1/40)*k7[k])
                    sc = atol + rtol * max(abs(y0[k]), abs(y5[k]))
                    err_norm = max(err_norm, abs(e_k) / sc)
                if err_norm <= 1.0 or h_try <= 1e-12:
                    pre_g = [bool(self.eval_expr(ev.guard, env)) for ev in h.events]
                    t_prev = t_cur
                    t_cur += h_try
                    scope["t"] = t_cur
                    scope.update(y5)
                    update_algs(scope)
                    # v0.7 Continuous Zero-Crossing Bisection inside adaptive RK45
                    ev_hit = False
                    for idx_e, ev in enumerate(h.events):
                        if not pre_g[idx_e] and bool(self.eval_expr(ev.guard, env)):
                            lo, hi = 0.0, 1.0
                            for _ in range(30):
                                mid = 0.5 * (lo + hi)
                                scope["t"] = t_prev + mid * h_try
                                for k in state_names:
                                    dy_k = y5[k] - y0[k]
                                    scope[k] = (1.0 - mid) * y0[k] + mid * y5[k] + mid * (mid - 1.0) * ((1.0 - 2.0 * mid) * dy_k + (mid - 1.0) * h_try * k1[k] + mid * h_try * k7[k])
                                update_algs(scope)
                                if bool(self.eval_expr(ev.guard, env)): hi = mid
                                else: lo = mid
                            t_cur = t_prev + hi * h_try
                            scope["t"] = t_cur
                            for k in state_names:
                                dy_k = y5[k] - y0[k]
                                scope[k] = (1.0 - hi) * y0[k] + hi * y5[k] + hi * (hi - 1.0) * ((1.0 - 2.0 * hi) * dy_k + (hi - 1.0) * h_try * k1[k] + hi * h_try * k7[k])
                            update_algs(scope)
                            for est in ev.body: self.exec_stmt(est, env)
                            ev_hit = True
                            break
                    self.rk45_accepted_steps += 1
                    fac = 5.0 if err_norm == 0.0 else min(5.0, max(0.2, 0.9 * (err_norm ** -0.2)))
                    if h_try == h_step:
                        h_step = min(h_step * fac, duration * 0.1)
                else:
                    self.rk45_rejected_steps += 1
                    h_step = max(1e-12, h_try * max(0.2, 0.9 * (err_norm ** -0.25)))
            scope["t"] = duration
            update_algs(scope)
            if h.energy_expr is not None:
                return float(self.eval_expr(h.energy_expr, env))
            return 0.0

        for step in range(steps + 1):
            t_now = step * dt
            scope["t"] = t_now

            if h.energy_expr is not None:
                scope["energy"] = float(self.eval_expr(h.energy_expr, env))
            for inv in h.invariants:
                if not self.eval_expr(inv, env):
                    raise NoetherError("InvariantViolation", f"Hybrid '{hname}' invariant violated at t={t_now:.6f}s")

            if tick_period is not None and t_now + 1e-12 >= next_tick:
                for st in h.tick_body: self.exec_stmt(st, env)
                next_tick += tick_period

            ev_fired = False
            # Record pre-step guard states for continuous zero-crossing detection
            pre_guards = [bool(self.eval_expr(ev.guard, env)) for ev in h.events]
            for idx_e, ev in enumerate(h.events):
                if pre_guards[idx_e]:
                    for est in ev.body: self.exec_stmt(est, env)
                    ev_fired = True

            if step == steps:
                break

            y0 = {k: scope[k] for k in state_names}
            h_before = float(self.eval_expr(h.energy_expr, env)) if (self.monitor_balance and h.balances and h.energy_expr is not None) else 0.0

            if method == "symplectic":
                half = len(state_names) // 2
                q_names, p_names = state_names[:half], state_names[half:]
                for k in p_names:
                    if k in der_map: scope[k] += 0.5 * dt * float(self.eval_expr(der_map[k], env))
                for k in q_names:
                    if k in der_map: scope[k] += dt * float(self.eval_expr(der_map[k], env))
                for k in p_names:
                    if k in der_map: scope[k] += 0.5 * dt * float(self.eval_expr(der_map[k], env))
            elif method == "implicit_midpoint":
                # Full-Jacobian Newton-Raphson for A-stable & symplectic Implicit Midpoint:
                # Solve G(y_mid) = y_mid - y0 - 0.5*dt*f(t_mid, y_mid) = 0
                n_st = len(state_names)
                y_mid = dict(y0)
                t_mid = t_now + 0.5 * dt
                eps = 1e-7
                for _ in range(15):
                    f_mid = eval_ders(t_mid, y_mid)
                    g = [y_mid[k] - y0[k] - 0.5 * dt * f_mid[k] for k in state_names]
                    if max(abs(x) for x in g) < 1e-12:
                        break
                    # Build A = I - 0.5*dt*J (using analytical Jacobian when available, matching C99!)
                    J_mid = eval_jac(t_mid, y_mid)
                    A = [[0.0] * (n_st + 1) for _ in range(n_st)]
                    for i in range(n_st):
                        for j in range(n_st):
                            A[i][j] = (1.0 if i == j else 0.0) - 0.5 * dt * J_mid[i][j]
                    for i in range(n_st):
                        A[i][n_st] = g[i]
                    # Gaussian elimination with partial pivoting
                    for col in range(n_st):
                        piv = max(range(col, n_st), key=lambda r: abs(A[r][col]))
                        A[col], A[piv] = A[piv], A[col]
                        denom = A[col][col] if abs(A[col][col]) > 1e-15 else 1e-15
                        for r in range(col + 1, n_st):
                            fac = A[r][col] / denom
                            for c in range(col, n_st + 1):
                                A[r][c] -= fac * A[col][c]
                    delta = [0.0] * n_st
                    for i in range(n_st - 1, -1, -1):
                        s_val = A[i][n_st] - sum(A[i][c] * delta[c] for c in range(i + 1, n_st))
                        delta[i] = s_val / (A[i][i] if abs(A[i][i]) > 1e-15 else 1e-15)
                    for i, k in enumerate(state_names):
                        y_mid[k] -= delta[i]
                    if max(abs(d) for d in delta) < 1e-12:
                        break
                for k in state_names:
                    scope[k] = 2.0 * y_mid[k] - y0[k]
            elif method == "radau":
                # v0.9 L-stable 2-stage 3rd-order Radau IIA with analytical Jacobian + collocation event bisection
                y1, y2, _, _, _ = radau_stage_solve(t_now, y0, dt)
                for k in state_names:
                    scope[k] = y2[k]
                if h.events:
                    scope["t"] = t_now + dt
                    update_algs(scope)
                    for idx_e, ev in enumerate(h.events):
                        if not pre_guards[idx_e] and bool(self.eval_expr(ev.guard, env)):
                            lo, hi = 0.0, 1.0
                            for _ in range(30):
                                mid = 0.5 * (lo + hi)
                                w0 = (1.0 - 3.0 * mid) * (1.0 - mid)
                                w1 = 4.5 * mid * (1.0 - mid)
                                w2 = 0.5 * mid * (3.0 * mid - 1.0)
                                scope["t"] = t_now + mid * dt
                                for k in state_names:
                                    scope[k] = w0 * y0[k] + w1 * y1[k] + w2 * y2[k]
                                update_algs(scope)
                                if bool(self.eval_expr(ev.guard, env)): hi = mid
                                else: lo = mid
                            w0 = (1.0 - 3.0 * hi) * (1.0 - hi)
                            w1 = 4.5 * hi * (1.0 - hi)
                            w2 = 0.5 * hi * (3.0 * hi - 1.0)
                            scope["t"] = t_now + hi * dt
                            for k in state_names:
                                scope[k] = w0 * y0[k] + w1 * y1[k] + w2 * y2[k]
                            update_algs(scope)
                            for est in ev.body: self.exec_stmt(est, env)
                            rem = (1.0 - hi) * dt
                            if rem > 1e-12:
                                y_post = {k: scope[k] for k in state_names}
                                _, y2_rem, _, _, _ = radau_stage_solve(t_now + hi * dt, y_post, rem)
                                for k in state_names:
                                    scope[k] = y2_rem[k]
                            break
            else:
                # Classic RK4
                k1 = eval_ders(t_now, y0)
                k2 = eval_ders(t_now + 0.5 * dt, {k: y0[k] + 0.5 * dt * k1[k] for k in state_names})
                k3 = eval_ders(t_now + 0.5 * dt, {k: y0[k] + 0.5 * dt * k2[k] for k in state_names})
                k4 = eval_ders(t_now + dt, {k: y0[k] + dt * k3[k] for k in state_names})
                for k in state_names:
                    scope[k] = y0[k] + (dt / 6.0) * (k1[k] + 2.0*k2[k] + 2.0*k3[k] + k4[k])

            # P0-C: Continuous Zero-Crossing Localization via 30-iteration Bisection (RK4; radau/rk45 use dense collocation)
            if h.events and method == "rk4":
                y1 = {k: scope[k] for k in state_names}
                for idx_e, ev in enumerate(h.events):
                    if not pre_guards[idx_e] and bool(self.eval_expr(ev.guard, env)):
                        lo, hi = 0.0, 1.0
                        for _ in range(30):
                            mid = 0.5 * (lo + hi)
                            scope["t"] = t_now + mid * dt
                            for k in state_names:
                                scope[k] = y0[k] + mid * (y1[k] - y0[k])
                            if bool(self.eval_expr(ev.guard, env)):
                                hi = mid
                            else:
                                lo = mid
                        dt1 = hi * dt
                        dt2 = (1.0 - hi) * dt
                        # Advance smoothly from y0 by exact dt1 using RK4
                        k1 = eval_ders(t_now, y0)
                        k2 = eval_ders(t_now + 0.5*dt1, {k: y0[k] + 0.5*dt1*k1[k] for k in state_names})
                        k3 = eval_ders(t_now + 0.5*dt1, {k: y0[k] + 0.5*dt1*k2[k] for k in state_names})
                        k4 = eval_ders(t_now + dt1, {k: y0[k] + dt1*k3[k] for k in state_names})
                        scope["t"] = t_now + dt1
                        for k in state_names:
                            scope[k] = y0[k] + (dt1/6.0)*(k1[k] + 2.0*k2[k] + 2.0*k3[k] + k4[k])
                        # Apply discrete reset map at exact crossing instant t*
                        for est in ev.body: self.exec_stmt(est, env)
                        # Advance remaining dt2 from post-reset state
                        yr = {k: scope[k] for k in state_names}
                        k1 = eval_ders(t_now + dt1, yr)
                        k2 = eval_ders(t_now + dt1 + 0.5*dt2, {k: yr[k] + 0.5*dt2*k1[k] for k in state_names})
                        k3 = eval_ders(t_now + dt1 + 0.5*dt2, {k: yr[k] + 0.5*dt2*k2[k] for k in state_names})
                        k4 = eval_ders(t_now + dt, {k: yr[k] + dt2*k3[k] for k in state_names})
                        scope["t"] = t_now + dt
                        for k in state_names:
                            scope[k] = yr[k] + (dt2/6.0)*(k1[k] + 2.0*k2[k] + 2.0*k3[k] + k4[k])
                        ev_fired = True
                        break

            # Runtime Power-Balance Residual Monitoring (evaluated at midpoint of step)
            if self.monitor_balance and h.balances and h.energy_expr is not None and not ev_fired:
                h_after = float(self.eval_expr(h.energy_expr, env))
                dH_num = (h_after - h_before) / dt
                saved = {k: scope[k] for k in state_names}
                for k in state_names:
                    scope[k] = 0.5 * (y0[k] + saved[k])
                for bal in h.balances:
                    p_in = float(self.eval_expr(bal.in_expr, env))
                    p_out = float(self.eval_expr(bal.out_expr, env))
                    p_loss = float(self.eval_expr(bal.loss_expr, env))
                    tol = float(self.eval_expr(bal.tol_expr, env))
                    res = abs(dH_num - (p_in - p_out - p_loss))
                    if res > self.max_balance_residual:
                        self.max_balance_residual = res
                    if res > tol:
                        scope.update(saved)
                        raise NoetherError(
                            "RuntimeConservationViolation",
                            f"Hybrid '{hname}' balance '{bal.name}' residual {res:.6f} W exceeded tolerance {tol:.6f} W at t={t_now:.6f}s",
                        )
                scope.update(saved)

        update_algs(scope)
        if h.energy_expr is not None:
            return float(self.eval_expr(h.energy_expr, env))
        return 0.0
