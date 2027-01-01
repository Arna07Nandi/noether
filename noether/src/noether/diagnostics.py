"""Source spans and structured compiler diagnostics for Noether."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Span:
    file: str
    line: int
    col: int
    length: int = 1


class NoetherError(Exception):
    """Base error with source span, category, and optional physical hint."""
    def __init__(
        self,
        category: str,
        message: str,
        span: Optional[Span] = None,
        hint: Optional[str] = None,
    ):
        super().__init__(message)
        self.category = category
        self.message = message
        self.span = span
        self.hint = hint

    def format(self, sources: Optional[dict[str, str]] = None) -> str:
        lines = [f"error[{self.category}]: {self.message}"]
        if self.span is not None:
            lines.append(f"  --> {self.span.file}:{self.span.line}:{self.span.col}")
            if sources and self.span.file in sources:
                src_lines = sources[self.span.file].splitlines()
                if 1 <= self.span.line <= len(src_lines):
                    src_line = src_lines[self.span.line - 1]
                    gutter = str(self.span.line)
                    pad = " " * len(gutter)
                    caret_pos = max(0, self.span.col - 1)
                    caret_len = max(1, self.span.length)
                    lines.append(f"  {pad} |")
                    lines.append(f"  {gutter} | {src_line}")
                    lines.append(f"  {pad} | {' ' * caret_pos}{'^' * caret_len}")
        if self.hint:
            lines.append(f"  = hint: {self.hint}")
        return "\n".join(lines)
