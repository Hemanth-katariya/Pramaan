"""Exception report (UC2 Task 3): missing fields, conflicting values, stale market data, unsupported
calculations, low-confidence items and policy breaches. IDs are stable across versions so reviewer
acknowledgements and resolutions carry forward."""
from __future__ import annotations

import hashlib

from .numparse import fmt_value

SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _ex(eid, etype, severity, subject, message, **kw) -> dict:
    return {"id": eid, "type": etype, "severity": severity, "subject": subject, "message": message,
            "status": "OPEN", "resolution": None, **kw}


def build_exceptions(cfg, ledger: dict, metrics: dict, policy_res: dict, docs: list[dict], stale: dict,
                     note: dict, extraction_errors: list[str], decisions: list[dict]) -> list[dict]:
    out: list[dict] = []
    doc_map = {d["doc_id"]: d for d in docs}

    # ---- documents ----
    for d in docs:
        if d.get("ocr_pages"):
            pending = d.get("ocr_pending", d["ocr_pages"])
            if pending:
                out.append(_ex(f"OCR_REQUIRED:{d['doc_id']}", "OCR_REQUIRED", "high", d["doc_id"],
                               f"{d['file_name']}: {len(pending)} scanned page(s) not yet transcribed "
                               f"({', '.join(map(str, pending[:8]))}). Fields on these pages cannot be extracted.",
                               file_name=d["file_name"], pages=pending))
    for doc_id, reason in stale.items():
        d = doc_map[doc_id]
        affected = sorted({e["id"] for e in ledger.values() if (e.get("source") or {}).get("doc_id") == doc_id}
                          | {c["field_id"] for e in ledger.values() for c in e.get("candidates", [])
                             if c["doc_id"] == doc_id})
        out.append(_ex(f"STALE_DATA:{doc_id}", "STALE_DATA", "medium", doc_id,
                       f"Market snapshot {d['file_name']} is stale ({reason}). Retrieved at: "
                       f"{d.get('retrieved_at') or 'unknown'}.", file_name=d["file_name"], affected_fields=affected))
    for err in extraction_errors:
        eid = hashlib.sha256(err.encode()).hexdigest()[:10]
        out.append(_ex(f"EXTRACTION_ERROR:{eid}", "EXTRACTION_ERROR", "medium", "extraction", err))

    # ---- fields ----
    for e in ledger.values():
        crit = e["criticality"] == "critical"
        if e["status"] == "MISSING":
            out.append(_ex(f"MISSING_FIELD:{e['id']}", "MISSING_FIELD", "critical" if crit else "low", e["id"],
                           f"{e['label']}{' (' + e['period'] + ')' if e['period'] else ''} was not found in any "
                           f"permitted source ({'critical' if crit else 'non-critical'}). No value was assumed.",
                           criticality=e["criticality"]))
        elif e["status"] == "CONFLICT" or (e.get("decision") and e["decision"]["original_status"] == "CONFLICT"):
            out.append(_ex(f"CONFLICT:{e['id']}", "CONFLICT", "critical" if crit else "high", e["id"],
                           f"Sources disagree on {e['label']}{' (' + e['period'] + ')' if e['period'] else ''}: "
                           + " vs ".join(f"{g['display']} [{', '.join(g['sources'])}]" for g in e["groups"]),
                           options=[{"doc_id": c["doc_id"], "file_name": c["file_name"], "doc_type": c["doc_type"],
                                     "rank": c["rank"], "page": c["page"],
                                     "display": fmt_value(c["value"], e["unit"], e["kind"]),
                                     "quote": c["quote"], "retrieved_at": c.get("retrieved_at")}
                                    for c in e["candidates"]],
                           field_id=e["id"]))
        elif e["status"] == "LOW_CONFIDENCE":
            src = e.get("source") or {}
            out.append(_ex(f"LOW_CONFIDENCE:{e['id']}", "LOW_CONFIDENCE", "high" if crit else "medium", e["id"],
                           f"{e['label']}{' (' + e['period'] + ')' if e['period'] else ''}: {e['display']} from "
                           f"{src.get('file_name')} p.{src.get('page')} has confidence {e['confidence']:.2f}. "
                           + " ".join(e.get("notes", [])), field_id=e["id"]))

    # ---- calculations ----
    for m in metrics.values():
        for r in m["results"]:
            subj = f"{m['id']}[{r['key']}]"
            if r["status"] == "ERROR":
                code = r["error_code"]
                if code == "NON_COMPARABLE_PERIOD":
                    out.append(_ex(f"NON_COMPARABLE:{subj}", "UNSUPPORTED_CALC", "low", subj,
                                   f"{m['label']} not computed for {r['key']}: {r['error']}"))
                elif code == "DEPENDENCY_ERROR" and "NON_COMPARABLE" in (r["error"] or ""):
                    continue
                else:
                    out.append(_ex(f"CALC_ERROR:{subj}", "UNSUPPORTED_CALC",
                                   "high" if code == "DIV_ZERO" else "medium", subj,
                                   f"{m['label']} ({r['key']}) cannot be calculated: {r['error']}"))
            for fl in r.get("flags", []):
                out.append(_ex(f"CALC_FLAG:{subj}:{fl}", "UNSUPPORTED_CALC", "medium", subj,
                               f"{m['label']} ({r['key']}): {fl}. Interpret with care."))
            chk = r.get("check")
            if chk and chk.get("ok") is False:
                out.append(_ex(f"CHECK_FAILED:{subj}", "CALC_CHECK_FAILED", "high", subj,
                               f"{m['label']} ({r['key']}) = {r['display']} does not match the reported "
                               f"{chk['against']} = {chk['reported_display']} (difference {chk['difference']}, "
                               f"tolerance {chk['tolerance']})."))

    # ---- policy ----
    pol = policy_res
    if pol["policy"]["approval"]["status"] != "APPROVED":
        out.append(_ex(f"POLICY_UNAPPROVED:{pol['policy']['version']}", "POLICY_UNAPPROVED", "critical", "policy",
                       f"Policy rule-set {pol['policy']['version']} is {pol['policy']['approval']['status']}; the "
                       "automated conclusion is withheld until a policy owner approves it."))
    for r in pol["rules"]:
        if r["status"] == "FAIL":
            out.append(_ex(f"POLICY_BREACH:{r['id']}", "POLICY_BREACH", "critical", r["id"],
                           f"Clause {r['clause']} – {r['title']}: {r['summary']}"))
        elif r["status"] == "CONDITIONAL" and r["kind"] != "stop_loss":
            out.append(_ex(f"POLICY_CONDITIONAL:{r['id']}", "POLICY_CONDITIONAL", "high", r["id"],
                           f"Clause {r['clause']} – {r['title']}: {r['summary']}"))
        elif r["status"] == "MANUAL_REVIEW":
            out.append(_ex(f"POLICY_MANUAL_REVIEW:{r['id']}", "POLICY_MANUAL_REVIEW", "high", r["id"],
                           f"Clause {r['clause']} – {r['title']}: {r['summary']}"))
        if r.get("ambiguity"):
            out.append(_ex(f"POLICY_AMBIGUITY:{r['id']}", "POLICY_AMBIGUITY", "medium", r["id"],
                           f"Clause {r['clause']}: {r['ambiguity']}"))
        if r.get("interpretation"):
            out.append(_ex(f"POLICY_INTERPRETATION:{r['id']}", "POLICY_AMBIGUITY", "low", r["id"],
                           f"Clause {r['clause']} interpretation applied: {r['interpretation']}"))

    # ---- narrative ----
    for rj in note.get("narrative_rejections", []):
        out.append(_ex(f"NARRATIVE_REJECTED:{rj['section']}", "NARRATIVE_REJECTED", "low", rj["section"],
                       f"AI narrative for '{rj['section']}' was rejected ({rj['reason']}); the deterministic template "
                       "was used instead."))

    # ---- reviewer decisions ----
    acks = {d["target"]: d for d in decisions if d["kind"] == "EXCEPTION_ACK"}
    resolved_fields = {d["target"]: d for d in decisions if d["kind"] in ("CONFLICT_RESOLUTION", "FIELD_CORRECTION",
                                                                          "MARK_NA")}
    for x in out:
        fid = x.get("field_id")
        if fid and fid in resolved_fields:
            d = resolved_fields[fid]
            x["status"] = "RESOLVED"
            x["resolution"] = {"kind": d["kind"], "user": d["user"], "ts": d["ts"], "rationale": d["rationale"],
                               "value": d["payload"].get("value"), "source": d["payload"].get("file_name")
                               or d["payload"].get("doc_id")}
        elif x["id"] in acks:
            d = acks[x["id"]]
            x["status"] = "ACKNOWLEDGED"
            x["resolution"] = {"kind": "EXCEPTION_ACK", "user": d["user"], "ts": d["ts"], "rationale": d["rationale"]}
    out.sort(key=lambda x: (x["status"] != "OPEN", SEV_ORDER.get(x["severity"], 9), x["type"], x["id"]))
    return out
