"""Noether Programming Language Compiler & Runtime (v1.4.0)."""
import sys

__version__ = "1.4.0"

# Raise Python's recursion limit so deep valid ASTs (e.g. 500-term sums) never trigger raw RecursionError.
if sys.getrecursionlimit() < 10000:
    sys.setrecursionlimit(10000)
