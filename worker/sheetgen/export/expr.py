# -*- coding: utf-8 -*-
"""
Выражения эталона стадии 3: разбор, имена параметров, вычисление, отрицание.

Эталон обязан быть точным: координата получает выражение, только если оно вычисляется в нарисованную координату.
Вычисление нужно экспорту для этой проверки, поэтому оно здесь, а не у потребителя. Разбор — через ast: только
числа, имена, + − × / **, унарный минус и функции из FUNCS, как в контракте (pipeline/FORMATS.md).
"""
from __future__ import annotations

import ast
import math
import re
from functools import lru_cache

FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos,
         "atan": math.atan, "atan2": math.atan2, "radians": math.radians, "degrees": math.degrees, "hypot": math.hypot,
         "abs": abs, "min": min, "max": max}


class ExprError(ValueError):
    pass


@lru_cache(maxsize=65536)
def _tree(expr: str):
    try:
        return ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise ExprError(f"синтаксис: {expr!r}") from e


def names(expr: str) -> frozenset:
    """Имена параметров в выражении. Неразбираемое выражение — ExprError."""
    return frozenset(n.id for n in ast.walk(_tree(str(expr))) if isinstance(n, ast.Name) and n.id not in FUNCS and n.id != "pi")


def evaluate(expr, values: dict) -> float:
    if isinstance(expr, (int, float)):
        return float(expr)

    def go(n):
        if isinstance(n, ast.Expression):
            return go(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name):
            if n.id == "pi":
                return math.pi
            if n.id not in values:
                raise ExprError(f"нет параметра {n.id}")
            return float(values[n.id])
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = go(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a, b = go(n.left), go(n.right)
            op = type(n.op)
            if op is ast.Add:
                return a + b
            if op is ast.Sub:
                return a - b
            if op is ast.Mult:
                return a * b
            if op is ast.Div:
                return a / b
            if op is ast.Pow:
                return a ** b
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and not n.keywords:
            return float(FUNCS[n.func.id](*[go(a) for a in n.args]))
        raise ExprError(f"недопустимый узел {type(n).__name__} в {expr!r}")

    try:
        return go(_tree(str(expr)))
    except ExprError:
        raise
    except (ZeroDivisionError, ValueError, OverflowError, TypeError) as e:
        raise ExprError(f"{type(e).__name__}: {e} в {expr!r}") from e


def _wrapped(s: str) -> bool:
    """Скобка, открытая первым знаком, закрывается последним: «(a) + (b)» — нет, «(a + b)» — да."""
    if not (s.startswith("(") and s.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(s):
        depth += ch == "("
        depth -= ch == ")"
        if depth == 0 and i < len(s) - 1:
            return False
    return True


NAME = re.compile(r"[A-Za-z_]\w*")


def neg(e: str) -> str:
    """−e без лишних скобок. Раньше «-(a) + b» превращалось в «a) + b»: снимались первый и последний знаки,
    хотя скобки не были парой (выражение переставало разбираться)."""
    e = str(e).strip()
    if e == "0":
        return "0"
    if e.startswith("-") and (NAME.fullmatch(e[1:]) or _wrapped(e[1:])):
        inner = e[1:]
        return inner[1:-1] if _wrapped(inner) and not NAME.fullmatch(inner) else inner
    if NAME.fullmatch(e):
        return f"-{e}"
    return f"-({e})"
