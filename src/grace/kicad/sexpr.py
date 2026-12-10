"""Minimal reader for KiCad's S-expression files (.kicad_sch, .kicad_pro is JSON)."""
from __future__ import annotations

import re

_TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')
_UNESCAPE = re.compile(r"\\(.)")


class Sym(str):
    """An unquoted atom (keyword or number), as opposed to a quoted string."""


def parse(text: str) -> list:
    """Parse one S-expression into nested lists of Sym / str."""
    stack: list[list] = [[]]
    for m in _TOKEN.finditer(text):
        tok = m.group(0)
        if tok == "(":
            stack.append([])
        elif tok == ")":
            done = stack.pop()
            stack[-1].append(done)
        elif tok[0] == '"':
            stack[-1].append(_UNESCAPE.sub(lambda e: {"n": "\n", "t": "\t"}.get(e.group(1), e.group(1)), tok[1:-1]))
        else:
            stack[-1].append(Sym(tok))
    if len(stack) != 1 or not stack[0]:
        raise ValueError("unbalanced S-expression")
    return stack[0][0]


def head(node) -> str | None:
    return node[0] if isinstance(node, list) and node and isinstance(node[0], Sym) else None


def children(node, name: str):
    """Direct child lists named ``name``."""
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == name]


def child(node, name: str):
    for c in node[1:]:
        if isinstance(c, list) and c and c[0] == name:
            return c
    return None


def value(node, name: str, default=None):
    """First argument of child ``name``, e.g. value(sym, "lib_id")."""
    c = child(node, name)
    return c[1] if c is not None and len(c) > 1 else default


def at(node) -> tuple[float, float, float]:
    """(x, y, angle) of the node's (at ...) child."""
    c = child(node, "at")
    if c is None:
        return 0.0, 0.0, 0.0
    vals = [float(v) for v in c[1:4]]
    return vals[0], vals[1], vals[2] if len(vals) > 2 else 0.0


def properties(node) -> dict[str, str]:
    return {p[1]: p[2] for p in children(node, "property") if len(p) > 2}
