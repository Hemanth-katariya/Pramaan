from decimal import Decimal

import pytest

from pramaan.expr import CalcError, Ref, evaluate, parse, refs, to_excel

VALUES = {("rev", "t"): Decimal("348.87"), ("rev", "t-1"): Decimal("251.64"), ("price", ""): Decimal("433"),
          ("amt", ""): Decimal("4000000000"), ("zero", ""): Decimal("0"), ("neg", ""): Decimal("-5")}


def resolve(r: Ref):
    return VALUES[(r.name, r.selector or "")]


def ev(s):
    flags = []
    return evaluate(parse(s), resolve, flags), flags


def test_growth_and_refs():
    t = parse("(rev[t] - rev[t-1]) / rev[t-1]")
    assert {(r.name, r.selector) for r in refs(t)} == {("rev", "t"), ("rev", "t-1")}
    v, _ = ev("(rev[t] - rev[t-1]) / rev[t-1]")
    assert abs(v - Decimal("0.38638")) < Decimal("0.00001")


def test_rounddown_whole_shares():
    v, _ = ev("rounddown(amt / price, 1)")
    assert v == Decimal("9237875")


def test_div_zero_is_an_error_not_a_number():
    with pytest.raises(CalcError) as e:
        ev("price / zero")
    assert e.value.code == "DIV_ZERO"


def test_negative_denominator_flagged():
    _, flags = ev("price / neg")
    assert any(f.startswith("NEGATIVE_DENOMINATOR") for f in flags)


def test_rejects_unsafe_syntax():
    for bad in ["__import__('os')", "price.real", "[1,2]", "lambda: 1"]:
        with pytest.raises(Exception):
            parse(bad)


def test_excel_translation_matches_engine():
    """Build a one-sheet workbook from to_excel() and recalculate it with an independent engine."""
    formulas = pytest.importorskip("formulas")
    import openpyxl
    import tempfile, os
    exprs = ["(rev[t] - rev[t-1]) / rev[t-1]", "rounddown(amt / price, 1)", "max(rev[t], price) - min(rev[t-1], 3)",
             "(rev[t] / rev[t-1]) ** (1 / 2) - 1"]
    cells = {("rev", "t"): "B1", ("rev", "t-1"): "B2", ("price", ""): "B3", ("amt", ""): "B4"}
    wb = openpyxl.Workbook()
    ws = wb.active
    for (k, sel), addr in cells.items():
        ws[addr] = float(VALUES[(k, sel)])
    for i, s in enumerate(exprs, start=1):
        ws[f"D{i}"] = "=" + to_excel(parse(s), lambda r: cells[(r.name, r.selector or "")])
    path = os.path.join(tempfile.mkdtemp(), "t.xlsx")
    wb.save(path)
    sol = formulas.ExcelModel().loads(path).finish().calculate()
    got = {k.split("!")[-1]: v.value[0, 0] for k, v in sol.items() if "!D" in k.upper()}
    for i, s in enumerate(exprs, start=1):
        expect = float(ev(s)[0])
        assert abs(got[f"D{i}"] - expect) <= 1e-9 * max(1, abs(expect)), (s, got[f"D{i}"], expect)
