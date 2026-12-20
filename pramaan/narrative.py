"""IC note assembly with number-locked narrative.

The AI writes prose containing *slots* ({{fact:...}}, {{calc:...}}, {{period:...}}); values are filled from the
verified ledger and calculation results. A post-check rejects any paragraph with a digit outside a slot, so a
hallucinated figure cannot reach the note. Rejected or unavailable AI text falls back to the deterministic
template, labelled as such.
"""
from __future__ import annotations

import re
from decimal import Decimal

from .config import Config
from .llm import LLM, LLMError
from .reconcile import PROVISIONAL

SLOT_RE = re.compile(r"\{\{\s*(fact|calc|period)\s*:\s*([A-Za-z0-9_]+)(?:@([A-Za-z0-9_.=|]+))?\s*\}\}")


class SlotResolver:
    def __init__(self, cfg: Config, ledger: dict, metrics: dict, periods: list[dict]):
        self.cfg, self.ledger, self.metrics, self.periods = cfg, ledger, metrics, periods
        self.fy = [p["id"] for p in periods if int(p.get("months", 12)) == 12]

    def _pid(self, sel: str | None) -> str | None:
        if sel in (None, "latest"):
            return self.fy[-1] if self.fy else None
        if sel == "first":
            return self.fy[0] if self.fy else None
        return sel

    def fact(self, fid: str, sel: str | None):
        fd = self.cfg.field_map.get(fid)
        iid = f"{fid}@{self._pid(sel)}" if fd and fd.periodic else fid
        e = self.ledger.get(iid)
        if not e or e.get("value") in (None, "", []):
            return None
        s = e.get("source") or {}
        disp = "; ".join(i["text"] for i in e["value"]) if isinstance(e["value"], list) else e["display"]
        return {"text": disp, "cite": {"file_name": s.get("file_name"), "page": s.get("page"), "doc_id": s.get("doc_id")},
                "kind": "FACT", "id": iid, "uncertain": e["status"] in PROVISIONAL}

    def calc(self, mid: str, sel: str | None):
        m = self.metrics.get(mid)
        if not m:
            return None
        rs = m["results"]
        pick = None
        if len(rs) == 1:
            pick = rs[0]
        elif sel in ("low", "high"):
            pick = next((r for r in rs if r["scenario"].get("price") == sel
                         and r["scenario"].get("allotment", "1.0") in ("1.0", "1")), None)
        else:
            pid = self._pid(sel)
            pick = next((r for r in rs if r["period"] == pid), None) or \
                next((r for r in rs if r["scenario"].get("price") == "high"
                      and r["scenario"].get("allotment", "1.0") in ("1.0", "1")), None)
        if not pick or pick["status"] not in ("OK", "FLAGGED"):
            return None
        return {"text": pick["display"], "cite": {"formula": m["expr"], "key": pick["key"]}, "kind": "CALCULATION",
                "id": f"{mid}[{pick['key']}]", "uncertain": bool(pick["uncertain_inputs"])}

    def period(self, sel: str):
        pid = self._pid(sel)
        return {"text": pid, "cite": None, "kind": "PERIOD", "id": pid} if pid else None

    def resolve(self, kind: str, ident: str, sel: str | None):
        if kind == "fact":
            return self.fact(ident, sel)
        if kind == "calc":
            return self.calc(ident, sel)
        return self.period(ident)

    def segments(self, text: str) -> tuple[list[dict], list[str]]:
        segs, missing, pos = [], [], 0
        for m in SLOT_RE.finditer(text):
            if m.start() > pos:
                segs.append({"t": text[pos:m.start()]})
            r = self.resolve(m.group(1), m.group(2), m.group(3))
            if r:
                segs.append({"t": r["text"], "slot": r["kind"], "cite": r["cite"], "id": r["id"],
                             "uncertain": r.get("uncertain", False)})
            else:
                segs.append({"t": "[not available]", "slot": "MISSING", "id": m.group(0)})
                missing.append(m.group(0))
            pos = m.end()
        if pos < len(text):
            segs.append({"t": text[pos:]})
        return segs, missing

    def available_slots(self, section: dict) -> list[dict]:
        out = []
        for fid in section.get("facts", []) + section.get("periodic_facts", []):
            fd = self.cfg.field_map.get(fid)
            if not fd or fd.kind == "list":
                continue
            sels = [None] if not fd.periodic else ["latest", "first"] + self.fy
            for s in sels:
                r = self.fact(fid, s)
                if r:
                    out.append({"slot": "{{fact:%s%s}}" % (fid, f"@{s}" if s else ""), "means": fd.label,
                                "value": r["text"]})
        for mid in section.get("metrics", []) + section.get("periodic_metrics", []):
            m = self.metrics.get(mid)
            if not m:
                continue
            sels = [None]
            if "price" in m["dims"]:
                sels = ["low", "high"]
            elif "period" in m["dims"]:
                sels = ["latest"] + self.fy
            for s in sels:
                r = self.calc(mid, s)
                if r:
                    out.append({"slot": "{{calc:%s%s}}" % (mid, f"@{s}" if s else ""), "means": m["label"],
                                "value": r["text"]})
        out.append({"slot": "{{period:latest}}", "means": "latest full financial year", "value": self._pid("latest")})
        out.append({"slot": "{{period:first}}", "means": "first full financial year", "value": self._pid("first")})
        return out


def number_lock_check(text: str, resolver: SlotResolver) -> str | None:
    """Return a rejection reason, or None if the paragraph is safe."""
    for m in SLOT_RE.finditer(text):
        if resolver.resolve(m.group(1), m.group(2), m.group(3)) is None:
            return f"unknown or unavailable slot {m.group(0)}"
    stripped = SLOT_RE.sub("", text)
    if re.search(r"[\d०-९]", stripped):
        bad = re.findall(r"\S*[\d०-९]\S*", stripped)[:3]
        return "number written outside a slot: " + ", ".join(bad)
    if "{{" in stripped or "}}" in stripped:
        return "malformed slot"
    return None


NARRATIVE_SCHEMA = {"type": "object", "properties": {"paragraph": {"type": "string"}}, "required": ["paragraph"],
                    "additionalProperties": False}


def ai_paragraph(section: dict, resolver: SlotResolver, llm: LLM) -> tuple[str | None, str | None]:
    slots = resolver.available_slots(section)
    import json
    prompt = (
        "Write one paragraph (60-140 words) for the section of an IPO Investment Committee note named "
        f"'{section['title']}'. Purpose: {section['narrative'].get('guidance', '')}\n\n"
        "STRICT RULES:\n"
        "1. Every number, amount, percentage, ratio, date or year MUST be written as one of the slots below, copied "
        "exactly (e.g. {{calc:pe_ratio@high}}). Never type a digit yourself; write {{period:latest}} instead of a year.\n"
        "2. Use only facts that the slots provide. Do not add outside knowledge, opinions on whether to invest, or a "
        "recommendation.\n3. Neutral, factual, concise banking language.\n\n"
        "AVAILABLE SLOTS (value shown for your understanding only):\n" + json.dumps(slots, ensure_ascii=False, indent=1))
    try:
        data = llm.json_call(f"narrative:{section['id']}", "narrative",
                             "You draft sections of bank investment notes. You never invent figures.",
                             [{"type": "text", "text": prompt}], NARRATIVE_SCHEMA)
    except LLMError as e:
        return None, str(e)
    text = (data.get("paragraph") or "").strip()
    reason = number_lock_check(text, resolver)
    return (None, reason) if reason else (text, None)


def _fact_row(resolver: SlotResolver, cfg: Config, fid: str) -> dict | None:
    fd = cfg.field_map.get(fid)
    e = resolver.ledger.get(fid)
    if not fd or e is None:
        return None
    s = e.get("source") or {}
    row = {"id": fid, "label": fd.label, "display": e["display"], "status": e["status"], "label_type": "FACT",
           "cite": {"file_name": s.get("file_name"), "page": s.get("page"), "doc_id": s.get("doc_id"),
                    "quote": s.get("quote")} if s else None}
    if isinstance(e.get("value"), list):
        row["items"] = e["value"]
        row["display"] = f"{len(e['value'])} items"
    return row


def build_note(cfg: Config, ledger: dict, metrics: dict, policy_res: dict, periods: list[dict], llm: LLM | None,
               issue_type: str, decisions: list[dict]) -> dict:
    tpl = cfg.template
    resolver = SlotResolver(cfg, ledger, metrics, periods)
    variant = tpl.get("variants", {}).get(issue_type or "MAINBOARD", {})
    excluded = set(variant.get("exclude_sections", []))
    status_dec = {d["target"]: d for d in decisions if d["kind"] == "SECTION_STATUS"}
    sections, rejections = [], []
    for s in tpl["sections"]:
        if s["id"] in excluded:
            sections.append({"id": s["id"], "title": s["title"], "not_applicable": True, "populated": True,
                             "reason": variant.get("note", "Not applicable to this issue type.")})
            continue
        sec = {"id": s["id"], "title": s["title"], "facts": [], "metrics": [], "periodic": None, "narrative": None,
               "compliance": None, "recommendation_fields": s.get("recommendation_fields", []), "sources": []}
        for fid in s.get("facts", []):
            row = _fact_row(resolver, cfg, fid)
            if row:
                sec["facts"].append(row)
        if s.get("periodic_facts") or s.get("periodic_metrics"):
            cols = [p["id"] for p in periods]
            rows = []
            for fid in s.get("periodic_facts", []):
                fd = cfg.field_map[fid]
                cells = []
                for pid in cols:
                    e = ledger.get(f"{fid}@{pid}") or {}
                    src = e.get("source") or {}
                    cells.append({"display": e.get("display", "—"), "status": e.get("status", "MISSING"),
                                  "cite": {"file_name": src.get("file_name"), "page": src.get("page"),
                                           "doc_id": src.get("doc_id")} if src else None})
                rows.append({"id": fid, "label": fd.label, "label_type": "FACT", "cells": cells})
            for mid in s.get("periodic_metrics", []):
                m = metrics[mid]
                by_p = {r["period"]: r for r in m["results"]}
                cells = [{"display": by_p[p]["display"] if p in by_p and by_p[p]["status"] in ("OK", "FLAGGED")
                          else ("n/a" if p in by_p and by_p[p]["status"] == "NOT_APPLICABLE" else
                                ("not comparable" if p in by_p and by_p[p]["error_code"] == "NON_COMPARABLE_PERIOD"
                                 else "—")),
                          "status": by_p[p]["status"] if p in by_p else "MISSING"} for p in cols]
                rows.append({"id": mid, "label": m["label"], "label_type": "CALCULATION", "formula": m["expr"],
                             "cells": cells})
            sec["periodic"] = {"columns": cols, "rows": rows}
        for mid in s.get("metrics", []):
            m = metrics.get(mid)
            if not m:
                continue
            sec["metrics"].append({"id": mid, "label": m["label"], "label_type": "CALCULATION", "formula": m["expr"],
                                   "values": [{"key": r["key"], "display": r["display"], "status": r["status"]}
                                              for r in m["results"]]})
        if s.get("narrative"):
            text, origin, reason = None, "TEMPLATE", None
            if llm is not None and llm.available:
                text, reason = ai_paragraph(s, resolver, llm)
                if text:
                    origin = "AI"
                else:
                    rejections.append({"section": s["id"], "reason": reason})
            if not text:
                text = " ".join(s["narrative"]["template"].split())
            segs, missing = resolver.segments(text)
            sec["narrative"] = {"origin": origin, "label_type": "AI NARRATIVE" if origin == "AI" else
                                "SYSTEM NARRATIVE (template)", "slotted": text, "segments": segs,
                                "text": "".join(x["t"] for x in segs), "missing_slots": missing,
                                "rejected_ai_reason": reason}
        if s.get("compliance"):
            sec["compliance"] = {"conclusion": policy_res["conclusion"], "approval": policy_res["policy"]["approval"],
                                 "rules": [{"id": r["id"], "title": r["title"], "clause": r["clause"],
                                            "status": r["status"], "summary": r["summary"],
                                            "threshold": r["threshold_display"]} for r in policy_res["rules"]],
                                 "headroom": policy_res["headroom"]}
        cites = []
        for f in sec["facts"]:
            if f.get("cite") and f["cite"].get("file_name"):
                c = f"{f['cite']['file_name']} p.{f['cite']['page']}"
                if c not in cites:
                    cites.append(c)
        sec["sources"] = cites
        sec["populated"] = bool(
            any(f["status"] not in ("MISSING",) and f["display"] not in ("—",) for f in sec["facts"])
            or any(any(v["status"] in ("OK", "FLAGGED") for v in m["values"]) for m in sec["metrics"])
            or sec["compliance"] or sec["recommendation_fields"])
        d = status_dec.get(s["id"])
        sec["reviewer_status"] = ({"status": d["payload"].get("status"), "user": d["user"], "ts": d["ts"],
                                   "note": d["rationale"]} if d else {"status": "PENDING_REVIEW"})
        sections.append(sec)
    return {"template_id": tpl["template_id"], "template_version": tpl.get("version"), "title": tpl["title"],
            "issue_type": issue_type, "sections": sections, "narrative_rejections": rejections}
