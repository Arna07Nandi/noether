"""Lexical analyzer for Noether (.nth)."""
from __future__ import annotations
from dataclasses import dataclass
import math
from typing import List
from .diagnostics import NoetherError, Span

KEYWORDS = {
    "import", "pub", "frame", "port", "effort", "flow", "struct", "fn", "let", "mut",
    "if", "else", "while", "for", "in", "return", "true", "false",
    "hybrid", "param", "state", "input", "der", "energy", "tick", "every", "invariant",
    "conserved", "Quantity", "Vec3", "Transform", "Quat", "Result", "balance", "prove", "passive", "on", "assume", "guarantee", "component", "expose", "system", "part", "connect", "injects_energy", "constraint", "alg", "eq",
}

MULTI_CHAR_OPS = {
    "->": "ARROW",
    "==": "EQEQ",
    "!=": "NEQ",
    "<=": "LTE",
    ">=": "GTE",
    "&&": "AND",
    "||": "OR",
    "..": "DOTDOT",
    "::": "COLONCOLON",
}

SINGLE_CHAR_TOKS = {
    "(": "LPAREN",
    ")": "RPAREN",
    "{": "LBRACE",
    "}": "RBRACE",
    "[": "LBRACKET",
    "]": "RBRACKET",
    "<": "LT",
    ">": "GT",
    ",": "COMMA",
    ";": "SEMI",
    ":": "COLON",
    ".": "DOT",
    "+": "PLUS",
    "-": "MINUS",
    "*": "STAR",
    "/": "SLASH",
    "%": "PERCENT",
    "^": "CARET",
    "=": "EQ",
    "!": "BANG",
    "@": "AT",
}


@dataclass(frozen=True)
class Token:
    kind: str
    lexeme: str
    span: Span


def tokenize(source: str, filename: str = "<input>") -> List[Token]:
    tokens: List[Token] = []
    n = len(source)
    i = 0
    line = 1
    col = 1

    while i < n:
        ch = source[i]

        # Whitespace
        if ch in " \t\r":
            i += 1
            col += 1
            continue
        if ch == "\n":
            i += 1
            line += 1
            col = 1
            continue

        # Comments
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            while i < n and source[i] != "\n":
                i += 1
                col += 1
            continue
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            start_line, start_col = line, col
            i += 2
            col += 2
            closed = False
            while i + 1 < n:
                if source[i] == "*" and source[i + 1] == "/":
                    i += 2
                    col += 2
                    closed = True
                    break
                if source[i] == "\n":
                    line += 1
                    col = 1
                else:
                    col += 1
                i += 1
            if not closed:
                raise NoetherError("LexError", "Unterminated block comment", Span(filename, start_line, start_col, 2))
            continue

        # String literals
        if ch == '"':
            start_col = col
            start_line = line
            i += 1
            col += 1
            buf = []
            while i < n and source[i] != '"':
                if source[i] == "\\" and i + 1 < n:
                    nxt = source[i + 1]
                    esc = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}.get(nxt, nxt)
                    buf.append(esc)
                    i += 2
                    col += 2
                elif source[i] == "\n":
                    raise NoetherError("LexError", "Unterminated string literal", Span(filename, start_line, start_col, 1))
                else:
                    buf.append(source[i])
                    i += 1
                    col += 1
            if i >= n:
                raise NoetherError("LexError", "Unterminated string literal", Span(filename, start_line, start_col, 1))
            i += 1
            col += 1
            lex = "".join(buf)
            tokens.append(Token("STRING", lex, Span(filename, start_line, start_col, len(lex) + 2)))
            continue

        # Numbers (int or float, scientific notation supported)
        if ch.isdigit():
            start_i = i
            start_col = col
            is_float = False
            while i < n and source[i].isdigit():
                i += 1
                col += 1
            if i < n and source[i] == "." and (i + 1 < n and source[i + 1].isdigit()):
                is_float = True
                i += 1
                col += 1
                while i < n and source[i].isdigit():
                    i += 1
                    col += 1
            if i < n and source[i] in "eE":
                is_float = True
                i += 1
                col += 1
                if i < n and source[i] in "+-":
                    i += 1
                    col += 1
                if i >= n or not source[i].isdigit():
                    raise NoetherError("LexError", "Malformed scientific notation literal", Span(filename, line, start_col, i - start_i))
                while i < n and source[i].isdigit():
                    i += 1
                    col += 1
            lex = source[start_i:i]
            sp = Span(filename, line, start_col, len(lex))
            if is_float:
                if not math.isfinite(float(lex)):
                    raise NoetherError("FloatOverflowError", f"Floating-point literal '{lex}' overflows IEEE-754 f64 range", sp)
            tokens.append(Token("FLOAT" if is_float else "INT", lex, sp))
            continue

        # Identifiers & keywords
        if ch.isalpha() or ch == "_":
            start_i = i
            start_col = col
            while i < n and (source[i].isalnum() or source[i] == "_"):
                i += 1
                col += 1
            lex = source[start_i:i]
            kind = lex if lex in KEYWORDS else "IDENT"
            tokens.append(Token(kind, lex, Span(filename, line, start_col, len(lex))))
            continue

        # Three-character operators
        if i + 2 < n and source[i:i + 3] == "<->":
            tokens.append(Token("BIARROW", "<->", Span(filename, line, col, 3)))
            i += 3
            col += 3
            continue

        # Multi-character operators
        if i + 1 < n and source[i:i + 2] in MULTI_CHAR_OPS:
            op = source[i:i + 2]
            tokens.append(Token(MULTI_CHAR_OPS[op], op, Span(filename, line, col, 2)))
            i += 2
            col += 2
            continue

        # Single-character tokens
        if ch in SINGLE_CHAR_TOKS:
            tokens.append(Token(SINGLE_CHAR_TOKS[ch], ch, Span(filename, line, col, 1)))
            i += 1
            col += 1
            continue

        raise NoetherError("LexError", f"Unexpected character '{ch}'", Span(filename, line, col, 1))

    tokens.append(Token("EOF", "", Span(filename, line, col, 1)))
    return tokens
