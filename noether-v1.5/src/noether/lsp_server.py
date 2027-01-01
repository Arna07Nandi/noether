"""JSON-RPC 2.0 Language Server Protocol (LSP) for Noether.

Exposes Noether's physical verification capabilities directly to editors:
- Real-time diagnostics (SI dimensions, SO(3) frame mismatches, linear ownership,
  symbolic Lie-derivative conservation errors, integrator incompatibilities)
- Hover documentation displaying inferred physical dimensions, frames, ports, and functions
- Go-to-definition for frames, ports, structs, functions, hybrids, and variables
- Context completions for SI units, declared frames, and physical intrinsics
"""
from __future__ import annotations
import json
import re
import sys
from typing import Any, Dict, List, Optional
from . import __version__
from .diagnostics import NoetherError
from .dimensions import UNIT_TABLE
from .parser import parse_source
from .typechecker import TypeChecker

MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MiB cap to prevent OOM DoS
MAX_HEADER_LINE = 8192
MAX_HEADERS = 64


class NoetherLSP:
    def __init__(self) -> None:
        self.documents: Dict[str, str] = {}
        self.checkers: Dict[str, TypeChecker] = {}

    def analyze(self, uri: str, text: str) -> List[Dict[str, Any]]:
        self.documents[uri] = text
        diagnostics: List[Dict[str, Any]] = []
        try:
            prog = parse_source(text, filename=uri)
            tc = TypeChecker()
            tc.check_program(prog)
            self.checkers[uri] = tc
        except NoetherError as e:
            line = max(0, (e.span.line - 1) if e.span else 0)
            col = max(0, (e.span.col - 1) if e.span else 0)
            length = max(1, e.span.length if e.span else 1)
            msg = f"[{e.category}] {e.message}"
            if e.hint:
                msg += f"\nHint: {e.hint}"
            diagnostics.append({
                "range": {
                    "start": {"line": line, "character": col},
                    "end": {"line": line, "character": col + length},
                },
                "severity": 1,
                "source": f"noether-v{__version__}",
                "message": msg,
            })
        except RecursionError:
            diagnostics.append({
                "range": {
                    "start": {"line": 0, "character": 0},
                    "end": {"line": 0, "character": 1},
                },
                "severity": 1,
                "source": f"noether-v{__version__}",
                "message": "[SyntaxError] Maximum expression/AST nesting depth exceeded.",
            })
        return diagnostics

    def _word_at(self, uri: str, line: int, character: int) -> Optional[str]:
        text = self.documents.get(uri, "")
        lines = text.splitlines()
        if not (0 <= line < len(lines)):
            return None
        row = lines[line]
        for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", row):
            if m.start() <= character <= m.end():
                return m.group(0)
        return None

    def handle_hover(self, uri: str, line: int, character: int) -> Optional[Dict[str, Any]]:
        word = self._word_at(uri, line, character)
        if not word:
            return None
        tc = self.checkers.get(uri)
        if tc and word in tc.hover_info:
            extra = ""
            if word in tc.hybrids:
                smts = [r for r in tc.smt_results if word in r.property_desc]
                if smts:
                    extra = "\n\n**SMT Proofs:** " + "; ".join(f"`{r.status}` ({r.elapsed_ms} ms)" for r in smts)
            return {
                "contents": {
                    "kind": "markdown",
                    "value": f"**Noether v{__version__} Physical Type**\n\n{tc.hover_info[word]}{extra}",
                }
            }
        if word in UNIT_TABLE:
            u = UNIT_TABLE[word]
            return {
                "contents": {
                    "kind": "markdown",
                    "value": f"**SI Unit `{word}`**\n\nDimension: `{u.dim}` | SI scale factor: `{u.scale}`",
                }
            }
        return None

    def handle_definition(self, uri: str, line: int, character: int) -> Optional[Dict[str, Any]]:
        word = self._word_at(uri, line, character)
        if not word:
            return None
        tc = self.checkers.get(uri)
        if tc and word in tc.symbol_defs:
            sp = tc.symbol_defs[word]
            l0 = max(0, sp.line - 1)
            c0 = max(0, sp.col - 1)
            return {
                "uri": uri,
                "range": {"start": {"line": l0, "character": c0}, "end": {"line": l0, "character": c0 + sp.length}},
            }
        return None

    def handle_completion(self, uri: str) -> List[Dict[str, Any]]:
        items = [{"label": u, "kind": 12, "detail": f"SI Unit ({spec.dim})"} for u, spec in sorted(UNIT_TABLE.items())]
        tc = self.checkers.get(uri)
        if tc:
            for fr in sorted(tc.frames):
                items.append({"label": fr, "kind": 7, "detail": "Coordinate Frame"})
            for fn in sorted(tc.functions):
                items.append({"label": fn, "kind": 3, "detail": tc.hover_info.get(fn, "Function")})
        return items

    @staticmethod
    def _invalid_params(req_id: Any, detail: str) -> Optional[Dict[str, Any]]:
        if req_id is None:
            return None
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"Invalid params: {detail}"}}

    def handle_request(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not isinstance(msg, dict):
            return None
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return self._invalid_params(req_id, "params must be an object")

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "capabilities": {
                        "textDocumentSync": 1,
                        "hoverProvider": True,
                        "definitionProvider": True,
                        "completionProvider": {"triggerCharacters": ["[", "@", "."]},
                    },
                    "serverInfo": {"name": "noether-lsp", "version": __version__},
                },
            }
        if method == "textDocument/didClose":
            td = params.get("textDocument")
            if isinstance(td, dict) and isinstance(td.get("uri"), str):
                uri = td["uri"]
                self.documents.pop(uri, None)
                self.checkers.pop(uri, None)
            return None
        if method in ("textDocument/didOpen", "textDocument/didChange"):
            td = params.get("textDocument")
            if not isinstance(td, dict) or not isinstance(td.get("uri"), str):
                return self._invalid_params(req_id, "missing textDocument.uri")
            uri = td["uri"]
            if method == "textDocument/didOpen":
                text = td.get("text", "")
            else:
                changes = params.get("contentChanges")
                if not isinstance(changes, list) or not changes or not isinstance(changes[-1], dict):
                    return None
                text = changes[-1].get("text", "")
            if not isinstance(text, str):
                return self._invalid_params(req_id, "document text must be a string")
            diags = self.analyze(uri, text)
            return {"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics", "params": {"uri": uri, "diagnostics": diags}}
        if method in ("textDocument/hover", "textDocument/definition"):
            td = params.get("textDocument")
            pos = params.get("position")
            if not (isinstance(td, dict) and isinstance(td.get("uri"), str) and isinstance(pos, dict)):
                return self._invalid_params(req_id, "missing textDocument or position")
            line = pos.get("line")
            char = pos.get("character")
            if not (isinstance(line, int) and isinstance(char, int)):
                return self._invalid_params(req_id, "position line/character must be integers")
            if method == "textDocument/hover":
                res = self.handle_hover(td["uri"], line, char)
            else:
                res = self.handle_definition(td["uri"], line, char)
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        if method == "textDocument/completion":
            td = params.get("textDocument")
            if not (isinstance(td, dict) and isinstance(td.get("uri"), str)):
                return self._invalid_params(req_id, "missing textDocument.uri")
            res = self.handle_completion(td["uri"])
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        if method == "shutdown":
            return {"jsonrpc": "2.0", "id": req_id, "result": None}
        return None


def _read_exact(stream: Any, length: int) -> Optional[bytes]:
    chunks: List[bytes] = []
    remaining = length
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def run_stdio_lsp() -> None:
    lsp = NoetherLSP()
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        headers: Dict[str, str] = {}
        header_count = 0
        malformed_header = False
        while True:
            line = stdin.readline(MAX_HEADER_LINE + 1)
            if not line:
                return
            if len(line) > MAX_HEADER_LINE:
                malformed_header = True
                break
            if line in (b"\r\n", b"\n"):
                break
            header_count += 1
            if header_count > MAX_HEADERS:
                malformed_header = True
                break
            if b":" in line:
                try:
                    k, v = line.decode("utf-8").split(":", 1)
                    headers[k.strip().lower()] = v.strip()
                except UnicodeDecodeError:
                    malformed_header = True
                    break
        if malformed_header:
            continue
        try:
            length = int(headers.get("content-length", "0"))
        except ValueError:
            continue
        if length <= 0 or length > MAX_CONTENT_LENGTH:
            continue
        body = _read_exact(stdin, length)
        if body is None:
            return
        try:
            msg = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(msg, dict) and msg.get("method") == "exit":
            return
        resp = lsp.handle_request(msg)
        if resp is not None:
            raw = json.dumps(resp).encode("utf-8")
            stdout.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
            stdout.flush()
