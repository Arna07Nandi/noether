"""Noether Programming Language Compiler & Runtime (v1.3.0)."""
import sys

__version__ = "1.3.0"

if sys.getrecursionlimit() < 10000:
    sys.setrecursionlimit(10000)
