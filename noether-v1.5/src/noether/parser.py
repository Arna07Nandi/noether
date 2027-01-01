"""Recursive-descent parser for Noether (.nth)."""
from __future__ import annotations
from typing import List, Optional, Tuple, Union
from . import ast_nodes as ast
from .diagnostics import NoetherError, Span
from .dimensions import UNIT_TABLE
from .lexer import Token, tokenize


class Parser:
    def __init__(self, tokens: List[Token], filename: str = "<input>"):
        self.tokens = tokens
        self.pos = 0
        self._expr_depth = 0
        self.MAX_EXPR_DEPTH = 256
        self.filename = filename

    def peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def match(self, *kinds: str) -> Optional[Token]:
        if self.peek().kind in kinds:
            return self.advance()
        return None

    def expect(self, kind: str, msg: Optional[str] = None) -> Token:
        tok = self.peek()
        if tok.kind != kind:
            detail = msg or f"Expected '{kind}', got '{tok.lexeme or tok.kind}'"
            raise NoetherError("ParseError", detail, tok.span)
        return self.advance()

    def parse_program(self) -> ast.Program:
        items: List[Union[ast.TopItem, ast.Stmt]] = []
        while self.peek().kind != "EOF":
            items.append(self.parse_top_item())
        return ast.Program(items=items, file=self.filename)

    def parse_top_item(self) -> Union[ast.TopItem, ast.Stmt]:
        k = self.peek().kind
        if k == "import":
            return self.parse_import()
        if k == "frame":
            return self.parse_frame()
        if k == "port":
            return self.parse_port()
        if k == "pub":
            ptok = self.advance()
            nk = self.peek().kind
            if nk == "fn":
                return self.parse_fn(is_pub=True)
            if nk == "struct":
                return self.parse_struct(is_pub=True)
            raise NoetherError("ParseError", "Expected 'fn' or 'struct' after 'pub'", ptok.span)
        if k == "struct":
            return self.parse_struct()
        if k == "fn":
            return self.parse_fn()
        if k == "hybrid":
            return self.parse_hybrid()
        if k == "component":
            return self.parse_component()
        if k == "system":
            return self.parse_system()
        return self.parse_stmt()

    def parse_import(self) -> ast.ImportDecl:
        tok = self.expect("import")
        path = [self.expect("IDENT", "Expected module name after 'import'").lexeme]
        while self.match("COLONCOLON"):
            path.append(self.expect("IDENT", "Expected module segment after '::'").lexeme)
        self.expect("SEMI", "Expected ';' after import declaration")
        return ast.ImportDecl(span=tok.span, path=path)

    def parse_frame(self) -> ast.FrameDecl:
        tok = self.expect("frame")
        name = self.expect("IDENT", "Expected coordinate frame name").lexeme
        self.expect("SEMI", "Expected ';' after frame declaration")
        return ast.FrameDecl(span=tok.span, name=name)

    def parse_port(self) -> ast.PortDecl:
        tok = self.expect("port")
        name = self.expect("IDENT", "Expected port name").lexeme
        self.expect("LBRACE", "Expected '{' in port declaration")
        self.expect("effort", "Expected 'effort' field in port declaration")
        self.expect("COLON")
        effort_dim = self.parse_dim_expr()
        self.expect("COMMA", "Expected ',' between effort and flow in port declaration")
        self.expect("flow", "Expected 'flow' field in port declaration")
        self.expect("COLON")
        flow_dim = self.parse_dim_expr()
        self.match("COMMA")
        self.expect("RBRACE", "Expected '}' to close port declaration")
        return ast.PortDecl(span=tok.span, name=name, effort_dim=effort_dim, flow_dim=flow_dim)

    def parse_struct(self, is_pub: bool = False) -> ast.StructDecl:
        tok = self.expect("struct")
        name = self.expect("IDENT", "Expected struct name").lexeme
        type_params: List[str] = []
        if self.match("LT"):
            while True:
                type_params.append(self.expect("IDENT", "Expected generic struct parameter").lexeme)
                if not self.match("COMMA"):
                    break
            self.expect("GT", "Expected '>' after generic struct parameters")
        self.expect("LBRACE")
        fields: List[Tuple[str, ast.TypeExpr]] = []
        while self.peek().kind != "RBRACE":
            fname = self.expect("IDENT", "Expected field name").lexeme
            self.expect("COLON")
            ftype = self.parse_type_expr()
            fields.append((fname, ftype))
            if not self.match("COMMA"):
                break
        self.expect("RBRACE")
        return ast.StructDecl(span=tok.span, name=name, fields=fields, type_params=type_params, is_pub=is_pub)

    def parse_fn(self, is_pub: bool = False) -> ast.FnDecl:
        tok = self.expect("fn")
        name = self.expect("IDENT", "Expected function name").lexeme
        type_params: List[str] = []
        if self.match("LT"):
            while True:
                type_params.append(self.expect("IDENT", "Expected generic dimension/frame parameter").lexeme)
                if not self.match("COMMA"):
                    break
            self.expect("GT", "Expected '>' after generic parameters")
        self.expect("LPAREN")
        params: List[ast.Param] = []
        if self.peek().kind != "RPAREN":
            while True:
                ptok = self.expect("IDENT", "Expected parameter name")
                self.expect("COLON")
                ptype = self.parse_type_expr()
                params.append(ast.Param(name=ptok.lexeme, type_expr=ptype, span=ptok.span))
                if not self.match("COMMA"):
                    break
                if self.peek().kind == "RPAREN":
                    break
        self.expect("RPAREN")
        ret_type: Optional[ast.TypeExpr] = None
        if self.match("ARROW"):
            ret_type = self.parse_type_expr()
        body = self.parse_block()
        return ast.FnDecl(span=tok.span, name=name, params=params, return_type=ret_type, body=body, type_params=type_params, is_pub=is_pub)

    def parse_hybrid(self) -> ast.HybridDecl:
        tok = self.expect("hybrid")
        name = self.expect("IDENT", "Expected hybrid system name").lexeme
        self.expect("LBRACE")
        decl = ast.HybridDecl(span=tok.span, name=name)
        while self.peek().kind != "RBRACE":
            k = self.peek().kind
            if k == "let":
                ktok = self.advance()
                vname = self.expect("IDENT", "Expected derived constant name after 'let' in hybrid").lexeme
                vtype = None
                if self.match("COLON"):
                    vtype = self.parse_type_expr()
                self.expect("EQ")
                init = self.parse_expr()
                self.expect("SEMI")
                decl.vars.append(ast.HybridVar(kind="param", name=vname, type_expr=vtype, init=init, span=ktok.span))
            elif k in ("param", "state", "input"):
                ktok = self.advance()
                vname = self.expect("IDENT", f"Expected {k} variable name").lexeme
                self.expect("COLON")
                vtype = self.parse_type_expr()
                self.expect("EQ")
                vinit = self.parse_expr()
                self.expect("SEMI")
                decl.vars.append(ast.HybridVar(kind=k, name=vname, type_expr=vtype, init=vinit, span=ktok.span))
            elif k == "alg":
                atok = self.advance()
                aname = self.expect("IDENT", "Expected algebraic variable name").lexeme
                self.expect("COLON")
                atype = self.parse_type_expr()
                self.expect("EQ")
                ainit = self.parse_expr()
                self.expect("SEMI")
                decl.algs.append(ast.HybridVar(kind="alg", name=aname, type_expr=atype, init=ainit, span=atok.span))
            elif k == "eq":
                etok = self.advance()
                lhs = self.parse_additive()
                self.expect("EQEQ", "Expected '==' in algebraic DAE equation `eq lhs == rhs;`")
                rhs = self.parse_additive()
                self.expect("SEMI")
                decl.alg_eqs.append(ast.AlgEq(lhs=lhs, rhs=rhs, span=etok.span))
            elif k == "der":
                dtok = self.advance()
                sname = self.expect("IDENT", "Expected state name after 'der'").lexeme
                self.expect("EQ")
                rhs = self.parse_expr()
                self.expect("SEMI")
                decl.ders.append(ast.DerEq(state_name=sname, rhs=rhs, span=dtok.span))
            elif k == "IDENT" and self.peek().lexeme == "baumgarte":
                self.advance()
                self.expect("EQ")
                val_tok = self.advance()
                if val_tok.kind not in ("FLOAT", "INT"):
                    raise NoetherError("ParseError", f"Expected numeric Baumgarte alpha value, got {val_tok.lexeme}", val_tok.span)
                decl.baumgarte_alpha = float(val_tok.lexeme)
                self.expect("SEMI")
            elif k == "energy":
                self.advance()
                self.expect("EQ")
                decl.energy_expr = self.parse_expr()
                self.expect("SEMI")
            elif k == "tick":
                ttok = self.advance()
                self.expect("every", "Expected 'every' after 'tick'")
                period = self.parse_expr()
                body = self.parse_block()
                decl.tick = ast.TickBlock(period=period, body=body, span=ttok.span)
            elif k == "balance":
                btok = self.advance()
                bname = self.expect("IDENT", "Expected balance contract name").lexeme
                self.expect("LBRACE")
                fields = {}
                while self.peek().kind != "RBRACE":
                    fkey = self.advance().lexeme
                    self.expect("COLON")
                    fields[fkey] = self.parse_expr()
                    self.match("COMMA")
                self.expect("RBRACE")
                for req in ("in", "out", "loss", "tol"):
                    if req not in fields:
                        raise NoetherError("ParseError", f"Balance contract '{bname}' missing required field '{req}'", btok.span)
                decl.balances.append(ast.BalanceContract(
                    name=bname,
                    in_expr=fields["in"],
                    out_expr=fields["out"],
                    loss_expr=fields["loss"],
                    tol_expr=fields["tol"],
                    span=btok.span,
                ))
            elif k == "prove":
                ptok = self.advance()
                if self.match("passive"):
                    self.expect("SEMI")
                    decl.proofs.append(ast.ProveClause(is_passive=True, expr=None, span=ptok.span))
                else:
                    pexpr = self.parse_expr()
                    self.expect("SEMI")
                    decl.proofs.append(ast.ProveClause(is_passive=False, expr=pexpr, span=ptok.span))
            elif k == "assume":
                self.advance()
                aexpr = self.parse_expr()
                self.expect("SEMI")
                decl.assumptions.append(aexpr)
            elif k == "constraint":
                self.advance()
                cexpr = self.parse_expr()
                self.expect("SEMI")
                decl.constraints.append(cexpr)
            elif k == "on":
                otok = self.advance()
                guard = self.parse_expr()
                inj = self.match("injects_energy") is not None
                ebody = self.parse_block()
                decl.events.append(ast.EventTransition(guard=guard, body=ebody, span=otok.span, injects_energy=inj))
            elif k == "invariant":
                self.advance()
                cond = self.parse_expr()
                self.expect("SEMI")
                decl.invariants.append(cond)
            else:
                raise NoetherError("ParseError", f"Unexpected token '{self.peek().lexeme}' inside hybrid block", self.peek().span)
        self.expect("RBRACE")
        return decl


    def parse_component(self) -> ast.ComponentDecl:
        tok = self.expect("component")
        name = self.expect("IDENT", "Expected component name").lexeme
        self.expect("LBRACE")
        comp = ast.ComponentDecl(span=tok.span, name=name)
        while self.peek().kind != "RBRACE":
            k = self.peek().kind
            if k == "expose":
                etok = self.advance()
                pname = self.expect("IDENT", "Expected exposed port name").lexeme
                self.expect("COLON")
                ptype = self.expect("IDENT", "Expected port type name").lexeme
                self.expect("SEMI")
                comp.ports.append(ast.ExposedPort(name=pname, port_type=ptype, span=etok.span))
            elif k == "assume":
                self.advance()
                comp.assumptions.append(self.parse_expr())
                self.expect("SEMI")
            elif k == "guarantee":
                self.advance()
                if self.match("passive"):
                    comp.guarantees_passive = True
                else:
                    comp.guarantees.append(self.parse_expr())
                self.expect("SEMI")
            else:
                raise NoetherError("ParseError", f"Unexpected token '{self.peek().lexeme}' in component '{name}'", self.peek().span)
        self.expect("RBRACE")
        return comp

    def parse_system(self) -> ast.SystemDecl:
        tok = self.expect("system")
        name = self.expect("IDENT", "Expected system name").lexeme
        self.expect("LBRACE")
        sys_decl = ast.SystemDecl(span=tok.span, name=name)
        while self.peek().kind != "RBRACE":
            k = self.peek().kind
            if k == "part":
                ptok = self.advance()
                pname = self.expect("IDENT", "Expected part name").lexeme
                self.expect("COLON")
                ctype = self.expect("IDENT", "Expected component type").lexeme
                self.expect("SEMI")
                sys_decl.parts.append(ast.SystemPart(name=pname, component_type=ctype, span=ptok.span))
            elif k == "connect":
                ctok = self.advance()
                sp = self.expect("IDENT", "Expected source part name").lexeme
                self.expect("DOT")
                sport = self.expect("IDENT", "Expected source port name").lexeme
                self.expect("BIARROW", "Expected '<->' in connect statement")
                dp = self.expect("IDENT", "Expected destination part name").lexeme
                self.expect("DOT")
                dport = self.expect("IDENT", "Expected destination port name").lexeme
                self.expect("SEMI")
                sys_decl.connections.append(ast.SystemConnection(
                    src_part=sp, src_port=sport, dst_part=dp, dst_port=dport, span=ctok.span
                ))
            else:
                raise NoetherError("ParseError", f"Unexpected token '{self.peek().lexeme}' in system '{name}'", self.peek().span)
        self.expect("RBRACE")
        return sys_decl

    # --- Dimension & Type Expressions ---
    def parse_dim_expr(self) -> ast.DimExpr:
        left = self.parse_dim_term()
        while self.peek().kind in ("STAR", "SLASH"):
            op = self.advance().lexeme
            right = self.parse_dim_term()
            left = ast.DimBinOp(span=left.span, op=op, left=left, right=right)
        return left

    def parse_dim_term(self) -> ast.DimExpr:
        atom = self.parse_dim_atom()
        if self.match("CARET"):
            if self.match("LPAREN"):
                neg = self.match("MINUS") is not None
                ntok = self.expect("INT", "Expected integer numerator in rational exponent")
                num = -int(ntok.lexeme) if neg else int(ntok.lexeme)
                den = 1
                if self.match("SLASH"):
                    dtok = self.expect("INT", "Expected positive integer denominator in rational exponent")
                    den = int(dtok.lexeme)
                self.expect("RPAREN")
                return ast.DimFracPow(span=atom.span, base=atom, num=num, den=den)
            neg = self.match("MINUS") is not None
            etok = self.expect("INT", "Expected integer exponent in dimension")
            exp = -int(etok.lexeme) if neg else int(etok.lexeme)
            return ast.DimPow(span=atom.span, base=atom, exp=exp)
        return atom

    def parse_dim_atom(self) -> ast.DimExpr:
        tok = self.peek()
        if tok.kind == "INT" and tok.lexeme == "1":
            self.advance()
            return ast.DimOne(span=tok.span)
        if tok.kind == "LPAREN":
            self.advance()
            inner = self.parse_dim_expr()
            self.expect("RPAREN")
            return inner
        if tok.kind == "energy":
            self.advance()
            return ast.VarExpr(span=tok.span, name="energy")
        if tok.kind == "IDENT":
            self.advance()
            return ast.DimUnit(span=tok.span, name=tok.lexeme)
        raise NoetherError("ParseError", f"Expected unit identifier in dimension, got '{tok.lexeme}'", tok.span)

    def parse_type_expr(self) -> ast.TypeExpr:
        tok = self.peek()
        if tok.kind == "Quantity":
            self.advance()
            self.expect("LT")
            dim = self.parse_dim_expr()
            self.expect("GT")
            return ast.QuantityTypeExpr(span=tok.span, dim=dim)
        if tok.kind == "Vec3":
            self.advance()
            self.expect("LT")
            dim = self.parse_dim_expr()
            self.expect("COMMA")
            frame = self.expect("IDENT", "Expected frame name in Vec3<Dim, Frame>").lexeme
            self.expect("GT")
            return ast.Vec3TypeExpr(span=tok.span, dim=dim, frame=frame)
        if tok.kind == "Transform":
            self.advance()
            self.expect("LT")
            f1 = self.expect("IDENT", "Expected source frame in Transform<From -> To>").lexeme
            self.expect("ARROW", "Expected '->' in Transform<From -> To>")
            f2 = self.expect("IDENT", "Expected target frame in Transform<From -> To>").lexeme
            self.expect("GT")
            return ast.TransformTypeExpr(span=tok.span, from_frame=f1, to_frame=f2)
        if tok.kind == "conserved":
            self.advance()
            self.expect("LT")
            dim = self.parse_dim_expr()
            self.expect("GT")
            return ast.ConservedTypeExpr(span=tok.span, dim=dim)
        if tok.kind == "Quat":
            self.advance()
            return ast.SimpleType(span=tok.span, name="Quat")
        if tok.kind == "Result":
            self.advance()
            self.expect("LT")
            ok_t = self.parse_type_expr()
            self.expect("COMMA")
            err_t = self.parse_type_expr()
            self.expect("GT")
            return ast.ResultTypeExpr(span=tok.span, ok_type=ok_t, err_type=err_t)
        if tok.kind == "LBRACKET":
            self.advance()
            elem = self.parse_type_expr()
            fixed_len = None
            if self.match("SEMI"):
                ntok = self.expect("INT", "Expected compile-time array length integer after ';'")
                fixed_len = int(ntok.lexeme)
                if fixed_len <= 0:
                    raise NoetherError("ArrayLengthError", f"Fixed-size array length must be positive, got {fixed_len}", ntok.span)
            self.expect("RBRACKET")
            return ast.ListTypeExpr(span=tok.span, elem_type=elem, fixed_len=fixed_len)
        if tok.kind == "energy":
            self.advance()
            return ast.VarExpr(span=tok.span, name="energy")
        if tok.kind == "INT" and tok.lexeme == "1" and self.peek(1).kind == "SLASH":
            dim = self.parse_dim_expr()
            return ast.QuantityTypeExpr(span=tok.span, dim=dim)
        if tok.kind == "IDENT":
            # Support shorthand physical unit type like `x: m/s` or `theta: rad` if it's a known unit!
            if tok.lexeme in UNIT_TABLE:
                dim = self.parse_dim_expr()
                return ast.QuantityTypeExpr(span=tok.span, dim=dim)
            self.advance()
            if self.match("LT"):
                targs: List[ast.DimExpr] = []
                while True:
                    targs.append(self.parse_dim_expr())
                    if not self.match("COMMA"):
                        break
                self.expect("GT", "Expected '>' after generic struct type arguments")
                return ast.GenericStructTypeExpr(span=tok.span, name=tok.lexeme, type_args=targs)
            return ast.SimpleType(span=tok.span, name=tok.lexeme)
        raise NoetherError("ParseError", f"Expected type expression, got '{tok.lexeme}'", tok.span)

    # --- Statements ---
    def parse_block(self) -> List[ast.Stmt]:
        self.expect("LBRACE")
        stmts: List[ast.Stmt] = []
        while self.peek().kind != "RBRACE":
            if self.peek().kind == "EOF":
                raise NoetherError("ParseError", "Unterminated block '{'", self.peek().span)
            stmts.append(self.parse_stmt())
        self.expect("RBRACE")
        return stmts

    def parse_stmt(self) -> ast.Stmt:
        k = self.peek().kind
        if k == "let":
            return self.parse_let()
        if k == "if":
            return self.parse_if()
        if k == "while":
            return self.parse_while()
        if k == "for":
            return self.parse_for()
        if k == "return":
            return self.parse_return()

        expr = self.parse_expr()
        if self.match("EQ"):
            val = self.parse_expr()
            self.expect("SEMI", "Expected ';' after assignment")
            return ast.AssignStmt(span=expr.span, target=expr, value=val)
        self.expect("SEMI", "Expected ';' after expression")
        return ast.ExprStmt(span=expr.span, expr=expr)

    def parse_let(self) -> ast.Stmt:
        tok = self.expect("let")
        if self.match("LPAREN"):
            n1 = self.expect("IDENT", "Expected first tuple variable name").lexeme
            self.expect("COMMA")
            n2 = self.expect("IDENT", "Expected second tuple variable name").lexeme
            self.expect("RPAREN")
            self.expect("EQ")
            val = self.parse_expr()
            self.expect("SEMI")
            return ast.LetTupleStmt(span=tok.span, names=(n1, n2), value=val)
        mutable = self.match("mut") is not None
        name = self.expect("IDENT", "Expected variable name").lexeme
        t_annot: Optional[ast.TypeExpr] = None
        if self.match("COLON"):
            t_annot = self.parse_type_expr()
        self.expect("EQ")
        val = self.parse_expr()
        self.expect("SEMI")
        return ast.LetStmt(span=tok.span, name=name, mutable=mutable, type_annot=t_annot, value=val)

    def parse_if(self) -> ast.IfStmt:
        tok = self.expect("if")
        cond = self.parse_expr()
        then_b = self.parse_block()
        else_b: Optional[List[ast.Stmt]] = None
        if self.match("else"):
            if self.peek().kind == "if":
                else_b = [self.parse_if()]
            else:
                else_b = self.parse_block()
        return ast.IfStmt(span=tok.span, cond=cond, then_block=then_b, else_block=else_b)

    def parse_while(self) -> ast.WhileStmt:
        tok = self.expect("while")
        cond = self.parse_expr()
        body = self.parse_block()
        return ast.WhileStmt(span=tok.span, cond=cond, body=body)

    def parse_for(self) -> ast.ForStmt:
        tok = self.expect("for")
        var = self.expect("IDENT", "Expected loop variable name").lexeme
        self.expect("in")
        start = self.parse_expr()
        self.expect("DOTDOT", "Expected '..' in for range")
        end = self.parse_expr()
        body = self.parse_block()
        return ast.ForStmt(span=tok.span, var=var, start=start, end=end, body=body)

    def parse_return(self) -> ast.ReturnStmt:
        tok = self.expect("return")
        if self.peek().kind == "SEMI":
            self.advance()
            return ast.ReturnStmt(span=tok.span, value=None)
        val = self.parse_expr()
        self.expect("SEMI")
        return ast.ReturnStmt(span=tok.span, value=val)

    # --- Expressions ---
    def parse_expr(self) -> ast.Expr:
        self._expr_depth += 1
        if self._expr_depth > self.MAX_EXPR_DEPTH:
            raise NoetherError(
                "SyntaxError",
                f"Expression nesting depth exceeded maximum limit ({self.MAX_EXPR_DEPTH})",
                self.peek().span,
            )
        try:
            return self.parse_logic_or()
        finally:
            self._expr_depth -= 1

    def parse_logic_or(self) -> ast.Expr:
        left = self.parse_logic_and()
        while self.match("OR"):
            right = self.parse_logic_and()
            left = ast.BinOp(span=left.span, op="||", left=left, right=right)
        return left

    def parse_logic_and(self) -> ast.Expr:
        left = self.parse_equality()
        while self.match("AND"):
            right = self.parse_equality()
            left = ast.BinOp(span=left.span, op="&&", left=left, right=right)
        return left

    def parse_equality(self) -> ast.Expr:
        left = self.parse_comparison()
        while self.peek().kind in ("EQEQ", "NEQ"):
            op = self.advance().lexeme
            right = self.parse_comparison()
            left = ast.BinOp(span=left.span, op=op, left=left, right=right)
        return left

    def parse_comparison(self) -> ast.Expr:
        left = self.parse_additive()
        while self.peek().kind in ("LT", "LTE", "GT", "GTE"):
            op = self.advance().lexeme
            right = self.parse_additive()
            left = ast.BinOp(span=left.span, op=op, left=left, right=right)
        return left

    def parse_additive(self) -> ast.Expr:
        left = self.parse_multiplicative()
        while self.peek().kind in ("PLUS", "MINUS"):
            op = self.advance().lexeme
            right = self.parse_multiplicative()
            left = ast.BinOp(span=left.span, op=op, left=left, right=right)
        return left

    def parse_multiplicative(self) -> ast.Expr:
        left = self.parse_unary()
        while self.peek().kind in ("STAR", "SLASH", "PERCENT"):
            op = self.advance().lexeme
            right = self.parse_unary()
            left = ast.BinOp(span=left.span, op=op, left=left, right=right)
        return left

    def parse_unary(self) -> ast.Expr:
        if self.peek().kind in ("MINUS", "BANG"):
            tok = self.advance()
            if tok.kind == "MINUS" and self.peek().kind == "INT" and int(self.peek().lexeme) == 9223372036854775808:
                itok = self.advance()
                return ast.IntLit(span=tok.span, value=-9223372036854775808)
            self._expr_depth += 1
            if self._expr_depth > self.MAX_EXPR_DEPTH:
                raise NoetherError("SyntaxError", f"Expression nesting depth exceeded maximum limit ({self.MAX_EXPR_DEPTH})", tok.span)
            try:
                operand = self.parse_unary()
            finally:
                self._expr_depth -= 1
            return ast.UnaryOp(span=tok.span, op=tok.lexeme, operand=operand)
        return self.parse_postfix()

    def _can_take_unit_annot(self, expr: ast.Expr) -> bool:
        if isinstance(expr, (ast.IntLit, ast.FloatLit)):
            return True
        if isinstance(expr, ast.CallExpr) and expr.callee == "vec3":
            return True
        # Check if bracket clearly contains a unit expression (starts with known unit or `1/`)
        nxt = self.peek(1)
        if nxt.kind == "IDENT" and nxt.lexeme in UNIT_TABLE:
            nxt2 = self.peek(2)
            if nxt2.kind in ("STAR", "SLASH", "CARET", "AT", "RBRACKET") and not isinstance(expr, ast.VarExpr):
                return True
        if nxt.kind == "INT" and nxt.lexeme == "1" and self.peek(2).kind == "SLASH":
            return True
        return False

    def parse_postfix(self) -> ast.Expr:
        expr = self.parse_primary()
        while True:
            if self.peek().kind == "LPAREN" and isinstance(expr, ast.VarExpr):
                self.advance()
                args: List[ast.Expr] = []
                if self.peek().kind != "RPAREN":
                    while True:
                        args.append(self.parse_expr())
                        if not self.match("COMMA"):
                            break
                        if self.peek().kind == "RPAREN":
                            break
                self.expect("RPAREN")
                expr = ast.CallExpr(span=expr.span, callee=expr.name, args=args)
            elif self.match("DOT"):
                ftok = self.expect("IDENT", "Expected field name after '.'")
                expr = ast.FieldAccess(span=expr.span, obj=expr, field=ftok.lexeme)
            elif self.peek().kind == "LBRACKET":
                if self._can_take_unit_annot(expr):
                    self.advance()  # '['
                    dim = self.parse_dim_expr()
                    frame: Optional[str] = None
                    if self.match("AT"):
                        frame = self.expect("IDENT", "Expected coordinate frame name after '@'").lexeme
                    self.expect("RBRACKET", "Expected ']' after unit annotation")
                    expr = ast.UnitAnnotExpr(span=expr.span, expr=expr, dim=dim, frame=frame)
                else:
                    self.advance()  # '['
                    idx = self.parse_expr()
                    self.expect("RBRACKET")
                    expr = ast.IndexExpr(span=expr.span, obj=expr, index=idx)
            else:
                break
        return expr

    def parse_primary(self) -> ast.Expr:
        tok = self.peek()
        if tok.kind == "INT":
            self.advance()
            iv = int(tok.lexeme)
            if iv > 9223372036854775807:
                raise NoetherError("IntegerOverflowError", f"Integer literal '{tok.lexeme}' exceeds signed 64-bit i64 range", tok.span)
            return ast.IntLit(span=tok.span, value=iv)
        if tok.kind == "FLOAT":
            self.advance()
            return ast.FloatLit(span=tok.span, value=float(tok.lexeme))
        if tok.kind == "STRING":
            self.advance()
            return ast.StrLit(span=tok.span, value=tok.lexeme)
        if tok.kind == "true":
            self.advance()
            return ast.BoolLit(span=tok.span, value=True)
        if tok.kind == "false":
            self.advance()
            return ast.BoolLit(span=tok.span, value=False)
        if tok.kind == "LPAREN":
            self.advance()
            inner = self.parse_expr()
            self.expect("RPAREN")
            return inner
        if tok.kind == "LBRACKET":
            self.advance()
            elems: List[ast.Expr] = []
            if self.peek().kind != "RBRACKET":
                while True:
                    elems.append(self.parse_expr())
                    if not self.match("COMMA"):
                        break
                    if self.peek().kind == "RBRACKET":
                        break
            self.expect("RBRACKET")
            return ast.ListLit(span=tok.span, elements=elems)
        if tok.kind == "energy":
            self.advance()
            return ast.VarExpr(span=tok.span, name="energy")
        if tok.kind == "IDENT":
            # Check for Struct literal: Name { field: val, ... }
            # Distinguish from `if cond { ... }` by requiring `IDENT { IDENT :`
            if (
                self.peek(1).kind == "LBRACE"
                and (
                    self.peek(2).kind == "RBRACE"
                    or (self.peek(2).kind == "IDENT" and self.peek(3).kind == "COLON")
                )
            ):
                self.advance()
                self.expect("LBRACE")
                fields: List[Tuple[str, ast.Expr]] = []
                while self.peek().kind != "RBRACE":
                    fname = self.expect("IDENT", "Expected struct field name").lexeme
                    self.expect("COLON")
                    fval = self.parse_expr()
                    fields.append((fname, fval))
                    if not self.match("COMMA"):
                        break
                self.expect("RBRACE")
                return ast.StructLit(span=tok.span, name=tok.lexeme, fields=fields)
            self.advance()
            qname = tok.lexeme
            while self.match("COLONCOLON"):
                qname += "::" + self.expect("IDENT", "Expected identifier after '::'").lexeme
            return ast.VarExpr(span=tok.span, name=qname)
        raise NoetherError("ParseError", f"Unexpected token '{tok.lexeme or tok.kind}' in expression", tok.span)


def parse_source(source: str, filename: str = "<input>") -> ast.Program:
    tokens = tokenize(source, filename)
    return Parser(tokens, filename).parse_program()
