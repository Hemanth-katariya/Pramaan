"""A small, safe expression language shared by the Decimal calculator and the Excel writer.

The same parsed tree is evaluated exactly (Decimal) and rendered as an Excel formula, so the
IPO Working's live formulas always compute what the engine computed.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Callable

FUNCS = {"rounddown", "min", "max"}


class CalcError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Ref:
    name: str
    selector: str | None  # None | 't' | 't-1' | 'latest' | 'first' | explicit period id


def parse(expr: str) -> ast.Expression:
    tree = ast.parse(expr, mode="eval")
    _validate(tree.body)
    return tree


def _validate(n: ast.AST) -> None:
    if isinstance(n, ast.BinOp):
        if not isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            raise ValueError(f"operator not allowed: {type(n.op).__name__}")
        _validate(n.left)
        _validate(n.right)
    elif isinstance(n, ast.UnaryOp):
        if not isinstance(n.op, (ast.USub, ast.UAdd)):
            raise ValueError("unary operator not allowed")
        _validate(n.operand)
    elif isinstance(n, ast.Constant):
        if not isinstance(n.value, (int, float)):
            raise ValueError("only numeric constants allowed")
    elif isinstance(n, ast.Name):
        pass
    elif isinstance(n, ast.Subscript):
        if not isinstance(n.value, ast.Name):
            raise ValueError("subscript must apply to a name")
        _selector(n)
    elif isinstance(n, ast.Call):
        if not isinstance(n.func, ast.Name) or n.func.id not in FUNCS:
            raise ValueError("function not allowed")
        for a in n.args:
            _validate(a)
    else:
        raise ValueError(f"syntax not allowed: {type(n).__name__}")


def _selector(n: ast.Subscript) -> str:
    s = n.slice
    if isinstance(s, ast.Name):
        return s.id
    if isinstance(s, ast.Constant) and isinstance(s.value, str):
        return s.value
    if (isinstance(s, ast.BinOp) and isinstance(s.op, ast.Sub) and isinstance(s.left, ast.Name)
            and s.left.id == "t" and isinstance(s.right, ast.Constant)):
        return f"t-{s.right.value}"
    raise ValueError("unsupported period selector")


def refs(tree: ast.Expression) -> list[Ref]:
    out: list[Ref] = []

    def walk(n):
        if isinstance(n, ast.Subscript):
            out.append(Ref(n.value.id, _selector(n)))
            return
        if isinstance(n, ast.Name):
            out.append(Ref(n.id, None))
            return
        if isinstance(n, ast.Call):
            for a in n.args:
                walk(a)
            return
        for c in ast.iter_child_nodes(n):
            walk(c)

    walk(tree.body)
    return out


def evaluate(tree: ast.Expression, resolve: Callable[[Ref], Decimal], flags: list[str]) -> Decimal:
    def ev(n) -> Decimal:
        if isinstance(n, ast.Constant):
            return Decimal(str(n.value))
        if isinstance(n, ast.Name):
            return resolve(Ref(n.id, None))
        if isinstance(n, ast.Subscript):
            return resolve(Ref(n.value.id, _selector(n)))
        if isinstance(n, ast.UnaryOp):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.Call):
            args = [ev(a) for a in n.args]
            if n.func.id == "rounddown":
                if args[1] == 0:
                    raise CalcError("DIV_ZERO", "rounddown multiple is zero")
                return (args[0] / args[1]).to_integral_value(rounding=ROUND_FLOOR) * args[1]
            return min(args) if n.func.id == "min" else max(args)
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, ast.Div):
                if b == 0:
                    raise CalcError("DIV_ZERO", f"denominator {ast.unparse(n.right)} is zero")
                if b < 0:
                    flags.append(f"NEGATIVE_DENOMINATOR: {ast.unparse(n.right)}")
                return a / b
            if isinstance(n.op, ast.Pow):
                if b == b.to_integral_value():
                    return a ** int(b)
                if a < 0:
                    raise CalcError("INVALID_POWER", "fractional power of a negative number")
                return a ** b
        raise CalcError("BAD_EXPR", type(n).__name__)

    return ev(tree.body)


def to_excel(tree: ast.Expression, ref: Callable[[Ref], str]) -> str:
    def ex(n) -> str:
        if isinstance(n, ast.Constant):
            return repr(n.value) if isinstance(n.value, float) else str(n.value)
        if isinstance(n, ast.Name):
            return ref(Ref(n.id, None))
        if isinstance(n, ast.Subscript):
            return ref(Ref(n.value.id, _selector(n)))
        if isinstance(n, ast.UnaryOp):
            return ("-" if isinstance(n.op, ast.USub) else "+") + f"({ex(n.operand)})"
        if isinstance(n, ast.Call):
            args = [ex(a) for a in n.args]
            if n.func.id == "rounddown":
                return f"(INT(({args[0]})/({args[1]}))*({args[1]}))"
            return f"{n.func.id.upper()}({','.join(args)})"
        if isinstance(n, ast.BinOp):
            op = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "^"}[type(n.op)]
            return f"({ex(n.left)}{op}{ex(n.right)})"
        raise ValueError(type(n).__name__)

    return "=" + ex(tree.body)
