"""Multi-source reconciliation into the verified ledger.

Rules (UC2 Task 3):
  * Candidates are ranked by the official source hierarchy, then confidence.
  * Values are compared after unit normalisation, within the rounding precision of the less precise figure.
  * If sources disagree the field is a CONFLICT: the hierarchy-preferred value is carried only provisionally,
    and every dependent check goes to manual review until a reviewer resolves it.
  * Reviewer corrections and conflict resolutions are overlays (decision records), never edits to source data.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from .config import Config
from .extract import instance_id, values_equal
from .numparse import fmt_value

USABLE = {"VERIFIED", "RESOLVED", "CORRECTED", "INPUT"}
PROVISIONAL = {"CONFLICT", "LOW_CONFIDENCE"}


def parse_ts(s: str) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def snapshot_age_hours(doc: dict, as_of: datetime | None) -> float | None:
    t = parse_ts(doc.get("retrieved_at") or "")
    if not t or not as_of:
        return None
    if t.tzinfo is None and as_of.tzinfo is not None:
        t = t.replace(tzinfo=as_of.tzinfo)
    return (as_of - t).total_seconds() / 3600


def stale_docs(cfg: Config, docs: list[dict], as_of: datetime | None) -> dict[str, str]:
    """doc_id -> reason, for changeable market snapshots that are stale or carry no timestamp."""
    out = {}
    limit = float(cfg.settings["market_data"]["staleness_hours"])
    for d in docs:
        if d["doc_type"] not in cfg.settings["snapshot_types"]:
            continue
        age = snapshot_age_hours(d, as_of)
        if not d.get("retrieved_at"):
            out[d["doc_id"]] = "no retrieval timestamp"
        elif age is not None and age > limit:
            out[d["doc_id"]] = f"retrieved {age:.0f}h before the case as-of time (limit {limit:.0f}h)"
    return out


def _to_decimal(v):
    if isinstance(v, Decimal) or v is None:
        return v
    try:
        return Decimal(str(v))
    except Exception:  # noqa: BLE001
        return v


def build_ledger(cfg: Config, case: dict, docs: list[dict], candidates: list[dict], decisions: list[dict]
                 ) -> tuple[dict[str, dict], dict[str, str]]:
    conf_min = float(cfg.settings["extraction"]["confidence_threshold"])
    periods = case["config"]["periods"]
    as_of = parse_ts(case["config"].get("as_of", ""))
    stale = stale_docs(cfg, docs, as_of)
    doc_map = {d["doc_id"]: d for d in docs}
    non_evidence = set(cfg.settings["non_evidence_types"])

    by_inst: dict[str, list[dict]] = {}
    for c in candidates:
        if c["doc_type"] in non_evidence:
            continue
        c = dict(c)
        c["rank"] = cfg.hierarchy_rank(c["doc_type"])
        c["stale"] = c["doc_id"] in stale
        by_inst.setdefault(c["field_id"], []).append(c)

    dec = {}
    for d in decisions:
        if d["kind"] in ("FIELD_CORRECTION", "CONFLICT_RESOLUTION", "MARK_NA"):
            dec[d["target"]] = d

    ledger: dict[str, dict] = {}
    for f in cfg.fields:
        for period in ([p["id"] for p in periods] if f.periodic else [None]):
            iid = instance_id(f.id, period)
            cands = sorted(by_inst.get(iid, []), key=lambda c: (c["rank"], -c["confidence"], c["page"]))
            entry = {
                "id": iid, "base_id": f.id, "period": period, "label": f.label, "group": f.group, "kind": f.kind,
                "unit": f.unit, "criticality": f.criticality, "value": None, "display": "—", "status": "MISSING",
                "confidence": 0.0, "source": None, "corroborations": [], "candidates": cands, "decision": None,
                "notes": [], "groups": [], "precision": None,
            }
            if cands:
                groups: list[list[dict]] = []
                for c in cands:
                    for g in groups:
                        tol = max(c.get("precision") or Decimal(0), g[0].get("precision") or Decimal(0)) \
                            if f.kind == "number" else None
                        if values_equal(c["value"], g[0]["value"], f.kind, tol):
                            g.append(c)
                            break
                    else:
                        groups.append([c])
                top = cands[0]
                entry["groups"] = [{"value": g[0]["value"], "display": fmt_value(g[0]["value"], f.unit, f.kind),
                                    "sources": [f"{x['file_name']} p.{x['page']}" for x in g]} for g in groups]
                entry["value"] = top["value"]
                entry["source"] = {k: top.get(k) for k in ("doc_id", "file_name", "doc_type", "page", "section", "quote",
                                                         "value_as_written", "unit_as_written", "method",
                                                         "retrieved_at", "stale")}
                entry["confidence"] = top["confidence"]
                entry["precision"] = top.get("precision")
                entry["notes"] = list(top.get("notes", []))
                entry["corroborations"] = [f"{x['file_name']} p.{x['page']}" for x in cands[1:]
                                           if any(x is y for y in next(g for g in groups if top in g))]
                if len(groups) > 1:
                    entry["status"] = "CONFLICT"
                    entry["notes"].append("Sources disagree; the hierarchy-preferred value is provisional until a "
                                          "reviewer resolves the conflict.")
                elif top["confidence"] < conf_min or top["validation"] not in ("VERIFIED",):
                    entry["status"] = "LOW_CONFIDENCE"
                else:
                    entry["status"] = "VERIFIED"
                if top.get("stale") and not any(not c.get("stale") for c in cands):
                    entry["notes"].append(f"Market snapshot is stale: {stale.get(top['doc_id'])}.")

            d = dec.get(iid)
            if d:
                p = d["payload"]
                entry["notes"] = [n for n in entry["notes"] if not n.startswith("Sources disagree")]
                entry["decision"] = {"decision_id": d["decision_id"], "kind": d["kind"], "user": d["user"], "ts": d["ts"],
                                     "rationale": d["rationale"], "payload": p,
                                     "original_value": entry["value"], "original_status": entry["status"]}
                if d["kind"] == "MARK_NA":
                    entry["status"], entry["value"] = "NOT_APPLICABLE", None
                elif d["kind"] == "CONFLICT_RESOLUTION" and p.get("doc_id"):
                    chosen = next((c for c in cands if c["doc_id"] == p["doc_id"]), None)
                    if chosen:
                        entry["value"] = chosen["value"]
                        entry["source"] = {k: chosen.get(k) for k in entry["source"]}
                        entry["precision"] = chosen.get("precision")
                        entry["status"] = "RESOLVED"
                else:
                    raw = p.get("value")
                    entry["value"] = _to_decimal(raw) if f.kind == "number" else raw
                    entry["status"] = "CORRECTED" if d["kind"] == "FIELD_CORRECTION" else "RESOLVED"
                    entry["source"] = {"doc_id": p.get("doc_id") or "", "file_name": p.get("file_name") or "Reviewer input",
                                       "doc_type": p.get("doc_type") or "REVIEWER", "page": p.get("page"),
                                       "section": "", "quote": p.get("quote") or d["rationale"],
                                       "value_as_written": str(raw), "unit_as_written": f.unit, "method": "manual",
                                       "retrieved_at": "", "stale": False}
                    entry["confidence"] = 1.0
                    entry["precision"] = None
            entry["display"] = fmt_value(entry["value"], f.unit, f.kind)
            ledger[iid] = entry

    # reviewer-supplied case inputs (e.g. proposed application amount)
    for ci in cfg.case_inputs:
        raw = case["config"].get(ci["id"])
        e = {"id": ci["id"], "base_id": ci["id"], "period": None, "label": ci["label"], "group": ci["group"],
             "kind": "number", "unit": ci["unit"], "criticality": ci["criticality"], "value": None, "display": "—",
             "status": "MISSING", "confidence": 0.0, "source": None, "corroborations": [], "candidates": [],
             "decision": None, "notes": [], "groups": []}
        if raw not in (None, ""):
            e["value"] = _to_decimal(raw)
            e["status"] = "INPUT"
            e["confidence"] = 1.0
            e["source"] = {"doc_id": "", "file_name": "Case input (analyst)", "doc_type": "REVIEWER_INPUT",
                           "page": None, "section": "", "quote": case["config"].get(ci["id"] + "_note", "Entered by the analyst"),
                           "value_as_written": str(raw), "unit_as_written": ci["unit"], "method": "manual",
                           "retrieved_at": "", "stale": False}
            e["display"] = fmt_value(e["value"], ci["unit"])
        ledger[ci["id"]] = e
    return ledger, stale
