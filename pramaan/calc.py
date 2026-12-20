"""Deterministic calculation engine (UC2 Task 4).

Every metric is evaluated on unrounded Decimal inputs from the ledger, per period and per scenario
(price band low/high x allotment), with formula, inputs, unit, period and source lineage recorded.
Division by zero, negative denominators and non-comparable periods are flagged, not hidden.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from .config import Config
from .expr import CalcError, Ref, evaluate, parse, refs
from .numparse import fmt_value
from .reconcile import PROVISIONAL

SCENARIO_VARS = {"price", "allotment"}
BUILTINS = {"fy_span"}


class Calculator:
    def __init__(self, cfg: Config, ledger: dict[str, dict], periods: list[dict], scenarios: dict):
        self.cfg = cfg
        self.ledger = ledger
        self.periods = periods
        self.fy = [p for p in periods if int(p.get("months", 12)) == 12]
        self.fields = cfg.field_map
        self.case_inputs = {c["id"] for c in cfg.case_inputs}
        self.metrics = {m["id"]: {**m, "tree": parse(m["expr"])} for m in cfg.metrics}
        self.price_labels = list(scenarios.get("price", ["low", "high"]))
        self.allotments = [Decimal(str(a)) for a in scenarios.get("allotment", [1.0])]
        self._dims: dict[str, set] = {}
        self._memo: dict[tuple, dict] = {}

    # ---------------- structure ----------------
    def dims(self, mid: str, _stack: tuple = ()) -> set:
        if mid in self._dims:
            return self._dims[mid]
        if mid in _stack:
            raise ValueError(f"circular metric definition: {' -> '.join(_stack + (mid,))}")
        m = self.metrics[mid]
        d = {"period"} if m.get("per_period") else set()
        for r in refs(m["tree"]):
            if r.name in SCENARIO_VARS:
                d.add(r.name)
            elif r.name in self.metrics:
                d |= self.dims(r.name, _stack + (mid,)) - {"period"}
        self._dims[mid] = d
        return d

    def field_deps(self, mid: str) -> set[str]:
        out: set[str] = set()
        for r in refs(self.metrics[mid]["tree"]):
            if r.name in self.metrics:
                out |= self.field_deps(r.name)
            elif r.name in self.fields or r.name in self.case_inputs:
                out.add(r.name)
        return out

    def contexts(self, mid: str) -> list[dict]:
        d = self.dims(mid)
        ctxs: list[dict] = [{}]
        if "period" in d:
            ctxs = [{**c, "t": i} for c in ctxs for i in range(len(self.periods))]
        if "price" in d:
            ctxs = [{**c, "price": p} for c in ctxs for p in self.price_labels]
        if "allotment" in d:
            ctxs = [{**c, "allotment": a} for c in ctxs for a in self.allotments]
        return ctxs

    def key(self, mid: str, ctx: dict) -> str:
        d = self.dims(mid)
        parts = []
        if "period" in d:
            parts.append(self.periods[ctx["t"]]["id"])
        if "price" in d:
            parts.append(f"price={ctx['price']}")
        if "allotment" in d:
            parts.append(f"allotment={ctx['allotment']}")
        return "|".join(parts) or "value"

    # ---------------- evaluation ----------------
    def _period(self, sel: str | None, ctx: dict, name: str) -> str:
        if sel is None:
            raise CalcError("PERIOD_REQUIRED", f"{name} is per-period; use {name}[t] / [latest]")
        if sel == "latest":
            if not self.fy:
                raise CalcError("MISSING_INPUT", "no full-year period defined")
            return self.fy[-1]["id"]
        if sel == "first":
            return self.fy[0]["id"]
        if sel == "t" or sel.startswith("t-"):
            if "t" not in ctx:
                raise CalcError("PERIOD_REQUIRED", f"{name}[{sel}] used outside a per-period metric")
            k = int(sel[2:]) if sel.startswith("t-") else 0
            i = ctx["t"] - k
            if i < 0:
                raise CalcError("NOT_APPLICABLE", "no prior period available")
            cur, prev = self.periods[ctx["t"]], self.periods[i]
            if k and int(cur.get("months", 12)) != int(prev.get("months", 12)):
                raise CalcError("NON_COMPARABLE_PERIOD",
                                f"{cur['id']} ({cur.get('months')} months) vs {prev['id']} ({prev.get('months')} months)")
            return self.periods[i]["id"]
        return sel

    def _resolve(self, r: Ref, ctx: dict, lineage: list, uncertain: list) -> Decimal:
        if r.name == "price":
            if "price" not in ctx:
                raise CalcError("BAD_EXPR", "price used outside a price scenario")
            e = self.ledger.get(f"price_band_{ctx['price']}")
            if not e or not isinstance(e.get("value"), Decimal):
                raise CalcError("MISSING_INPUT", f"price_band_{ctx['price']}")
            if e["status"] in PROVISIONAL:
                uncertain.append(e["id"])
            lineage.append(self._lin(e, "price"))
            return e["value"]
        if r.name == "allotment":
            return ctx["allotment"]
        if r.name == "fy_span":
            if len(self.fy) < 2:
                raise CalcError("MISSING_INPUT", "need two full-year periods")
            return Decimal(len(self.fy) - 1)
        if r.name in self.metrics:
            sub = {k: v for k, v in ctx.items() if k != "t"}
            mdims = self.dims(r.name)
            if "period" in mdims:
                pid = self._period(r.selector or ("t" if "t" in ctx else None), ctx, r.name)
                sub["t"] = next(i for i, p in enumerate(self.periods) if p["id"] == pid)
            res = self.result(r.name, sub)
            if res["status"] == "ERROR":
                raise CalcError("DEPENDENCY_ERROR", f"{r.name}: {res['error']}")
            uncertain.extend(res["uncertain_inputs"])
            lineage.append({"name": r.name, "id": f"{r.name}[{res['key']}]", "value": res["value"],
                            "display": res["display"], "kind": "metric"})
            return Decimal(res["value"])
        fd = self.fields.get(r.name)
        if fd is None and r.name not in self.case_inputs:
            raise CalcError("BAD_EXPR", f"unknown name {r.name}")
        periodic = fd.periodic if fd else False
        iid = f"{r.name}@{self._period(r.selector, ctx, r.name)}" if periodic else r.name
        e = self.ledger.get(iid)
        if not e or e["status"] in ("MISSING", "NOT_APPLICABLE") or not isinstance(e.get("value"), Decimal):
            raise CalcError("MISSING_INPUT", iid)
        if e["status"] in PROVISIONAL:
            uncertain.append(iid)
        lineage.append(self._lin(e, r.name))
        return e["value"]

    @staticmethod
    def _lin(e: dict, name: str) -> dict:
        s = e.get("source") or {}
        return {"name": name, "id": e["id"], "value": e["value"], "display": e["display"], "kind": "field",
                "status": e["status"], "file_name": s.get("file_name"), "page": s.get("page"),
                "doc_id": s.get("doc_id")}

    def result(self, mid: str, ctx: dict) -> dict:
        ctx = {k: v for k, v in ctx.items() if k in ("t", "price", "allotment")}
        d = self.dims(mid)
        ctx = {k: v for k, v in ctx.items() if (k == "t" and "period" in d) or (k in d)}
        mk = (mid, tuple(sorted(ctx.items())))
        if mk in self._memo:
            return self._memo[mk]
        m = self.metrics[mid]
        lineage: list = []
        uncertain: list = []
        flags: list[str] = []
        res: dict[str, Any] = {
            "key": self.key(mid, ctx), "period": self.periods[ctx["t"]]["id"] if "t" in ctx else None,
            "scenario": {k: str(v) for k, v in ctx.items() if k in ("price", "allotment")},
            "value": None, "display": "—", "status": "OK", "error_code": None, "error": None, "flags": flags,
            "inputs": lineage, "uncertain_inputs": uncertain,
        }
        try:
            v = evaluate(m["tree"], lambda r: self._resolve(r, ctx, lineage, uncertain), flags)
            res["value"] = v
            res["display"] = fmt_value(v, m["unit"])
            if flags:
                res["status"] = "FLAGGED"
        except CalcError as e:
            res["status"] = "NOT_APPLICABLE" if e.code == "NOT_APPLICABLE" else "ERROR"
            res["error_code"], res["error"] = e.code, str(e)
        res["uncertain_inputs"] = sorted(set(uncertain))
        self._memo[mk] = res
        return res

    def run_all(self) -> dict[str, dict]:
        out = {}
        for mid, m in self.metrics.items():
            results = [self.result(mid, c) for c in self.contexts(mid)]
            for r in results:
                if m.get("check_against") and r["status"] in ("OK", "FLAGGED"):
                    r["check"] = self._check(m, r)
            out[mid] = {
                "id": mid, "label": m["label"], "group": m["group"], "unit": m["unit"], "expr": m["expr"],
                "note": m.get("note", ""), "dims": sorted(self.dims(mid)), "check_against": m.get("check_against"),
                "results": results,
            }
        return out

    def _check(self, m: dict, r: dict) -> dict:
        fid = m["check_against"]
        fd = self.fields.get(fid)
        iid = f"{fid}@{r['period']}" if fd and fd.periodic and r["period"] else fid
        e = self.ledger.get(iid)
        if not e or not isinstance(e.get("value"), Decimal):
            return {"against": iid, "ok": None, "note": "reported figure not available"}
        tol = e.get("precision") or Decimal(0)
        diff = r["value"] - e["value"]
        return {"against": iid, "reported": e["value"], "reported_display": e["display"], "difference": diff,
                "tolerance": tol, "ok": abs(diff) <= tol + abs(e["value"]) * Decimal("1e-12")}
