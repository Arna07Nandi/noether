"""Phase 9 — JSON-RPC 2.0 Language Server Protocol (LSP) for Noether v0.2.

Exposes Noether's unique physical verification capabilities directly to editors:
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
from .diagnostics import NoetherError
from .dimensions import UNIT_TABLE
from .parser import parse_source
from .typechecker import TypeChecker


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
                "source": "noether-v0.3",
                "message": msg,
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
            return {"contents": {"kind": "markdown", "value": f"**Noether v0.3 Physical Type**\n\n{tc.hover_info[word]}{extra}"}}
        if word in UNIT_TABLE:
            u = UNIT_TABLE[word]
            return {"contents": {"kind": "markdown", "value": f"**SI Unit `{word}`**\n\nDimension: `{u.dim}` | SI scale factor: `{u.scale}`"}}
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

    def handle_request(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params", {})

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
                    "serverInfo": {"name": "noether-lsp", "version": "0.3.0"},
                },
            }
        if method in ("textDocument/didOpen", "textDocument/didChange"):
            td = params.get("textDocument", {})
            uri = td.get("uri", "")
            text = td.get("text") if method == "textDocument/didOpen" else params.get("contentChanges", [{}])[-1].get("text", "")
            diags = self.analyze(uri, text)
            return {"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics", "params": {"uri": uri, "diagnostics": diags}}
        if method == "textDocument/hover":
            pos = params["position"]
            res = self.handle_hover(params["textDocument"]["uri"], pos["line"], pos["character"])
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        if method == "textDocument/definition":
            pos = params["position"]
            res = self.handle_definition(params["textDocument"]["uri"], pos["line"], pos["character"])
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        if method == "textDocument/completion":
            res = self.handle_completion(params["textDocument"]["uri"])
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        if method == "shutdown":
            return {"jsonrpc": "2.0", "id": req_id, "result": None}
        return None


def run_stdio_lsp() -> None:
    lsp = NoetherLSP()
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        headers = {}
        while True:
            line = stdin.readline()
            if not line:
                return
            if line in (b"\r\n", b"\n"):
                break
            if b":" in line:
                k, v = line.decode("utf-8").split(":", 1)
                headers[k.strip().lower()] = v.strip()
        length = int(headers.get("content-length", "0"))
        if length <= 0:
            continue
        body = stdin.read(length)
        msg = json.loads(body.decode("utf-8"))
        if msg.get("method") == "exit":
            return
        resp = lsp.handle_request(msg)
        if resp is not None:
            raw = json.dumps(resp).encode("utf-8")
            stdout.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
            stdout.flush()
