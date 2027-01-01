"""Noether Programming Language Compiler & Runtime (v1.2.0)."""
import sys

__version__ = "1.2.0"

# Raise Python's recursion limit so deep valid ASTs (e.g. 500-term sums) never trigger raw RecursionError.
if sys.getrecursionlimit() < 10000:
    sys.setrecursionlimit(10000)
